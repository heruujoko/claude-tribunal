# Antigravity (`agy`) Support — Design Doc

**Date:** 2026-12-03  
**Branch:** `feat/agy-support`  
**Research evidence:** `docs/research/2026-12-03-agy-hook-spike.md`

---

## 1. Goal & Scope

Add first-class Antigravity (`agy`) plugin and `PreToolUse` hook support to `claude-tribunal` while preserving 100% backwards compatibility with Claude Code (native TS adapter, classic Python hook, skills, and all 107 existing Python tests).

### Approved Requirements
1. **Separate profile stores per harness:** `~/.claude/tribunal/profiles.json` for Claude Code (default, unchanged) and `~/.gemini/tribunal/profiles.json` for Antigravity.
2. **Agy-specific fast path:** Built-in strictly local read-only `agy` tools + exact `run_command` (`git status`, `pwd`) when sandboxed and non-daemon, restrictive-only via `config.json`.
3. **Dual-manifest at repo root:** Root `plugin.json` + root `hooks.json` alongside existing `.claude-plugin/` and `hooks/hooks.json`, so one repository installs directly into both Claude Code and Antigravity.

---

## 2. Architecture Overview

```
Claude Code                               Antigravity (agy)
───────────                               ─────────────────
.claude-plugin/plugin.json                plugin.json (repo root)
hooks/hooks.json -> register.ts           hooks.json (repo root)
  └─ python3 hooks/tribunal.py --native     └─ python3 -I ./hooks/tribunal.py --agy
       │                                         │
       ├─ store: ~/.claude/tribunal/             ├─ store: ~/.gemini/tribunal/
       ├─ safe_tools: DEFAULT_SAFE_TOOLS         ├─ safe_tools: AGY_SAFE_TOOLS
       ├─ shell: Bash (command)                  ├─ shell: run_command (CommandLine)
       └─ stdout: {decision, reason,             └─ stdout: {decision, reason}
                   respect_saved_permission}       (allow | deny | ask | force_ask)
```

Both harnesses share the exact same Jev evaluation engine (`evaluate_native`, `build_request`, `extract_answer`, `real_post`, `map_answer`, 8 KiB budget, immutable `SECURITY` prompt, and stdlib-only profile store hardening).

---

## 3. Component Design

### 3.1 `hooks/tribunal.py` — `--agy` Harness Mode

1. **CLI mode parsing:**
   - Default (no args): Claude classic JSON (`hookSpecificOutput`), `harness="claude"`.
   - `--native`: Claude native adapter JSON (`decision`, `reason`, `respect_saved_permission`), `harness="claude"`.
   - `--agy`: Antigravity `PreToolUse` JSON (`decision`, `reason`), `harness="agy"`.
   - Any unrecognized CLI flags raise `ValueError` → fail-to-human.

2. **Input normalization (`normalize_payload(payload, harness)`):**
   - `harness="claude"`: unchanged (`payload` already has `tool_name`, `tool_input`, `cwd`).
   - `harness="agy"`: validates `payload` is a `dict` with `toolCall` as a `dict`, `toolCall.name` as a non-empty `str`, and `toolCall.args` as a `dict` (or omitted/`None` → `{}`). Returns canonical `{"tool_name": name, "tool_input": args, "cwd": cwd}`. Malformed payloads raise `ValueError` → emitted as `force_ask`.

3. **Fast-path policy (`AGY_SAFE_TOOLS` + `run_command`):**
   - `AGY_SAFE_TOOLS = ["read_file", "view_file", "grep_search", "find_by_name", "list_dir", "update_steps"]`
     - Strictly local read-only file/search inspection and UI checklist updates; zero network, zero writes, zero execution, zero MCP.
   - Shell fast path under `harness="agy"`:
     - Matches `tool == "run_command"` with `args.get("CommandLine", "") in cfg["safe_commands"]` **only when** `not args.get("BypassSandbox")` and `not args.get("IsDaemon")`.
     - Never prefix/regex-matches; never auto-allows unsandboxed or daemon commands.

4. **Config loading (`load_config(env=None, harness="claude")`):**
   - `safe_tools` defaults to `AGY_SAFE_TOOLS` when `harness="agy"`, `DEFAULT_SAFE_TOOLS` when `harness="claude"`.
   - `config.json` (`TRIBUNAL_CONFIG` or `${PLUGIN_ROOT}/config.json`) validation checks `rules["safe_tools"]` against the active harness's defaults (restrictive-only; `Bash` and `run_command` both rejected).

