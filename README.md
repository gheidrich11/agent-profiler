# agent-profiler

An **on-demand, observe-only profiler** for Claude Code sessions. It reads
Claude Code hook events (and, from Phase 2, local OpenTelemetry output) to
attribute token/cost and tool-call usage to the responsible agent and stage,
then renders a descriptive digest on demand via `/profile`.

It is a **reader of telemetry, never a self-reporting meter**. It never blocks,
denies, or alters a tool call or session, and it persists **metadata only** —
never prompt text, file contents, or tool inputs/outputs.

> Status: **Phase 1 (MVP spine)** — hooks-only attribution + terminal digest.
> Cost/OTEL (Phase 2) and the HTML report (Phase 3) are not built yet.

## Requirements
- Claude Code.
- Python 3 on `PATH` as `python` (this repo's hook calls `python`; on POSIX
  hosts you may need to change it to `python3` in `hooks/hooks.json`).

## Install (local marketplace)
From the directory that contains this repo:

```
/plugin marketplace add ./agent-profiler
/plugin install agent-profiler@agent-profiler-local
```

Then confirm registration:

```
/hooks          # PostToolUse -> agent-profiler should appear
/profile        # the command should be listed
```

Alternatively, for quick local iteration without installing:

```
claude --plugin-dir ./agent-profiler
```

## Use
Work normally in a session. Every tool call is logged asynchronously by the
`PostToolUse` hook. Then:

```
/profile
```

You get a terminal digest for the most recently active session:
- tool usage by bucket (read / write / command / agent / other),
- per-agent subagent token + tool-call counts (from hook data),
- a cost line (currently "OTEL not enabled"),
- a recent-call timeline.

`/profile <session-fragment>` profiles a specific session; the underlying
script also accepts `--all` to list known sessions.

## Where data lives
Event logs are written to `${CLAUDE_PLUGIN_DATA}/events/<session>.jsonl`
(`~/.claude/plugins/data/<id>/...`), outside this repo and never committed.
Internal hook errors go to `${CLAUDE_PLUGIN_DATA}/debug.log` only — never to
the session or your terminal.

## Privacy
Records contain metadata only: timestamps, session id, tool name, bucket,
a hashed cwd, subagent type/id, token counts, and durations. No prompts, file
contents, or tool I/O are ever stored.

## Layout
```
agent-profiler/
  .claude-plugin/
    plugin.json          # manifest
    marketplace.json     # local marketplace entry (source: "./")
  hooks/hooks.json       # PostToolUse -> scripts/log_event.py (async)
  commands/profile.md    # /profile command
  scripts/
    log_event.py         # PostToolUse handler: classify + append JSONL
    profile.py           # /profile: read -> render terminal digest
  config/
    efficiency.config.example.yaml
  KNOWN-DRIFT.md         # doc-drift notes (Phase 0)
```

See `KNOWN-DRIFT.md` for verified-vs-snapshot doc differences.
