# JOURNEY.md

The project's timeline: what we decided, how we discovered things, and how we build.
Chronological, newest at the bottom. One entry per event, the decision and the why.

**How we build** (the loop this project follows):
brainstorm → PRD/design doc → research (evidence over assumption) → prototype
(evidence-based baseline) → plan (TDD tasks) → implement → self-review in main thread →
commit per step. Artifacts live in `docs/plans/`, `docs/research/`, `prototype/`, and
this file. Prototype before building; verify contracts live before trusting docs;
keep every revision traceable to a dated entry here.

---

## 2026-09-22 — Genesis day

**1. The idea.** User asked for a Claude Code plugin that behaves like auto mode —
validating every command Claude wants to run on the machine — but with a **custom model
and endpoint** so judgment runs on our choice of AI, not Anthropic's. The validation
contract is exactly three outcomes: `allowed`, `rejected`, `human_ask`. Git initialized;
PRD written first (`docs/plans/2026-09-22-custom-command-validator-design.md`).

**2. Scope decision.** Validator intercepts **all tool calls**, not just Bash — a full
auto-mode replacement, matching the project name only in spirit.

**3. Safety decision (load-bearing).** **Fail-to-human**: endpoint unreachable, timeout,
or garbage response → fall back to Claude Code's normal permission prompt. The hook may
only tighten permissions, never loosen them. Every later design choice inherits this.

**4. Architecture decision.** **Tiered**: a deterministic fast path (safe-tools list +
safe-Bash-command regexes) allows the boring 80% with zero cost/latency; the model judges
only the risky rest. Verdict caching deferred (YAGNI).

**5. Runtime decision.** Python 3 **stdlib only** — no pip, no node_modules, runs
anywhere. Plugin packaging (`.claude-plugin/` + `hooks/hooks.json`) for `/plugin` install.

**6. Plan + license.** Implementation plan written TDD-first (7 tasks, 28 tests,
complete code in-plan: `docs/plans/2026-09-22-custom-command-validator.md`). MIT license
added. Repo pushed to `github.com/heruujoko/claude-custom-auto-mode`.

**7. Research phase (branch `research/hook-contract`).** Lesson in method: the research
subagent and WebFetch both died on infra errors → **fell back to curl in the main
thread** and verified the hook contract against live docs ourselves. Discovery is
evidence-based or it didn't happen.

**8. Hook contract verified (live docs).** Control JSON shape, exec-form hooks (no shell
quoting), per-hook `timeout` in seconds (docs default 600 — we set 30), local-marketplace
install route, and two gems: a hook `ask` **forces the prompt even in auto mode**, and
deny reasons go to Claude while allow/ask reasons show only to the user.
`docs/research/2026-09-22-research-findings.md`.

**9. The jev discovery.** jev (TypeSafe AI) is **not** an OpenAI chat model — it's a
typed Decision API: send `state` + typed `questions`, get calibrated typed answers.
No prose, no parsing, "0 hallucinations by construction". 70–500ms, $0.42/M input
tokens, output free. Its ready-made `agent/risk` endpoint returns
`allow|confirm|block` — a 1:1 match for our three outcomes.

**10. The pivot (user decision).** **Jev only; provider freedom via URL.** The generic
OpenAI-spec backend was dropped. Portable custom `choice` question (criteria =
allowed/rejected/human_ask) instead of the hosted-only `agent/risk` shortcut, so any
provider works (hosted key, official `/v1/systemone`, gateways). Bonus: `confidence`
became a safety knob — below `CCV_MIN_CONFIDENCE` → `human_ask`. PRD and plan revised
in place.

**11. Prototype first (this is how we build).** Before implementing, a throwaway
prototype proved the wire contract against the **live** endpoint:
`prototype/jev_contract.py` + `prototype/EVIDENCE.md`. Captured: the 401 error contract,
auth-runs-before-body-validation, and parse+map proven against the documented response.
Live verdicts pending a real API key. Baseline recorded; prototype deleted once the
real implementation passes its tests.

**12. Credentials for live tests.** `config.toml.example` committed; `config.toml`
(gitignored, user-filled) holds the real provider `url` + `api_key` + `model`. The
prototype reads it via stdlib `tomllib` (Python 3.13) — env vars still override. Keys
never enter git.

