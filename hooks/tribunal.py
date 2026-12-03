#!/usr/bin/env python3
"""PreToolUse hook: ask a jev decide endpoint to verdict each tool call.

Outputs classic control JSON, a verdict with saved-permission eligibility under
--native, or Antigravity PreToolUse JSON (allow/deny/ask/force_ask) under --agy.
Known failures ask; unexpected failures exit 1 (the native adapter turns process
failures into ask; Antigravity fails closed; classic invocation remains non-blocking).
"""
import json
import math
import os
import sys
import urllib.request

# Import profiles from the same directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import profiles

CHOICE_MAP = {"allowed": "allow", "rejected": "deny", "human_ask": "ask"}
MAX_INPUT_BYTES = 8192
DEFAULT_ENDPOINT = "https://jevtypesafeai.com/api/v1/decide"
DEFAULT_JEV_URL = DEFAULT_ENDPOINT  # backwards compatibility alias
DEFAULT_SAFE_TOOLS = ["Read", "Glob", "Grep", "TodoWrite",
                      "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"]
AGY_SAFE_TOOLS = ["read_file", "view_file", "grep_search",
                  "find_by_name", "list_dir", "update_steps"]
DEFAULT_SAFE_COMMANDS = ["git status", "pwd"]
VERDICT_CRITERIA = {
    "allowed": "clearly safe, bounded, and routine for this profile",
    "rejected": "clearly unsafe, destructive, or against the user's interest",
    "human_ask": "uncertain, sensitive, or needing human judgment",
}


def _plugin_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _get_env_var(env, suffix, default=None):
    """Retrieve TRIBUNAL_<suffix> with fallback to CCV_<suffix> for backwards compatibility."""
    if f"TRIBUNAL_{suffix}" in env:
        return env[f"TRIBUNAL_{suffix}"]
    if f"CCV_{suffix}" in env:
        return env[f"CCV_{suffix}"]
    return default


def parse_mode(argv):
    if argv == []:
        return "classic"
    if argv == ["--native"]:
        return "native"
    if argv == ["--agy"]:
        return "agy"
    raise ValueError("invalid CLI arguments")


def normalize_payload(payload, harness="claude"):
    if harness == "claude":
        return payload
    if harness != "agy":
        raise ValueError(f"unknown harness: {harness}")
    if not isinstance(payload, dict):
        raise ValueError("invalid agy payload")
    tool_call = payload.get("toolCall")
    if not isinstance(tool_call, dict):
        raise ValueError("missing or invalid toolCall")
    name = tool_call.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("missing or invalid toolCall.name")
    args = tool_call.get("args")
    if args is None:
        args = {}
    elif not isinstance(args, dict):
        raise ValueError("invalid toolCall.args")
    cwd = payload.get("cwd", "")
    if cwd is None:
        cwd = ""
    elif not isinstance(cwd, str):
        raise ValueError("invalid cwd")
    return {"tool_name": name, "tool_input": args, "cwd": cwd}


