#!/usr/bin/env python3
"""PostToolUse handler for agent-profiler.

Observe-only. Reads the PostToolUse event JSON from stdin, classifies the tool
into a bucket, and appends ONE metadata-only JSONL record to the per-session
event log under ${CLAUDE_PLUGIN_DATA}/events/<session>.jsonl.

Contract (non-negotiable):
- Never blocks a tool call or session (registered async; PostToolUse cannot
  block regardless).
- Never writes to stdout/stderr in the normal path; ALWAYS exits 0.
- Persists METADATA ONLY: never prompt text, file contents, or tool I/O.
- Any internal failure is written to the plugin's own debug log only.
"""
import sys
import os
import json
import time
import hashlib
from pathlib import Path

SCHEMA_VERSION = 1

# §61 of the handoff: bucket Write|Edit=write, Read=read, Bash=command,
# Agent=agent, everything else=other. (MultiEdit is intentionally not matched.)
BUCKET_BY_TOOL = {
    "Write": "write",
    "Edit": "write",
    "Read": "read",
    "Bash": "command",
    "Agent": "agent",
}


def data_dir() -> Path:
    d = os.environ.get("CLAUDE_PLUGIN_DATA")
    if d:
        return Path(d)
    # Degraded fallback: never write inside the plugin root (it is ephemeral).
    return Path.home() / ".agent-profiler" / "data"


def debug(msg: str) -> None:
    try:
        p = data_dir() / "debug.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass  # last resort: swallow — must never surface


def classify(tool_name: str) -> str:
    return BUCKET_BY_TOOL.get(tool_name, "other")


def short_hash(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()[:12]


def _first(d: dict, *keys):
    """Return the first non-None value among keys (tolerates response-shape
    drift: e.g. totalTokens vs subagent_tokens)."""
    for k in keys:
        v = d.get(k)
        if v is not None:
            return v
    return None


def extract_agent_usage(tool_input, tool_response):
    """For the Agent tool, pull per-subagent metadata from the response.

    Returns (agent_id, agent_type, tokens, duration_ms, tool_use_count).
    tokens is a dict of counts, the string "unavailable" (background launch),
    or None. No prompt/description text is ever read.
    """
    agent_type = None
    if isinstance(tool_input, dict):
        agent_type = tool_input.get("subagent_type")

    agent_id = None
    tokens = None
    duration_ms = None
    tool_use_count = None

    if isinstance(tool_response, dict):
        status = tool_response.get("status")
        agent_id = tool_response.get("agentId") or tool_response.get("agent_id")
        if status == "async_launched":
            # Known gap: background subagents return no usage. Expected, not an error.
            tokens = "unavailable"
        else:
            # Accept both observed response shapes (totalTokens/... and
            # subagent_tokens/tool_uses/duration_ms) so attribution survives
            # response-key drift between Claude Code versions.
            usage = tool_response.get("usage")
            total = _first(tool_response, "totalTokens", "subagent_tokens")
            if isinstance(usage, dict) or total is not None:
                tokens = {
                    "total": total,
                    "usage": usage if isinstance(usage, dict) else None,
                }
            duration_ms = _first(tool_response, "totalDurationMs", "duration_ms")
            tool_use_count = _first(tool_response, "totalToolUseCount", "tool_uses")

    return agent_id, agent_type, tokens, duration_ms, tool_use_count


def build_record(event: dict) -> dict:
    session_id = event.get("session_id") or "unknown-session"
    tool_name = event.get("tool_name") or "unknown"
    tool_input = event.get("tool_input")
    tool_response = event.get("tool_response")
    cwd = event.get("cwd") or ""

    bucket = classify(tool_name)
    record = {
        "ts": time.time(),
        "session_id": session_id,
        "agent_id": None,
        "agent_type": "main",
        "tool_name": tool_name,
        "bucket": bucket,
        "subtype": None,
        "duration_ms": None,
        "cwd_hash": short_hash(cwd) if cwd else None,
        "tokens": None,
        "tool_use_count": None,
        "stage": None,
        "schema_version": SCHEMA_VERSION,
    }

    if bucket == "agent":
        agent_id, agent_type, tokens, duration_ms, tuc = extract_agent_usage(
            tool_input, tool_response
        )
        record["agent_id"] = agent_id
        record["agent_type"] = agent_type or "subagent"
        record["tokens"] = tokens
        record["duration_ms"] = duration_ms
        record["tool_use_count"] = tuc

    return record


def append_record(record: dict) -> None:
    out_dir = data_dir() / "events"
    out_dir.mkdir(parents=True, exist_ok=True)
    session_id = record["session_id"]
    safe = "".join(c if (c.isalnum() or c in "-_") else "-" for c in session_id)
    out_file = out_dir / (safe + ".jsonl")
    with out_file.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, separators=(",", ":")) + "\n")


def main() -> None:
    try:
        raw_bytes = sys.stdin.buffer.read()
    except Exception as e:
        debug("stdin read failed: " + repr(e))
        return
    # Read bytes and decode with utf-8-sig: drops a leading BOM and avoids the
    # Windows locale-encoding surprises that os-default stdin decoding causes.
    try:
        raw = raw_bytes.decode("utf-8-sig")
    except Exception:
        raw = raw_bytes.decode("utf-8", "replace").lstrip("﻿")
    if not raw or not raw.strip():
        # Make the most informative failure observable: distinguishes
        # "hook ran but stdin was empty" (async-delivery issue) from
        # "hook never ran" (no debug.log appears at all).
        debug("empty stdin: len=%d plugin_data=%s" % (
            len(raw_bytes), bool(os.environ.get("CLAUDE_PLUGIN_DATA"))))
        return
    try:
        event = json.loads(raw)
    except Exception as e:
        debug("json parse failed: " + repr(e))
        return
    try:
        record = build_record(event)
        append_record(record)
    except Exception as e:
        debug("handler failed: " + repr(e))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        debug("top-level failed: " + repr(e))
    sys.exit(0)