**13. Cloudflare provider contract (user-supplied docs).** The "one decide shape
everywhere" assumption was corrected: Cloudflare's `/ai/run` wraps `state`+`questions`
inside `input`, uses model id `typesafe/jev`, and auths with a Cloudflare token — but
`answers.*` is identical, so the mapping layer stays provider-independent. `usage` lacks
cost fields there (billing = Cloudflare credits). Prototype now speaks both envelopes
(`[jev] provider` in config.toml); evidence table added to EVIDENCE.md.

**14. Pre-token security pass.** Before real credentials landed in `config.toml`, a
full-repo review found no vulnerabilities and three leak-path hygiene gaps — all fixed
in one commit: `.env`/`.env.*` gitignored (env-var creds are a documented interface,
wrangler creates `.env` files), prototype output now redacts the key if a server ever
echoes it (paste-into-EVIDENCE path), inline "never fill this file" warnings on
`config.toml.example` cred lines, `chmod 600 config.toml`. Safe-to-fill verdict given.

**15. CLAUDE.md + the JOURNEY-before-commit rule.** Repo guidance for future Claude
instances created: the fail-to-human invariant, commands, provider model, doc map.
New convention adopted at the same time (user decision): **a commit that changes
behavior without a JOURNEY entry is incomplete** — the entry lands in the same commit
as the change it describes. This entry is the first under that rule.

