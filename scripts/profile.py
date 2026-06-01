#!/usr/bin/env python3
"""/profile implementation, v1 (hooks-only terminal digest).

Reads the per-session event log written by log_event.py and renders a
descriptive terminal digest: tool buckets, per-agent subagent usage, a cost
placeholder ("OTEL not enabled" until Phase 2), and a recent-call timeline.

Descriptive only: no ranking, highlighting, or recommendations.
By default profiles the most recently active session (newest log file);
override with --session <id-fragment> or list everything with --all.
"""
import sys
import os
import json
import time
import argparse
from pathlib import Path
from collections import Counter


def resolve_data_dir(arg_value):
    if arg_value:
        return Path(arg_value)
    d = os.environ.get("CLAUDE_PLUGIN_DATA")
    if d:
        return Path(d)
    return Path.home() / ".agent-profiler" / "data"


def list_session_files(events_dir: Path):
    if not events_dir.exists():
        return []
    return sorted(events_dir.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)


def load_records(path: Path):
    recs = []
    try:
        with path.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    recs.append(json.loads(line))
                except Exception:
                    continue
    except Exception:
        pass
    return recs


def fmt_ts(ts):
    try:
        return time.strftime("%H:%M:%S", time.localtime(ts))
    except Exception:
        return "?"


def render(records, session_id: str) -> str:
    lines = []
    lines.append("agent-profiler  -  session " + session_id)

    if not records:
        lines.append("")
        lines.append("No tool activity recorded yet for this session.")
        lines.append("Work in the session (edit/read files, run commands), then run /profile again.")
        return "\n".join(lines)

    ts_vals = [r.get("ts") for r in records if isinstance(r.get("ts"), (int, float))]
    if ts_vals:
        lines.append(
            "window: " + fmt_ts(min(ts_vals)) + " -> " + fmt_ts(max(ts_vals))
            + "   (" + str(len(records)) + " tool calls)"
        )
    lines.append("")

    # --- Tool buckets ---
    buckets = Counter(r.get("bucket", "other") for r in records)
    lines.append("Tool usage by bucket")
    for b in ["read", "write", "command", "agent", "other"]:
        lines.append("  " + b.ljust(9) + str(buckets.get(b, 0)))
    lines.append("")

    # --- Per-agent subagent usage ---
    agent_recs = [r for r in records if r.get("bucket") == "agent"]
    lines.append("Per-agent subagent usage (from hooks)")
    if not agent_recs:
        lines.append("  (no subagent calls in this session)")
    else:
        for r in agent_recs:
            atype = r.get("agent_type") or "subagent"
            aid = r.get("agent_id") or "?"
            tokens = r.get("tokens")
            tuc = r.get("tool_use_count")
            if tokens == "unavailable":
                tok_str = "tokens unavailable (background launch)"
            elif isinstance(tokens, dict):
                tok_str = str(tokens.get("total")) + " tokens"
            else:
                tok_str = "tokens n/a"
            extra = (", " + str(tuc) + " tool calls") if tuc is not None else ""
            lines.append("  " + atype + " [" + str(aid) + "] - " + tok_str + extra)
    lines.append("")

    # --- Cost (deferred to Phase 2) ---
    lines.append("Estimated cost")
    lines.append("  OTEL not enabled - cost unavailable. Enable telemetry (Phase 2) for USD estimates.")
    lines.append("")

    # --- Timeline (compact, most recent last) ---
    lines.append("Timeline (most recent 20)")
    for r in records[-20:]:
        lines.append(
            "  " + fmt_ts(r.get("ts")) + "  "
            + str(r.get("bucket", "?")).ljust(8) + " "
            + str(r.get("tool_name", "?"))
        )
    if len(records) > 20:
        lines.append("  ... (" + str(len(records) - 20) + " earlier calls omitted)")

    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(prog="profile", add_help=True)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--session", default=None, help="session id fragment to match")
    ap.add_argument("--all", action="store_true", help="list all known sessions")
    args = ap.parse_args()

    events_dir = resolve_data_dir(args.data_dir) / "events"
    files = list_session_files(events_dir)

    if not files:
        print("agent-profiler - no sessions recorded yet.")
        print("The PostToolUse hook writes events as you work. Edit a file, then run /profile.")
        return

    if args.all:
        print("Known sessions (oldest -> newest):")
        for f in files:
            recs = load_records(f)
            print("  " + f.stem + "   (" + str(len(recs)) + " calls)")
        return

    if args.session:
        matches = [f for f in files if args.session in f.stem]
        if not matches:
            print("No session matching '" + args.session + "'.")
            print("Available: " + ", ".join(f.stem for f in files))
            return
        selected = matches[-1]
    else:
        selected = files[-1]  # newest mtime = the active session

    records = load_records(selected)
    print(render(records, selected.stem))


if __name__ == "__main__":
    main()