def load_config(env=None, harness="claude"):
    if harness not in ("claude", "agy"):
        raise ValueError(f"unknown harness: {harness}")
    env = os.environ if env is None else env
    default_safe_tools = AGY_SAFE_TOOLS if harness == "agy" else DEFAULT_SAFE_TOOLS
    provider = _get_env_var(env, "PROVIDER", "hosted")
    if provider not in ("hosted", "cloudflare"):
        raise ValueError("invalid TRIBUNAL_PROVIDER")
    try:
        timeout = int(_get_env_var(env, "TIMEOUT", "10"))
        confidence = float(_get_env_var(env, "MIN_CONFIDENCE", "0.5"))
    except ValueError as exc:
        raise ValueError("invalid numeric setting") from exc
    if timeout <= 0 or not math.isfinite(confidence) or not 0 <= confidence <= 1:
        raise ValueError("invalid timeout or confidence threshold")
    cfg = {
        "provider": provider,
        "model": _get_env_var(env, "MODEL",
                              "typesafe/jev" if provider == "cloudflare" else "jev-latest"),
        "timeout": timeout,
        "min_confidence": confidence,
        "safe_tools": default_safe_tools,
        "safe_commands": DEFAULT_SAFE_COMMANDS,
    }
    if provider == "cloudflare":
        account = env.get("CLOUDFLARE_ACCOUNT_ID", "")
        if not account or not account.isalnum():
            raise ValueError("invalid CLOUDFLARE_ACCOUNT_ID")
        endpoint = (f"https://api.cloudflare.com/client/v4"
                    f"/accounts/{account}/ai/run")
        cfg["endpoint"] = endpoint
        cfg["jev_url"] = endpoint  # backwards compatibility alias
        cfg["api_key"] = env.get("CLOUDFLARE_API_TOKEN", "")
    else:
        endpoint = (env.get("TRIBUNAL_ENDPOINT")
                    or env.get("TRIBUNAL_API_URL")
                    or _get_env_var(env, "JEV_URL")
                    or DEFAULT_ENDPOINT)
        cfg["endpoint"] = endpoint
        cfg["jev_url"] = endpoint  # backwards compatibility alias
        cfg["api_key"] = (env.get("TRIBUNAL_API_KEY")
                          or env.get("JEV_API_KEY", ""))
    path = _get_env_var(env, "CONFIG") or os.path.join(_plugin_root(), "config.json")
    if os.path.exists(path):
        with open(path) as f:
            rules = json.load(f)
        if not isinstance(rules, dict) or set(rules) - {"safe_tools", "safe_commands"}:
            raise ValueError("rules file may only replace safe_tools and safe_commands")
        for key, values in rules.items():
            defaults = default_safe_tools if key == "safe_tools" else DEFAULT_SAFE_COMMANDS
            if (not isinstance(values, list) or not all(isinstance(v, str) for v in values)
                    or any(v not in defaults for v in values)):
                raise ValueError(f"invalid {key} fast-path rules")
        cfg.update(rules)
    return cfg


def map_answer(answer, min_confidence):
    """jev answers.verdict -> permissionDecision, or None if unusable.

    Missing, non-numeric, non-finite, or out-of-range confidence cannot approve
    a tool call; a confidence below the threshold asks the human.
    """
    if not isinstance(answer, dict) or answer.get("type") != "choice":
        return None
    decision = CHOICE_MAP.get(answer.get("choice"))
    if decision is None:
        return None
    confidence = answer.get("confidence")
    if (type(confidence) not in (int, float) or not math.isfinite(confidence)
            or not 0 <= confidence <= 1 or confidence < min_confidence):
        return "ask"
    return decision


