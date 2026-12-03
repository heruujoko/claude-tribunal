# Antigravity (`agy`) Support — Implementation Plan

**Design doc:** `docs/plans/2026-12-03-agy-support-design.md`  
**Research evidence:** `docs/research/2026-12-03-agy-hook-spike.md`  
**Branch:** `feat/agy-support`

---

## 1. Per-Harness Profile Store (`hooks/profiles.py`)
**Files:** `hooks/profiles.py`, `tests/test_agy.py`  
**Action:**
- Add `HARNESS_DIRS = {"claude": ".claude", "agy": ".gemini"}` and validate `harness` in `_harness_dir(harness)` (unknown harness raises `ValueError`).
- Thread optional `harness="claude"` through `store_dir`, `store_path`, `_check_store_dirs`, `read_store`, `load`, `_write`, `_update`, `switch`, `create`, and `main`.
- Keep default `harness="claude"` behavior and error messages (`".claude"`, `".claude/tribunal"`) completely unchanged; for `harness="agy"`, enforce identical symlink refusal on `.gemini` and `.gemini/tribunal`.
- Support optional leading `--agy` flag in `profiles.main(argv, stdin, home=None)` (`python3 -I hooks/profiles.py --agy list|show|switch NAME|create`).
- Write RED tests in `tests/test_agy.py` covering `--agy` store isolation (`~/.gemini/tribunal/profiles.json`), symlink refusal on `.gemini` and `.gemini/tribunal`, and CLI `list|show|switch|create`, then make them pass.  
**Verify:** `python3 -m unittest tests.test_profiles tests.test_agy -v`

## 2. Antigravity Harness Adapter (`hooks/tribunal.py`)
**Files:** `hooks/tribunal.py`, `tests/helpers.py`, `tests/test_agy.py`  
**Action:**
- Define `AGY_SAFE_TOOLS = ["read_file", "view_file", "grep_search", "find_by_name", "list_dir", "update_steps"]`.
- Update `load_config(env=None, harness="claude")` so `harness="agy"` defaults `safe_tools` to `AGY_SAFE_TOOLS` and validates `config.json` `safe_tools` against `AGY_SAFE_TOOLS` (restrictive-only; `Bash` and `run_command` rejected).
- Add `normalize_payload(payload, harness="claude")`:
  - `claude`: returns `payload` unchanged.
  - `agy`: validates `payload` is a dict, `toolCall` is a dict, `toolCall.name` is a non-empty `str`, `toolCall.args` is a dict (or omitted/`None` → `{}`), and `cwd` is a `str` (default `""`); returns `{"tool_name": name, "tool_input": args, "cwd": cwd}`. Malformed payloads raise `ValueError`.
- Update `evaluate_native(payload, cfg, post, profile=None, harness="claude")`:
  - Loads `profiles.load(harness=harness)` when `profile is None`.
  - Under `harness="agy"`, shell fast path matches `tool == "run_command"` with `tool_input.get("CommandLine", "") in cfg["safe_commands"]` **only when** `not tool_input.get("BypassSandbox")` and `not tool_input.get("IsDaemon")`.
- Add CLI mode parsing (`parse_mode(argv)`): `[]` → `"classic"`, `["--native"]` → `"native"`, `["--agy"]` → `"agy"`, anything else raises `ValueError`.
- Update `emit(decision, reason="", respect_saved_permission=False, mode=None)`:
  - In `"agy"` mode: maps `allow` → `"allow"`, `deny` → `"deny"`, `ask` + `respect_saved_permission=True` → `"ask"`, `ask` + `respect_saved_permission=False` → `"force_ask"`, emitting `{"decision": ..., "reason": reason}`.
- Update `main()` to parse mode before config/evaluation so known errors under `--agy` emit explicit `force_ask` JSON, while malformed stdin or unexpected errors exit `1` with `tribunal: <ExcType>` on stderr.
- Update `tests/helpers.py:clean_env()` to also strip `GEMINI_CONFIG_DIR` / `PLUGIN_ROOT` / `PLUGIN_DATA` for test hermeticity.
- Write RED tests in `tests/test_agy.py` covering all `--agy` paths (normalization, fast path, `BypassSandbox`/`IsDaemon` bypasses, compound commands, `allow`/`deny`/`ask`/`force_ask`, corrupt `.gemini/tribunal/profiles.json` on fast path, missing key, oversized input, transport/config error, unknown CLI flag), then make them pass.  
**Verify:** `python3 -m unittest discover -s tests -v`

## 3. Root Dual-Manifest Packaging (`plugin.json` + `hooks.json`)
**Files:** `plugin.json`, `hooks.json`, `tests/test_agy.py`  
**Action:**
- Create root `plugin.json` (`name: "tribunal"`, `description`, `version: "0.1.0"`, `author`).
- Create root `hooks.json` registering `PreToolUse` (`matcher: "*"`) with `command: "python3 -I ./hooks/tribunal.py --agy"` and `timeout: 30`.
- Add structural tests in `tests/test_agy.py` verifying root `plugin.json` and `hooks.json` schema and command invocation.  
**Verify:** `agy plugin validate . --strict` and `claude plugin validate .`

## 4. Harness-Portable Skills (`skills/*/SKILL.md`)
**Files:** `skills/profile/SKILL.md`, `skills/create-profile/SKILL.md`, `skills/setup-cloudflare/SKILL.md`  
**Action:**
- Update `skills/profile/SKILL.md` and `skills/create-profile/SKILL.md` to document Antigravity commands (`python3 -I "${PLUGIN_ROOT}/hooks/profiles.py" --agy ...`, `write_file`, `~/.gemini/tribunal/profiles.json`) alongside the existing Claude Code commands (`"${CLAUDE_PLUGIN_ROOT}/hooks/profiles.py"`, `use Write`, `~/.claude/tribunal/profiles.json`).
- Update `skills/setup-cloudflare/SKILL.md` Step 5 to include an optional `--agy` smoke-test command while preserving `## Step 4` / `## Step 5` structure verbatim.  
**Verify:** `python3 -m unittest tests.test_profiles tests.test_setup_skill -v`

## 5. Documentation & Decision Log
**Files:** `README.md`, `CLAUDE.md`, `JOURNEY.md`  
**Action:**
- Document Antigravity installation, `--agy` contract (`allow`/`deny`/`ask`/`force_ask`), separate profile store (`~/.gemini/tribunal/profiles.json`), and `agy plugin validate . --strict` in `README.md` and `CLAUDE.md`.
- Append a dated entry to `JOURNEY.md` recording the live `agy` v1.5.22 spike, dual-manifest packaging decision, separate profile stores, and `BypassSandbox`/`IsDaemon` fast-path guard.  
**Verify:** `python3 -m unittest discover -s tests -v`, `agy plugin validate . --strict`, `claude plugin validate .`, `claude plugin test .`

---

## Out of Scope
- Codex CLI support (deferred due to missing `ask` verdict in Codex `PreToolUse`).
- Refactoring Claude Code's `hooks/register.ts` or `.claude-plugin/` layout.
