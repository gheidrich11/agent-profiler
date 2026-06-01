---
description: Show the agent-profiler digest for the current session (per-agent tokens, tool buckets, timeline). Descriptive only.
disable-model-invocation: true
---

Run the agent-profiler terminal digest and show the user the result.

Execute exactly this with the Bash tool (the `${...}` paths are substituted by Claude Code at load time):

```
python "${CLAUDE_PLUGIN_ROOT}/scripts/profile.py" --data-dir "${CLAUDE_PLUGIN_DATA}"
```

If the user supplied an argument after `/profile` (for example a session id fragment), append it as `--session <value>`.

Then print the script's stdout to the user verbatim inside a fenced code block. This profiler is **descriptive only**: do not rank, highlight, flag values as good/bad/wasteful, or recommend changes. Report the numbers as-is.