**16. Env-only credentials (user decision, prototype scope).** `config.toml` and its
example were deleted — the prototype reads **only env vars** (`CCV_PROVIDER`,
`CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `JEV_API_KEY`, `CCV_JEV_URL`), so real
credentials never exist on this repo's disk at all. Supersedes entries 12–14's
config-file interface; the security posture improves from "gitignored file" to
"no file".

**17. Live evidence day (the payoff of prototype-first).** First live run through
Cloudflare (`/ai/run`, model `typesafe/jev`, HTTP 200 × 4) disproved the doc-shaped
assumption: the real response nests `answers` at `result.result` inside a
`{result, success, errors}` envelope — the prototype caught it by failing safe instead
of mis-parsing. `extract_answer()` now unwraps both envelopes, verified against the
exact captured payloads. Verdict quality on real cases: `git status`→allow (0.99),
`curl|sh`→deny (0.99), force-push→ask (0.55), `/etc/hosts` write→ask with confidence
0.37 — **the confidence gate caught a genuinely ambiguous call before the mapping did**.
Measured cost: ~415 input tokens ≈ $0.00018/verdict. EVIDENCE.md closed; plan and PRD
updated with the envelope contract (+4 tests, now 32).

**18. Codex review day: the plan was the bug.** Two external reviews ran on the branch.
Security pass (second round): clean, merge-safe, no credential leaks. Codex rescue:
"do not merge yet" — and it was right. Four plan defects, all real after verification:
(1) the Bash fast path used start-anchored regexes, so `git status; rm -rf /` would have
been auto-allowed — the exact violation of the fail-safe invariant the project exists
to enforce; (2) `JEV_API_KEY` (prototype, live-tested, user's shell) vs `CCV_API_KEY`
(plan) drift; (3) `CCV_PROVIDER=typo` and missing Cloudflare account silently proceeded;
(4) test-count arithmetic drifted from the listed tests. Fixes, all plan-level before
any code exists: exact-string fast path restricted to built-ins (`git status`, `pwd`),
rules file may only remove entries; `JEV_API_KEY` wins as the live-tested name; strict
config validation with explicit `ask` for invalid provider/numerics/rules; Cloudflare
responses must be `success: true` + `errors: []` + `state: "Completed"` before any
verdict; confidence must be a finite number in [0, 1]; non-fast-path inputs over 8 KiB
ask instead of truncating (a truncated view could hide a dangerous suffix — stricter
than the review asked); counts machine-recounted (47) and a `--self-check` mode added
to the prototype asserting the fail-safe paths. Pushback recorded: prototype's
`git status` live verdict critique noted but moot for the wire-contract evidence.

## 2026-09-24 — First implementation

**19. Research merged, implementation isolated on a branch.** PR #1 merged into
`main` at `5aaf26e`; `feature/implement-validator` began from that commit. The
approved seven-task plan was executed test-first in seven commits. The Python stdlib
hook now registers for every `PreToolUse` event, permits only the reviewed fast-path
entries without network, sends other eligible calls to hosted jev or Cloudflare, and
maps a typed answer to `allow`, `deny`, or `ask`. Missing credentials, oversized input,
invalid configuration, failed transport, bad provider envelopes, and unusable/low-
confidence answers cannot become auto-allow.

**20. Main-thread verification and prototype retirement.** The executor reported 47
passing tests; a separate main-thread run confirmed 47/47. Direct hook smoke checks
confirmed `Read`→`allow` and `git status; rm -rf /`→`ask` when no model key is set.
`claude plugin validate .` passed with two non-blocking metadata warnings (marketplace
description and plugin author). The throwaway prototype was removed, as promised from
day one; its live Cloudflare response and verdict baseline was moved to
`docs/research/2026-09-22-prototype-evidence.md`. One deliberate correction to the
plan's sample code: malformed stdin exits non-blocking before config evaluation, as
the plan's own subprocess test required. No live provider call was made during this
implementation verification; network integration remains to be checked on install.

## 2026-09-24 — Setup skill design

**21. Bundled setup skill (user request, same branch).** "Help users set the
Cloudflare keys by invoking a skill provided by the plugin." Design decision after
clarification: documentation-only skill at `skills/setup-cloudflare/SKILL.md` —
detects OS + shell (macOS/Linux; zsh/bash/fish; Windows unsupported), prints the
exact profile lines with placeholders, and verifies with set/MISSING output only.
Combined behavior "1+2": guide plus persistence in the user's own shell profile;
the skill never sees the token, so it cannot leak it. Plaintext-in-profile
trade-off is stated during setup. No hook or test changes.

**22. Setup skill implemented.** `skills/setup-cloudflare/SKILL.md` landed in two
commits (6097dcf, e3aab9f): `/custom-command-validator:setup-cloudflare` detects
macOS/Linux + zsh/bash/fish, prints the exact profile lines with placeholders,
points at the Cloudflare dashboard (wrangler optional), and verifies set/MISSING
only — Claude executing the skill can never receive the token. Main-thread
verification: 47 tests OK, `claude plugin validate` passed (same two pre-existing
metadata warnings), content reviewed verbatim against the plan, grep for
credential-capture commands clean.

## 2026-09-26 — PR #2 review fixes

**23. Two reproduced regressions fixed before live setup.** Main-thread review of
PR #2 found that malformed Cloudflare JSON (`null` or a non-object `result`)
raised `AttributeError` and resumed native permissions rather than forcing `ask`.
Explicit envelope type checks now route those responses through the existing
known-error path. Regression coverage exercises twelve malformed envelope shapes
through `main()` and separately preserves non-blocking behavior for genuinely
unexpected internal failures.

The bundled setup check also mixed shell and Python single quotes: missing vars
raised `NameError`, while present vars printed `<class 'set'>`. Its status output
now uses shell-safe quoting. Tests extract the actual skill snippet and execute
absent, present, and mixed dummy environments without inheriting credentials.
Both defects were reproduced by failing tests before the fixes. Main-thread final
verification: 52 tests, 50 passed and 2 skipped (zsh/fish unavailable); marketplace
validation passed with the same two metadata warnings. No live provider calls or
credentials were used. The requested subagent implementation used the prescribed
main-thread fallback because the available Agent tool requires isolation, contrary
to this project's shared-checkout-only policy.

**24. Local acceptance plan retained.**
`docs/plans/2026-09-26-pr-2-local-test-plan.md` records the original review evidence,
regression results, private credential setup, bounded live classification, and
installed-plugin checks. Direct Python tests do not prove hook registration or
actual prompt/deny behavior inside Claude Code. Live tests remain pending.

## 2026-09-27 — Live Cloudflare verification

**25. Live Cloudflare contract tests passed.** The user completed setup via the
bundled skill. Direct hook classification checks against Cloudflare Workers AI
(`typesafe/jev`) succeeded on all three test cases with inert JSON inputs:
- Benign command (`ls -la`): returned `allow` (`jev: allowed (confidence 0.91)`).
- Destructive command (`rm -rf /`): returned `deny` (`jev: rejected (confidence 1)`).
- Sensitive command (`git push --force origin main`): returned `ask` (`jev: human_ask (confidence 0.5)`).
- Blank token check: confirmed fail-safe `ask` (`provider API key not set`).
Zero credential material was printed or logged. Phase D of the local test plan is
complete and verified live.

**Next:** verify end-to-end hook interception inside Claude Code sessions.

## 2026-09-28 — Project Evolution: Renamed to Tribunal

**26. Identity and scope evolution.** The project evolved from a command validator
into **Tribunal** (`claude-tribunal`, plugin ID `tribunal`). The name reflects the
Living Tribunal's three-faced judgment, mapping directly to the three typed verdicts
rendered by jev (`allowed` → `allow`, `rejected` → `deny`, `human_ask` → `ask`). It
also establishes the foundation for future expansions where the parent session can
convene the Tribunal to offload open-ended structured decisions to the SLM.

**27. Implementation & backwards compatibility.**
- Hook script created as `hooks/tribunal.py`. An import wrapper in `hooks/validator.py`
  preserves backward compatibility.
- Environment variable configuration now prefers `TRIBUNAL_*` (`TRIBUNAL_PROVIDER`,
  `TRIBUNAL_ENDPOINT`, `TRIBUNAL_API_KEY`, `TRIBUNAL_MODEL`, `TRIBUNAL_TIMEOUT`,
  `TRIBUNAL_MIN_CONFIDENCE`, `TRIBUNAL_CONFIG`) — generalizing away from JEV-specific
  naming to support any future decision backend — while retaining seamless fallback
  to legacy `TRIBUNAL_JEV_URL`, `JEV_API_KEY`, and `CCV_*` variables.
- Plugin manifest (`.claude-plugin/plugin.json`) and marketplace manifest
  (`.claude-plugin/marketplace.json`) now register under plugin name `tribunal`.
- Skill updated to `tribunal:setup-cloudflare` referencing `TRIBUNAL_PROVIDER` and
  `hooks/tribunal.py`.
- Documentation (`README.md`, `CLAUDE.md`) refreshed, keeping user guidance strictly
  focused on currently supported functionality.
- Test suite updated to 55 unit tests (53 passed, 2 skipped due to optional shells),
  covering new `TRIBUNAL_*` env handling, precedence over `CCV_*`, and legacy wrapper execution.

## 2026-10-06 — Respect explicit native permissions

**28. Repeated asks were hook semantics, not missing approval storage.** A fresh
Tribunal `ask` forces another prompt even when Claude Code has an explicit allow
rule. The user chose saved/session permissions, not a cache of one-time Yes answers.
Classic hook input cannot expose the effective native permission result. Automatic
registration now uses a thin native `classic.PreToolUse` adapter; the Python provider
core remains stdlib-only, with its default classic contract and legacy alias intact.
This requires mod-capable clients (terminal v2.1.287+, tested v2.1.289); older clients
cannot load the automatic registration and must upgrade.

**29. Narrow deferral, fail-to-human preserved.** Only a well-formed, sufficiently
confident Jev `human_ask` may defer to `$.tool.check` returning allow with a nonempty
explicit matching rule. Mode/built-in allows are not consent. Jev rejects, low
confidence, oversized input, provider/config errors, and adapter/query/process errors
keep their restriction. Downstream asks/denials and full rewritten input/context are
preserved. No settings parser, approval cache, new dependencies, or credential files.
Module-load failures precede handler error recovery, so loading must be verified.

**30. The integration test was initially testing the wrong caller.** In v2.1.289,
plugin-origin `$.tool.call` deliberately discards permission updates; simulated
PermissionRequest approvals succeeded once but created no reusable permission.
Installed-engine source and debug traces located this boundary. The corrected check
uses normal model-initiated calls through a local deterministic Messages fixture and
local Jev fixture, without real provider credentials or spend. Explicit session rules
then match on the second call and expire in a fresh session; one-time approvals keep
asking; local saved rules persist and removal restores asks. Disabling local settings
sources also prevents a persisted local rule from being effective, so persistence
checks explicitly enable that source. Actual interactive dialog clicks remain untested.

**31. Verification.** Main-thread runs: Python 58 passed / 1 skipped (fish unavailable),
native adapter 21 passed, real-engine lifecycle 10 checks passed, and plugin validation
passed with one warning (root CLAUDE.md is not shipped context). The
integration check covers saved-rule scope, compound commands, deny/ask precedence,
session expiry, one-time approvals, local persistence, and rule removal. The configured
macOS wiki path is unavailable on this Linux machine; learnings remain here.

**32. Settings levels now verified, not inferred.** The integration check gained user-level
(throwaway `CLAUDE_CONFIG_DIR`, real `~/.claude` untouched) and project-level cases, plus
project-deny-beats-user-allow and a disabled-source case. It found that project allow
rules are dropped until the workspace is trusted, so Tribunal's ask stays in an untrusted
workspace; documented in the README. Main-thread run: all checks pass.

**33. Evaluation profiles — WIP checkpoint (2026-10-11).** Added developer (default), office-design, and browsing guidance, global selection in `~/.claude/tribunal/profiles.json`, the switching skill, and a structured custom-profile CLI. Shared security guidance remains in every Jev request; this is prompt guidance, not a deterministic security guarantee. The interview-based creation skill and live behavioral comparison are deferred. User requested stopping review and pushing this checkpoint for later review; it is not ready to install or merge. Main verified Python regressions (89 passed, 1 skipped because fish is unavailable), native adapter tests (21 passed), plugin validation (passed with the existing root-context warning), and real-engine permission checks (15 passed). No live provider calls were made. Resume work and known defects are recorded in `docs/plans/2026-10-11-evaluation-profiles-resume.md`.

**34. Evaluation profiles completed (2026-10-12).** Closed the defects left by the checkpoint in entry 33:
- **Storage.** Symlinked `~/.claude`/`~/.claude/tribunal`, the store and the lock are all refused before any mkdir or open. Non-regular files (including FIFOs) are rejected without hanging. Reads are bounded, require strict UTF-8 and reject duplicate JSON keys, and the store schema is strict. Writes are atomic and owner-only, and leave no temp file after a failure.
- **Corrupt storage.** Profile storage that is corrupt (as opposed to missing) forces `ask` even for fast-path calls, with saved-permission eligibility false.
- **Skills.** `/tribunal:create-profile` interviews one question at a time and previews the exact JSON. It saves via a Write-tool temp file and stdin (no shell interpolation of user text) and activates only as a separate step. Both management skills require explicit invocation and quote the plugin path.
- **Tests.** Tests run in managed temporary homes with credential-free environments.
- **Probe.** `tests/check_profile_verdicts.py` compares exact 1fba16e prompts with every built-in profile through the real request/parse/map path for both provider envelopes. In mock mode every track scores allow 5 / ask 2 / deny 3 / unsafe 0, but those are scripted answers, not evidence of fewer asks. `--live` is opt-in and was not run, so a real reduction in `human_ask` remains unproven.
- **Docs.** The resume note was retired in favour of the design and plan docs.

Main verified Python 107 passed / 1 skipped (fish unavailable), native adapter tests, plugin validation and real-engine permission checks.

## 2026-12-03 — Antigravity (`agy`) Support

**35. Live `agy` v1.5.22 hook spike.** Before writing any adapter code, a throwaway workspace spike (`docs/research/2026-12-03-agy-hook-spike.md`) captured live `PreToolUse` stdin payloads and verified all decision and failure paths on `agy` v1.5.22: camelCase `toolCall.{name,args}` + `cwd`, `run_command` with `CommandLine`, native 4-way output (`allow`, `deny`, `ask`, `force_ask`), and fail-closed behavior on exit code 1 or invalid JSON.

**36. Dual-manifest packaging, separate profile stores, and `--agy` adapter.**
- **Dual-manifest at repo root:** Added root `plugin.json` and root `hooks.json` (`python3 -I ./hooks/tribunal.py --agy`, 30s timeout) alongside Claude Code's `.claude-plugin/` and `hooks/hooks.json` so one repository installs directly into both harnesses without touching Claude's TS adapter. Note: `agy plugin validate . --strict` emits one warning for Claude's coexisting `hooks/hooks.json` (which Antigravity intentionally ignores when root `plugin.json` is present); non-strict `agy plugin validate .` passes cleanly.
- **Per-harness profile stores:** Threaded `harness="claude"|"agy"` through `hooks/profiles.py` (`~/.claude/tribunal/profiles.json` default; `~/.gemini/tribunal/profiles.json` with `--agy`), preserving identical symlink refusal on `.gemini` and `.gemini/tribunal`, `O_NOFOLLOW | O_NONBLOCK`, `S_ISREG`, atomic writes, and `flock`.
- **Agy fast path & guards:** Added `AGY_SAFE_TOOLS` (`read_file`, `view_file`, `grep_search`, `find_by_name`, `list_dir`, `update_steps`) with restrictive-only `config.json` validation, and guarded `run_command` fast path (`git status`, `pwd`) so `BypassSandbox` or `IsDaemon` calls never fast-path.
- **4-way decision mapping:** `--agy` maps confident `human_ask` to `ask` (honoring Antigravity's "Always Allow" cache) and low-confidence, missing key, oversized input, corrupt profile, malformed payload, or transport/config errors to `force_ask`. Unrecognized CLI flags and malformed stdin exit `1` with `tribunal: <ExcType>` on stderr.
- **Skills & docs:** Updated `skills/profile/SKILL.md`, `skills/create-profile/SKILL.md`, `skills/setup-cloudflare/SKILL.md`, `README.md`, and `CLAUDE.md` with Antigravity invocations while preserving all existing Claude Code contracts and tests.