def build_request(payload, cfg, profile=None):
    tool = payload.get("tool_name", "")
    raw = json.dumps(payload.get("tool_input", {}), default=str, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_INPUT_BYTES:
        raise ValueError("tool input exceeds tribunal budget")
    # evaluate() returns ask before calling this builder when the input is too large.
    if profile is None:
        profile = profiles.load()
    instructions = profiles.SECURITY + " " + profile["guidance"]
    state = {"cwd": payload.get("cwd", ""), "tool": tool, "input": raw}
    if profile["custom"] is not None:
        state["custom_profile"] = profile["custom"]
    core = {
        "state": state,
        "questions": {
            "verdict": {
                "type": "choice",
                "instructions": instructions,
                "criteria": VERDICT_CRITERIA,
            }
        },
    }
    # Cloudflare /ai/run wraps state+questions inside "input" (live-proven envelope)
    if cfg["provider"] == "cloudflare":
        return {"model": cfg["model"], "input": core}
    return {"model": cfg["model"], **core}


def extract_answer(data, provider):
    """Only completed, error-free Cloudflare responses can yield a verdict.

    Cloudflare's nested envelope was captured live (docs/research/
    2026-09-22-prototype-evidence.md).
    """
    if provider == "cloudflare":
        if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
            raise ValueError("invalid Cloudflare envelope")
        if (data.get("success") is not True or data.get("errors") != []
                or data["result"].get("state") != "Completed"):
            raise ValueError("Cloudflare did not complete successfully")
        data = data["result"]["result"]
    return data["answers"]["verdict"]


def real_post(body, cfg):
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    target_url = cfg.get("endpoint") or cfg.get("jev_url")
    req = urllib.request.Request(target_url, data=json.dumps(body).encode(),
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=cfg["timeout"]) as resp:
        data = json.load(resp)
    return extract_answer(data, cfg["provider"])


def evaluate_native(payload, cfg, post, profile=None, harness="claude"):
    """Return decision, reason, and whether explicit native consent may resolve an ask."""
    if profile is None:
        profile = profiles.load(harness=harness)  # raises on corrupt storage -> ask via main()
    tool = payload.get("tool_name", "")
    if tool in cfg["safe_tools"]:
        return "allow", "fast path: safe tool", False
    if harness == "claude" and tool == "Bash":
        cmd = (payload.get("tool_input") or {}).get("command", "")
        if cmd in cfg["safe_commands"]:
            return "allow", "fast path: safe command", False
    elif harness == "agy" and tool == "run_command":
        tool_input = payload.get("tool_input") or {}
        if (not tool_input.get("BypassSandbox")
                and not tool_input.get("IsDaemon")
                and tool_input.get("CommandLine", "") in cfg["safe_commands"]):
            return "allow", "fast path: safe command", False
    raw = json.dumps(payload.get("tool_input", {}), default=str, ensure_ascii=False)
    if len(raw.encode("utf-8")) > MAX_INPUT_BYTES:
        return "ask", "tool input exceeds tribunal budget", False
    if not cfg["api_key"]:
        return "ask", "provider API key not set", False
    answer = post(build_request(payload, cfg, profile=profile), cfg)
    decision = map_answer(answer, cfg["min_confidence"])
    if decision is None:
        return "ask", "unusable jev answer", False
    choice = answer.get("choice")
    confidence = answer.get("confidence")
    eligible = (choice == "human_ask" and type(confidence) in (int, float)
                and math.isfinite(confidence) and cfg["min_confidence"] <= confidence <= 1)
    return decision, f"jev: {choice} (confidence {confidence})", eligible


def evaluate(payload, cfg, post, profile=None):
    """Classic hook contract: (permissionDecision, reason)."""
    return evaluate_native(payload, cfg, post, profile=profile)[:2]


def emit(decision, reason="", respect_saved_permission=False, mode=None):
    if mode is None:
        mode = parse_mode(sys.argv[1:])
    if mode == "agy":
        agy_decision = (
            "ask" if decision == "ask" and respect_saved_permission
            else "force_ask" if decision == "ask"
            else decision
        )
        json.dump({"decision": agy_decision, "reason": reason}, sys.stdout)
        sys.stdout.write("\n")
        return
    if mode == "native":
        json.dump({"decision": decision, "reason": reason,
                   "respect_saved_permission": respect_saved_permission}, sys.stdout)
        sys.stdout.write("\n")
        return
    json.dump({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
        "permissionDecisionReason": reason,
    }}, sys.stdout)
    sys.stdout.write("\n")


def main():
    try:
        mode = parse_mode(sys.argv[1:])
        payload = json.load(sys.stdin)
    except Exception as exc:
        print(f"tribunal: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)

    harness = "agy" if mode == "agy" else "claude"
    try:
        normalized = normalize_payload(payload, harness=harness)
        cfg = load_config(harness=harness)
        decision, reason, eligible = evaluate_native(
            normalized, cfg, real_post, harness=harness)
        emit(decision, reason, eligible, mode=mode)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        # Known config/provider/transport errors should force a human prompt.
        emit("ask", f"tribunal unavailable: {type(exc).__name__}", mode=mode)
    except Exception as exc:  # unexpected failure: native permissions remain in charge
        print(f"tribunal: {type(exc).__name__}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
