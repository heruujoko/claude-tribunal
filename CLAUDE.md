# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

A dual-harness **plugin** (`tribunal`) for Claude Code and Antigravity (`agy`) that adjudicates tool calls through **jev** — TypeSafe AI's typed-decision model. Claude Code uses the native `classic.PreToolUse` adapter (requires mod-capable Claude Code: terminal v2.1.287+, tested v2.1.289); Antigravity loads root `plugin.json` + root `hooks.json` invoking `python3 -I ./hooks/tribunal.py --agy`. Calls already restricted by downstream hooks keep that restriction. Jev verdicts map to permission decisions:

| jev `choice` | Claude Code | Antigravity (`--agy`) | Effect |
|---|---|---|---|
| `allowed` | `allow` | `allow` | runs, no prompt |
| `rejected` | `deny` + reason | `deny` + reason | blocked, reason shown to agent |
| `human_ask` (confident) | `ask` (deferrable) | `ask` | normal prompt; respects saved allow rules |
| low confidence / error / budget / corrupt profile | `ask` (forced) | `force_ask` | forces human prompt, ignoring saved allow rules |

**Load-bearing invariant: fail-to-human.** Any error (endpoint down, timeout, malformed answer, missing key) falls through to Claude Code's native permission flow via non-blocking exit or explicit `ask`. The hook may only tighten permissions, never loosen them. Never "fix" a failure path into an auto-allow.

## Commands

```bash
python3 -m unittest discover -s tests -v   # Python regressions (Claude + Antigravity)
claude plugin test .                       # native adapter regressions
claude plugin validate .
agy plugin validate .                      # --strict warns on Claude's coexisting hooks/hooks.json
python3 tests/check_native_permissions.py  # real engine, local mock providers
```

Credentials are **env-only — nothing reads a config file for keys, creds never touch this repo's disk**:
- `TRIBUNAL_PROVIDER` (`hosted` default, or `cloudflare`; legacy `CCV_PROVIDER` accepted)
- Hosted: `TRIBUNAL_API_KEY` (or legacy `JEV_API_KEY`), optional `TRIBUNAL_ENDPOINT` (or legacy `TRIBUNAL_JEV_URL`/`CCV_JEV_URL`)
- Cloudflare: `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`

## Architecture

Tiered evaluation in a stdlib-only Python script (`hooks/tribunal.py`), invoked by the thin native adapter (`hooks/register.ts`):

1. **Fast path** — safe-tools list (`DEFAULT_SAFE_TOOLS` for Claude Code; `AGY_SAFE_TOOLS` for Antigravity) + exact built-in shell commands (`git status`, `pwd` on Claude `Bash`, or sandboxed non-daemon Antigravity `run_command` with `not BypassSandbox and not IsDaemon`) → `allow` with zero network. Rules JSON can remove but not add built-in fast-path entries. Never prefix/regex-match shell commands into auto-allow.
2. **Jev path** — one POST: `state` (cwd, tool, input) + a single `choice` question whose criteria are the three verdicts. Inputs above 8 KiB go straight to `ask`; never approve based on a truncated view. `answers.verdict.choice` maps via dict lookup; missing/low/invalid confidence → `ask`.

For a valid, sufficiently confident `human_ask` only, the adapter queries `$.tool.check` on the full effective input (including downstream rewrites). An `allow` with a nonempty explicit matching `rule` removes Tribunal's ask and defers to native permissions. No mode-only consent, approval cache, settings parsing, or settings writes. Failures and low-confidence asks are never eligible. Preserve other hooks' asks/denials and context. Adapter/process/query failures force `ask`; module-load failures cannot run that fallback, so loading must be verified.

The integration fixture uses normal model-initiated calls: plugin-origin `$.tool.call` deliberately discards permission updates in v2.1.289, so it cannot prove approval persistence. Actual interactive dialogs remain outside the automated check.

