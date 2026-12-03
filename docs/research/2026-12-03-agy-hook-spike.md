# Antigravity (`agy`) Hook Wire-Contract Spike

**Date:** 2026-12-03  
**Client tested:** `agy` CLI `v1.5.22` (macOS)  
**Harness setup:** Throwaway workspace `/tmp/agy-tribunal-spike` with `.agents/hooks.json` (`PreToolUse`, `matcher: "*"`, `command: "python3 ./hook.py"`).

## 1. Live-Captured `PreToolUse` Input Payloads

Captured directly from `stdin` via `agy -p "Read sample.txt and run pwd"`:

### `read_file`
```json
{
  "artifactDirectoryPath": ".../brain/<id>",
  "conversationId": "<id>",
  "cwd": "/tmp/agy-tribunal-spike",
  "hookEventName": "PreToolUse",
  "lastUserInput": "Read sample.txt and run pwd",
  "modelName": "gemini-4-neon-medium",
  "rootConversationId": "<id>",
  "stepIdx": 2,
  "toolCall": {
    "args": {
      "Path": "/tmp/agy-tribunal-spike/sample.txt"
    },
    "id": "call_16086057243276389979",
    "name": "read_file"
  },
  "transcriptPath": ".../transcript_full.jsonl",
  "workspacePaths": ["/tmp/agy-tribunal-spike"]
}
```

### `run_command`
```json
{
  "artifactDirectoryPath": ".../brain/<id>",
  "conversationId": "<id>",
  "cwd": "/tmp/agy-tribunal-spike",
  "hookEventName": "PreToolUse",
  "lastUserInput": "Read sample.txt and run pwd",
  "modelName": "gemini-4-neon-medium",
  "rootConversationId": "<id>",
  "stepIdx": 3,
  "toolCall": {
    "args": {
      "CommandLine": "pwd",
      "WaitMsBeforeAsync": 5000,
      "toolSummary": "Print working directory"
    },
    "id": "call_16086057243276387812",
    "name": "run_command"
  },
  "transcriptPath": ".../transcript_full.jsonl",
  "workspacePaths": ["/tmp/agy-tribunal-spike"]
}
```

## 2. Live-Verified Decision & Failure Behavior

Tested with `agy -p "Run the command: touch /tmp/agy-tribunal-spike/ran_<mode>" --print-timeout 25s`:

| Hook Response | Command Executed? | Observed `agy` Behavior |
|---|---|---|
| `{"decision": "allow", "reason": "spike allow"}` | Yes | Ran `read_file` and `run_command` without prompting |
| `{"decision": "deny", "reason": "spike deny"}` | **No** | Blocked with `tool call denied by pre-tool hook: spike deny` |
| `{"decision": "force_ask", "reason": "spike force_ask"}` | **No** | Required permission prompt; auto-denied in headless `-p` mode |
| Exit code `1` (stderr: `spike error`) | **No** | **Fail-closed:** blocked with `JSON hook ... failed: command failed: exit status 1, stderr: spike error` |
| Invalid stdout (`not valid json`) | **No** | **Fail-closed:** blocked with `failed to unmarshal result from hook ... via protojson` |

## 3. Key Takeaways for Tribunal

1. **CamelCase protojson contract:** `toolCall.name`, `toolCall.args`, and `cwd` are the canonical fields to normalize. Shell commands live at `toolCall.args.CommandLine` under `toolCall.name == "run_command"`.
2. **Native 4-way decision maps cleanly to Tribunal:**
   - `allowed` → `"allow"`
   - `rejected` → `"deny"`
   - Confident `human_ask` (`respect_saved_permission=True`) → `"ask"` (respects `agy`'s "Always Allow" cache natively)
   - Low-confidence / error / oversized / corrupt profile (`respect_saved_permission=False`) → `"force_ask"` (ignores cached permissions)
3. **Fail-to-human / fail-closed invariant holds:** Both explicit `force_ask` and unexpected hook crashes (`exit 1` / invalid JSON) prevent execution rather than failing open.
4. **Native plugin layout:** Per Antigravity's plugin specification, native plugins with root `plugin.json` load `hooks.json` directly from the plugin root and do not run Claude extension staging on `hooks/hooks.json`.
