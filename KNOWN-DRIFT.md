# KNOWN-DRIFT.md

Drift between the handoff's 2026-05-29 doc snapshot and the live Claude Code
references re-verified on **2026-05-30** (Phase 0 task). Carry this forward into
Phase 2 (OTEL re-verification).

## Confirmed correct (no change needed)
- **`${CLAUDE_PLUGIN_ROOT}` / `${CLAUDE_PLUGIN_DATA}`** both exist and are
  exported to hook processes and substituted inline in skill/command content.
  `${CLAUDE_PLUGIN_DATA}` resolves to `~/.claude/plugins/data/{id}/` and
  survives plugin updates. Safe to use as the event-log/ledger location.
- **PostToolUse stdin fields**: `session_id`, `transcript_path`, `cwd`,
  `permission_mode`, `hook_event_name`, `tool_name`, `tool_input`,
  `tool_response` — matches the handoff appendix assumptions.
- **`async: true`** on a hook handler runs it in the background without
  blocking — this is the documented mechanism for the FR-8 / NFR-1 contract.
- **Exit codes**: exit 0 = success (stdout goes to debug log, NOT the
  transcript, for PostToolUse). PostToolUse *cannot block* the tool anyway
  (the tool already ran) — an even stronger guarantee than the handoff assumed.
- **Tool matchers / buckets** (Write|Edit, Read, Bash, Agent) confirmed; using
  `matcher: "*"` so every tool is logged (needed for the "other" bucket).

## Drift found
1. **`marketplace.json` location.** Handoff §2 places `marketplace.json` at the
   repo root. Live docs require it at **`.claude-plugin/marketplace.json`**.
   - Resolution: moved it into `.claude-plugin/`. Both manifests now live there
     (allowed). The marketplace plugin entry uses `"source": "./"` so the repo
     root is simultaneously the marketplace and the single plugin. The entry
     declares no components (only name/source/description/version), so there is
     no "conflicting manifests" error with `plugin.json`.

2. **Hook command form.** Docs recommend exec form (`command` + `args`) so
   `${CLAUDE_PLUGIN_ROOT}` is passed as one argument with no quoting/space
   issues. Adopted: `command: "python"`, `args: ["${CLAUDE_PLUGIN_ROOT}/scripts/log_event.py"]`.

## Platform note (this machine)
- Windows 11; Python 3.13 is on PATH as **`python`** (not `py`, not `python3`).
  The hook invokes `python`. On a POSIX host you may need `python3`.
- `claude` is not on the Bash-tool sandbox PATH, so `claude plugin validate`
  must be run from the user's normal terminal / inside Claude Code.

## Still to re-verify in Phase 2 (moving dependency)
- OTEL metric/field names: `claude_code.token.usage` (input/output/cacheRead/
  cacheCreation, by `model`) and `claude_code.cost.usage` (USD, by `model`,
  `agent.name`, `query_source`, `session.id`). Last verified 2026-05-29 by the
  handoff; re-check against the live monitoring docs before writing
  `otel_adapter.py`. Lock verified names inside that module only (NFR-6).