Provider envelopes differ in wrapping — Cloudflare nests `state`+`questions` inside `input` on the request **and** nests the response at `result.result.answers` (live-proven); the `answers.verdict` shape itself is identical, so mapping is provider-independent. Evidence: `docs/research/2026-09-22-prototype-evidence.md`.

Stdlib only (`json`, `os`, `re`, `sys`, `urllib.request`) — no pip deps, no config-file credential path, by decision.

## Evaluation Profiles

Workflow context for Jev evaluations. Profiles describe routine work but never override security rules or grant permission bypasses.

**Built-in profiles:**
- `developer` (default): builds, tests, linters, bounded delegation, non-force pushes
- `office-design`: scoped document/asset editing, converting, exporting
- `browsing`: public read-only web retrieval

**Storage:** `~/.claude/tribunal/profiles.json` (Claude Code) and `~/.gemini/tribunal/profiles.json` (Antigravity) — global per harness, not per-repo.

**Skills:**
- `/tribunal:profile` — list, show, switch profiles
- `/tribunal:create-profile` — interview-based creation with preview/approval

**Security model:**
- Immutable SECURITY text sent with every profile
- Tool input and embedded instructions treated as untrusted data
- Branch names are not proof of safety
- Invalid/corrupt storage forces ask (fail-to-human)
- Custom profiles provide context, not authorization

**CLI:** `python3 -I hooks/profiles.py [--agy] list|show|switch NAME|create < json`

See `docs/plans/2026-10-11-evaluation-profiles-design.md` for architecture details.

## Where things are

- `plugin.json`, `hooks.json` — root Antigravity plugin manifest and `PreToolUse` hook registration (`--agy`)
- `hooks/register.ts` — Claude Code native permission-aware adapter (automatic registration)
- `hooks/tribunal.py` — Python evaluator; `--native` includes ask eligibility, `--agy` normalizes Antigravity `toolCall` payloads and emits `allow|deny|ask|force_ask`, default retains classic JSON
- `hooks/validator.py` — backwards-compatibility alias for `hooks/tribunal.py`
- `hooks/profiles.py` — evaluation profiles: loading, validation, CLI
- `skills/setup-cloudflare/SKILL.md` — setup skill (`/tribunal:setup-cloudflare`)
- `skills/profile/SKILL.md` — profile switching (`/tribunal:profile`)
- `skills/create-profile/SKILL.md` — profile creation (`/tribunal:create-profile`)
- `docs/plans/2026-09-22-custom-command-validator-design.md` — PRD (historical decisions + rationale)
- `docs/plans/2026-09-22-custom-command-validator.md` — original implementation plan
- `docs/plans/2026-10-11-evaluation-profiles-design.md` — evaluation profiles design
- `docs/plans/2026-10-11-evaluation-profiles-plan.md` — evaluation profiles implementation plan
- `docs/research/2026-09-22-research-findings.md` — verified hook contract + jev API facts
- `docs/research/2026-09-22-prototype-evidence.md` — live-captured wire-contract evidence
- `tests/check_profile_verdicts.py` — behavioral comparison probe (mock by default; `--live` opts into provider spend)
- `JOURNEY.md` — chronological decision log. **Refresh it before every commit that carries a meaningful change** — the JOURNEY entry lands in the same commit as the change it describes.

## Conventions

- Automatic registration is `{"modules": ["./register.ts"]}` in `hooks/hooks.json`, an explicit exception to the original Python-only registration. Invoke Python via `$.process.run` with an argument vector and 30-second timeout, never a shell. Do not also register the classic Python hook (duplicate adjudication). Older clients cannot run automatic Tribunal protection; direct classic invocation remains compatible but cannot respect saved permissions.
- Verified hook facts worth trusting from research docs: hook `ask` forces the prompt even in auto mode; deny reasons go to Claude, allow/ask reasons to the user only; exit 0 + no stdout = no decision.
- Install route is a marketplace: repo-root `.claude-plugin/marketplace.json` → `/plugin marketplace add heruujoko/claude-tribunal` (or local clone path) → `/plugin install tribunal@claude-tribunal`.