5. **Output mapping (`emit(..., mode=...)`):**
   - In `--agy` mode:
     - `decision == "allow"` → `{"decision": "allow", "reason": reason}`
     - `decision == "deny"` → `{"decision": "deny", "reason": reason}`
     - `decision == "ask"` and `respect_saved_permission is True` → `{"decision": "ask", "reason": reason}` (honors Antigravity's native "Always Allow" cache)
     - `decision == "ask"` and `respect_saved_permission is False` → `{"decision": "force_ask", "reason": reason}` (always prompts, ignoring cached permissions — covers low confidence, missing key, oversized input, corrupt profile, malformed input, and provider/config errors)

6. **Error & observability contract:**
   - Known `ValueError`/`OSError`/`KeyError`/`TypeError` → emits `force_ask` with `tribunal unavailable: <ExcType>` (no secrets).
   - Malformed stdin or unexpected internal exception → logs `tribunal: <ExcType>` to stderr and exits `1` (live-verified fail-closed on `agy` v1.5.22).

---

### 3.2 `hooks/profiles.py` — Per-Harness Store

- Add `HARNESS_DIRS = {"claude": ".claude", "agy": ".gemini"}` and optional `harness="claude"` parameter to `store_dir`, `store_path`, `_check_store_dirs`, `read_store`, `load`, `_write`, `_update`, `switch`, `create`, and `main`.
- Default `harness="claude"` preserves `~/.claude/tribunal/profiles.json` and exact error strings (`".claude"`, `".claude/tribunal"`).
- `harness="agy"` targets `~/.gemini/tribunal/profiles.json` with identical symlink refusal (`".gemini"`, `".gemini/tribunal"`), `O_NOFOLLOW | O_NONBLOCK`, `stat.S_ISREG`, atomic write, and `fcntl.flock`.
- CLI supports optional leading `--agy` flag:
  - `python3 -I hooks/profiles.py [--agy] list | show | switch NAME | create < json`

---

### 3.3 Root Manifests & Packaging

- **`plugin.json` (repo root):**
  ```json
  {
    "name": "tribunal",
    "description": "Multi-verdict SLM decision engine and tool adjudicator for Antigravity",
    "version": "0.1.0",
    "author": {
      "name": "Heru Utomo"
    }
  }
  ```
- **`hooks.json` (repo root):**
  ```json
  {
    "tribunal": {
      "PreToolUse": [
        {
          "matcher": "*",
          "hooks": [
            {
              "type": "command",
              "command": "python3 -I ./hooks/tribunal.py --agy",
              "timeout": 30
            }
          ]
        }
      ]
    }
  }
  ```
- Because root `plugin.json` marks this as a native Antigravity plugin, `agy` loads root `hooks.json` directly and ignores Claude's `hooks/hooks.json` (`{"modules": ["./register.ts"]}`).
- Both `agy plugin validate . --strict` and `claude plugin validate .` will be verified.

---

### 3.4 Skills & Docs

- [skills/profile/SKILL.md](file:///Users/herujokoutomo/Code/claude-tribunal/skills/profile/SKILL.md) and [skills/create-profile/SKILL.md](file:///Users/herujokoutomo/Code/claude-tribunal/skills/create-profile/SKILL.md):
  - Retain existing Claude Code commands (`"${CLAUDE_PLUGIN_ROOT}/hooks/profiles.py"` and `use Write`) so Claude Code behavior and `tests/test_profiles.py` remain intact.
  - Add Antigravity invocations (`python3 -I "${PLUGIN_ROOT}/hooks/profiles.py" --agy ...`, `write_file`, and `~/.gemini/tribunal/profiles.json`).
- [skills/setup-cloudflare/SKILL.md](file:///Users/herujokoutomo/Code/claude-tribunal/skills/setup-cloudflare/SKILL.md):
  - Keep `## Step 4` and `## Step 5` structure intact (`tests/test_setup_skill.py`), and add an optional `--agy` smoke-test example in Step 5.
- Update [README.md](file:///Users/herujokoutomo/Code/claude-tribunal/README.md), [CLAUDE.md](file:///Users/herujokoutomo/Code/claude-tribunal/CLAUDE.md), and [JOURNEY.md](file:///Users/herujokoutomo/Code/claude-tribunal/JOURNEY.md).

---

## 4. Verification Plan

1. New `tests/test_agy.py` covering:
   - `--agy` stdin normalization (valid `toolCall`, missing/malformed `toolCall`, missing `args`)
   - `AGY_SAFE_TOOLS` fast path + `run_command` exact `CommandLine` match + `BypassSandbox: true` / `IsDaemon: true` bypass rejection + compound command rejection
   - `allow` / `deny` / `ask` (confident `human_ask`) / `force_ask` (low confidence, missing key, oversized input, corrupt profile, transport error)
   - `profiles.py --agy` store isolation (`~/.gemini/tribunal/profiles.json`), symlink refusal on `.gemini` and `.gemini/tribunal`, CLI `list`/`show`/`switch`/`create`
   - `load_config(harness="agy")` restrictive-only validation (rejects `run_command` and `Bash` in `safe_tools`)
   - Root `plugin.json` and `hooks.json` structural sanity
2. `python3 -m unittest discover -s tests -v` (all existing + new tests pass)
3. `agy plugin validate . --strict`
4. `claude plugin validate .` and `claude plugin test .`
