# Agent Profiler — Engineering Handoff & Phased Implementation Plan

**Plugin:** `agent-profiler` · **Command:** `/profile` · **Target version:** 0.1.0 (MVP)
**Source of truth:** `PRD.md` / `PRD.json` (Draft for build, last updated 2026-05-29)
**Handoff status:** Ready to build · **Scope:** MVP = PRD Goals 1 & 2 + descriptive visualization. Goal 3 is deferred to Phase 5 (the PRD's "Phase 2").

---

## How to use this document

This is a cold-start handoff: an engineer should be able to pick it up without prior context and execute the build phase by phase. Each phase has a **Goal**, the **PRD requirements it satisfies**, concrete **build tasks**, and a **validation gate** — a list of checks you actually run (commands, file inspections, demo steps) before declaring the phase done. Do not advance to the next phase until the current phase's gate passes. The traceability matrix in §5 lets you confirm every functional requirement is covered by exactly one validation step.

---

## 1. Context in brief

`agent-profiler` is an **on-demand profiler** for Claude Code agent workflows, shipped as a Claude Code plugin. It instruments a running session, attributes token/cost and tool-call usage to the responsible agent and stage, and renders an on-demand digest (terminal plus an exportable self-contained HTML report).

The defining design constraint: it is a **reader of telemetry, never a self-reporting meter**. It reads Claude Code hook events and OpenTelemetry (OTEL) output rather than asking the model how much it used. It is **observe-only** — it must never block, deny, or alter a tool call or session.

The MVP delivers monitoring + summarization + a **descriptive** visualization canvas. Any logic that *highlights*, *ranks*, or *recommends* is explicitly out of MVP scope and reserved for Phase 5.

---

## 2. Architecture & repository layout

The plugin is local-first and single-machine. Components live at the plugin root; only `plugin.json` lives under `.claude-plugin/`.

```
agent-profiler/
├── .claude-plugin/
│   └── plugin.json            # plugin manifest (name, version, entry points)
├── marketplace.json           # marketplace entry for /plugin marketplace add
├── hooks/
│   └── hooks.json             # PostToolUse hook registration → log script
├── commands/
│   └── profile.md             # /profile command definition (invokes digest script)
├── scripts/
│   ├── log_event.py           # PostToolUse handler: buckets call, appends JSONL (async, exit 0)
│   ├── profile.py             # /profile implementation: read → reconcile → render
│   ├── otel_sink.py           # minimal local OTLP/console capture → ledger JSONL
│   ├── otel_adapter.py        # isolates OTEL field parsing (NFR-6 boundary)
│   └── report_html.py         # self-contained HTML renderer (embedded charts, no CDN)
├── config/
│   └── efficiency.config.example.yaml  # stage→tag map, log path, (Phase 5) thresholds
└── README.md                  # install + enable-OTEL instructions
```

**Data locations (runtime, never committed):**
- Event log + ledger + debug log under `${CLAUDE_PLUGIN_DATA}`.
- Scripts resolve their own paths via `${CLAUDE_PLUGIN_ROOT}` so they work regardless of the session's working directory.

**Data flow:** `tool call completes → PostToolUse hook → log_event.py appends one JSONL record`. Separately, if enabled, `OTEL exporter → otel_sink.py → ledger JSONL`. On demand, `/profile → profile.py reads both, reconciles by session_id, renders`.

---

## 3. Technical ground truth & constraints

These are non-negotiable facts the build must respect. Several correct earlier assumptions — read them before writing code.

- **Tool matchers:** bucket `write` from `Write|Edit` (use `Edit`, which has `replace_all`; **do not** rely on `MultiEdit` — it is not in the current tool list). Bucket `read`=`Read`, `command`=`Bash`, `agent`=`Agent`, everything else=`other`.
- **Per-agent token attribution comes from hooks, not OTEL alone.** Extract it from the `Agent` tool's `tool_response` (`usage`, `totalTokens`, `totalDurationMs`, `totalToolUseCount`, `agentId`). OTEL's `agent.name` is a secondary/reconciliation source.
- **Background subagents are a known gap.** A `run_in_background: true` subagent returns `status: "async_launched"` with no usage. Record the launch with usage fields `null`/`unavailable` — this is expected, not an error.
- **`PostToolUse` is observe-only and cannot block.** The logging hook must run `async` and **exit 0 even on internal failure**, writing any error only to its own debug log (never to stdout/context).
- **Metadata only.** Never persist prompt text, file contents, or tool inputs/outputs. The origin project is security-sensitive; content capture is out of scope and would only ever be added later behind explicit opt-in.
- **No egress.** No external collector, Prometheus, Grafana, or hosted backend. OTEL capture writes to a local sink only; the only network traffic is standard inference.
- **OTEL is beta and field names may change.** All OTEL parsing must sit behind `otel_adapter.py` (NFR-6) so a field rename breaks one isolated module, never the hooks pipeline or `/profile`. **Re-verify OTEL field/metric names against the live Claude Code monitoring docs at the start of Phase 2** — they were last verified 2026-05-29 and are explicitly flagged as a moving dependency.
- **USD cost is estimated, not billed.** Always label it as estimated; the durable value is *relative* breakdowns.

---

## 4. Phased implementation plan

Phases 1–4 are the MVP and map to PRD milestones M1–M4. Phase 0 is setup. Phase 5 is the deferred opinionated layer. Build strictly in order: Phase 2 depends on the Phase 1 event log; Phase 3 renders what Phases 1–2 produce; Phase 4 hardens all of it.

---

### Phase 0 — Environment & prerequisites

**Goal:** A reproducible local environment in which the plugin can be installed and validated.

**Build tasks**
1. Confirm a working Claude Code install and a throwaway test project to profile.
2. Confirm a Python runtime is available to Claude Code's hook execution environment.
3. Create the repo skeleton from §2 (empty stubs are fine).
4. Re-read the live Claude Code references for hooks, plugins, and monitoring/OTEL; note any drift from the PRD's 2026-05-29 snapshot.

**Validation gate**
- [ ] `claude --version` succeeds and a sample project opens.
- [ ] A trivial Python script runs in the same environment Claude Code will invoke hooks from.
- [ ] Repo tree matches §2; `git init` done; runtime data paths are git-ignored.
- [ ] Any doc drift (esp. OTEL field names) is written into a `KNOWN-DRIFT.md` note for Phase 2.

**Exit criteria:** Environment reproducible; no unknowns about runtime or layout remain.

---

### Phase 1 — Hooks MVP: scaffold, attribution log, terminal digest (M1)

**Goal:** Install the plugin, capture every synchronous tool call with correct attribution, and print a hooks-only terminal digest. This is the demoable spine.

**Satisfies:** FR-1, FR-2, FR-4, FR-5, FR-6, FR-8, FR-12 (hooks-only path), FR-14 (degraded path is the default here); NFR-1, NFR-2, NFR-3, NFR-4.

**Build tasks**
1. Author `.claude-plugin/plugin.json` and `marketplace.json` so the plugin installs via `/plugin marketplace add` → `/plugin install` and registers hooks + the `/profile` command. *(FR-1)*
2. Author `hooks/hooks.json` registering a `PostToolUse` hook that invokes `scripts/log_event.py` via `${CLAUDE_PLUGIN_ROOT}`. *(FR-2)*
3. Implement `log_event.py`: classify the tool into a bucket; append **one JSONL record** of metadata only (`ts`, `session_id`, `agent_id`/`agent_type`, `tool_name`, `bucket`, `subtype`, `duration_ms`, `cwd_hash`, `stage`, `schema_version`). Run `async`; trap all errors; **exit 0**; write errors to the debug log only. *(FR-4, FR-5, FR-8)*
4. For the `Agent` tool, extract per-subagent usage from `tool_response`; handle `async_launched` by recording usage as `unavailable`. *(FR-6)*
5. Implement `profile.py` v1: read the event log for the active `session_id`, render the terminal digest (per-agent token counts from hooks, read/write/command counts, session timeline). Label cost as "OTEL not enabled." Friendly empty-state when no events. *(FR-12, FR-14)*

**Validation gate**
- [ ] `claude plugin validate .` reports a valid plugin **and** marketplace manifest. *(FR-1 AC2)*
- [ ] After install, the hook and `/profile` appear in `/hooks` and the command list. *(FR-1 AC1)*
- [ ] Edit a file → a JSONL event with `bucket:"write"` is appended; read a file → `bucket:"read"`. *(FR-4 AC)*
- [ ] Inspect the JSONL: **no** prompt/response/file content present; metadata fields only. *(FR-5 AC)*
- [ ] Run a synchronous subagent → event carries token breakdown + tool-use count keyed by `agentId`. Run a background subagent → launch logged with usage `unavailable`, no error. *(FR-6 AC)*
- [ ] Force an internal error in `log_event.py` → the triggering tool call still succeeds, session continues, error appears only in the debug log. *(FR-8 AC, NFR-3)*
- [ ] Run a session in a different working directory → hook still resolves and logs (proves `${CLAUDE_PLUGIN_ROOT}`). *(FR-2 AC)*
- [ ] `/profile` on a worked session renders per-agent counts + timeline in the terminal; cost shown as "OTEL not enabled." *(FR-12, FR-14 AC)*
- [ ] `/profile` on a fresh session shows the empty-state message, not a crash.

**Exit criteria:** Install → work → `/profile` shows correct per-agent counts and a timeline, with zero session impact and metadata-only logs. **PRD M1 demo passes.**

---

### Phase 2 — Token & cost ledger (OTEL) (M2)

**Goal:** Capture real token + USD-cost data locally and reconcile it with the hook log by `session_id`.

**Satisfies:** FR-9, FR-10, FR-11; NFR-4, NFR-6.

**Pre-task (mandatory):** Re-verify OTEL metric/field names against the live monitoring docs (carry forward `KNOWN-DRIFT.md` from Phase 0). Lock the verified names inside `otel_adapter.py` only.

**Build tasks**
1. Document and script a **one-command** way to enable local OTEL (`CLAUDE_CODE_ENABLE_TELEMETRY=1` + exporter env vars). *(FR-9)*
2. Implement `otel_sink.py`: a minimal local OTLP sink **or** console-exporter capture that writes metrics/events to a local ledger JSONL — **no external collector**. *(FR-9)*
3. Implement `otel_adapter.py`: parse `claude_code.token.usage` (by type input/output/cacheRead/cacheCreation; by `model`) and `claude_code.cost.usage` (USD; by `model`, `agent.name`, `query_source`, `session.id`) into a stable internal shape. All field-name knowledge lives here. *(FR-10, NFR-6)*
4. Extend `profile.py`: correlate ledger records with hook events by `session_id`; render per-agent hook counts and OTEL cost under one session view. Handle the 60s flush window (wait/force a short flush or label figures "partial"). *(FR-11)*

**Validation gate**
- [ ] With OTEL enabled per the documented command, a session writes token/cost records to the local ledger; confirm **no network egress** beyond inference traffic (e.g. monitor with a local network inspector). *(FR-9 AC, NFR-4)*
- [ ] Ledger exposes per-model token totals **and** a per-session USD figure. *(FR-10 AC)*
- [ ] `/profile` shows per-agent hook counts and OTEL cost aligned under one `session_id`. *(FR-11 AC)*
- [ ] Run `/profile` immediately after a session (pre-flush) → figures are either flushed or clearly labeled "partial," never silently wrong.
- [ ] Rename one OTEL field in a captured fixture → only `otel_adapter.py` needs changing; hooks pipeline and `/profile` still run. *(NFR-6)*
- [ ] Reconciliation rate measured: ≥95% of API requests reconciled across hook log + OTEL by `session_id` (success metric).

**Exit criteria:** `/profile` shows real, reconciled per-agent cost. **PRD M2 demo passes.**

---

### Phase 3 — Visualization: self-contained HTML report (M3)

**Goal:** Export the same data as a single offline-openable HTML file with embedded charts.

**Satisfies:** FR-13, FR-15 (descriptive-only constraint); NFR-9.

**Build tasks**
1. Implement `report_html.py`: render all four descriptive breakdowns — per-agent token & cost, read/write/test/command counts, session timeline, top-cost stages — into **one self-contained `.html`** (charts and styles embedded; **no external CDN** required at view time). *(FR-13)*
2. Wire `/profile --html` to write the file under the outputs/data path and print the path. *(FR-13)*
3. Enforce the **descriptive-only** constraint: no element flags a value as good/bad/wasteful or "recommended to change." Numbers and canvas only. *(FR-15)*
4. Add legible contrast and text labels on every chart. *(NFR-9)*

**Validation gate**
- [ ] `/profile --html` writes a single `.html` and prints its path. *(FR-13 AC)*
- [ ] Open the file **with networking disabled** → it renders fully (proves self-contained, no CDN). *(FR-13 AC)*
- [ ] All four breakdowns appear and match the terminal digest's numbers for the same session.
- [ ] Review every element: nothing ranks severity, highlights hotspots, or recommends action. *(FR-15 AC)*
- [ ] Charts have text labels and pass a basic contrast check. *(NFR-9)*

**Exit criteria:** A self-contained report opens offline showing all four descriptive breakdowns, with no opinionated emphasis. **PRD M3 demo passes.**

---

### Phase 4 — Hardening & graceful degradation (M4)

**Goal:** Make the plugin robust, configurable, and bounded for real-world use.

**Satisfies:** FR-3, FR-7, FR-14 (full), FR-13 large-session edge case; NFR-5, NFR-7, NFR-8.

**Build tasks**
1. Implement optional config loading (`efficiency.config.yaml` / `.claude/`-scoped): log path, stage→tag mapping. Apply sensible defaults when absent. *(FR-3)*
2. Implement test classification: `Bash` calls matching configured test patterns → `bucket:"command", subtype:"test"`. Do **not** assume all `Bash` == test. *(FR-7)*
3. Finalize graceful degradation: full hooks-only mode when OTEL is absent, with clear "OTEL not enabled" labeling everywhere cost would appear. *(FR-14)*
4. Implement storage hygiene: size caps / rotation per session for both event log and ledger. *(NFR-7)*
5. Implement HTML size cap / sampling for large sessions; on write failure, show a clear error and still print the terminal digest. *(FR-13 edge case)*
6. Tune `/profile` to render the terminal digest in < 3 s for a typical session. *(NFR-8)*

**Validation gate**
- [ ] With a config stage→tag map, events carry the mapped `stage`; with no config, defaults apply and the profiler still runs. *(FR-3 AC)*
- [ ] A Bash call running the project's test command is tagged `subtype:"test"`; a non-test Bash call is not. *(FR-7 AC)*
- [ ] With OTEL disabled, attribution + per-subagent token counts still render; USD shows "OTEL not enabled." *(FR-14 AC)*
- [ ] Drive a session past the size cap → log/ledger rotate and disk use stays bounded. *(NFR-7)*
- [ ] Simulate an HTML write failure → clear error shown, terminal digest still printed. *(FR-13 edge case)*
- [ ] Install-to-first-`/profile` measured at < 5 min; terminal digest renders in < 3 s on a typical log. *(NFR-8 + time-to-first-value metric)*
- [ ] Verify portability: installs per-project or user-wide with **no changes to project source code**. *(NFR-5)*

**Exit criteria:** Configurable, bounded, fast, and degrades cleanly. **PRD M4 complete → MVP done.**

---

### Phase 5 — (Future) Insights & efficiency annotation — PRD "Phase 2"

**Out of MVP.** Included so the handoff is forward-compatible; do not build until MVP exit criteria pass and the open questions in §8 are resolved.

**Would satisfy:** FR-16, FR-17, FR-18.

**Direction:** add an **annotation layer over the existing report** (do not rebuild the canvas) that highlights cost hotspots and surfaces recommendations on a **quality-vs-cost frontier** (not raw token minimization). Prioritize **lossless** levers (prompt/context caching, per-stage context scoping, JIT retrieval) before **lossy** ones (compression, dropping/summarizing context), treating each lossy change as a hypothesis validated on held-out workloads. Cache recommendations must tie invalidation to definition/policy versions to avoid serving stale context at full speed (security-relevant).

**Validation approach (when built):** each recommendation is testable against a held-out workload; cache levers demonstrate invalidation on a definition/policy version bump before being recommended.

---

## 5. Validation & traceability matrix

Every functional requirement maps to exactly one phase and one validation method. Use this to confirm nothing is dropped.

| Req | Phase | Priority | Validation method |
|---|---|---|---|
| FR-1 Plugin packaging/install | 1 | P0 | `claude plugin validate .`; `/hooks` + command list show registration |
| FR-2 Components at root via `${CLAUDE_PLUGIN_ROOT}` | 1 | P0 | Run from a different cwd; hook still resolves |
| FR-3 Optional config (stage→tag) | 4 | P1 | Events carry mapped `stage`; defaults apply with no config |
| FR-4 PostToolUse bucketing → JSONL | 1 | P0 | Edit→`write`, Read→`read` events appended |
| FR-5 Metadata-only events | 1 | P0 | Inspect JSONL: no content, fields only |
| FR-6 Per-subagent usage from `Agent` | 1 | P0 | Sync subagent → token breakdown; background → `unavailable` |
| FR-7 Test classification of Bash | 4 | P1 | Test command → `subtype:"test"`; non-test not tagged |
| FR-8 Async, exit-0 logging hook | 1 | P0 | Force error → tool call & session unaffected; debug log only |
| FR-9 One-command local OTEL + sink | 2 | P0 | Records written locally; no egress |
| FR-10 Capture token + cost metrics | 2 | P0 | Ledger shows per-model tokens + per-session USD |
| FR-11 Reconcile OTEL ↔ hooks by `session_id` | 2 | P1 | Counts + cost align in one session view |
| FR-12 `/profile` terminal digest (4 breakdowns) | 1→2 | P0 | All four breakdowns render in a few seconds |
| FR-13 `/profile --html` self-contained | 3 | P0 | Single `.html` opens offline; path printed |
| FR-14 Graceful degradation (hooks-only) | 1→4 | P1 | OTEL off → attribution renders; cost "not enabled" |
| FR-15 Descriptive-only (no emphasis) | 3 | P0 | No element flags/ranks/recommends |
| FR-16–18 Insights/efficiency | 5 | P2 | Deferred; held-out-workload validation when built |
| NFR-1 Non-blocking, ~0 token cost | 1 | P0 | Hook is `async`; profiler never prompts model |
| NFR-2 Metadata-only privacy | 1 | P0 | JSONL inspection (shared with FR-5) |
| NFR-3 Failures never block session | 1 | P0 | Error injection (shared with FR-8) |
| NFR-4 Data locality / no egress | 1→2 | P0 | Network inspection during OTEL capture |
| NFR-5 Portability, no source changes | 4 | P1 | Per-project + user-wide install, code untouched |
| NFR-6 OTEL isolated behind adapter | 2 | P1 | Field rename only touches `otel_adapter.py` |
| NFR-7 Storage caps / rotation | 4 | P1 | Drive past cap → rotation, bounded disk |
| NFR-8 `/profile` < 3 s terminal render | 4 | P1 | Timed render on a typical log |
| NFR-9 Accessible charts | 3 | P2 | Labels + contrast check on HTML |

---

## 6. Success metrics & how to measure each

| Metric | Target | Measured in | How |
|---|---|---|---|
| Attribution coverage (sync calls) | 100% logged, correct bucket + `agent_id` | Phase 1 | Compare a scripted session's tool calls to JSONL records |
| Profiler overhead | ~0 ms blocking; no added token cost | Phase 1 | Confirm `async`; confirm no model prompt issued |
| Digest reconciliation | ≥95% of API requests reconciled by `session_id` | Phase 2 | Count reconciled vs total across hook log + OTEL |
| Time-to-first-value | < 5 min install → first `/profile` | Phase 4 | Time a clean install-to-digest run |
| Data locality | 100% local; zero egress | Phase 2 | Network inspection during capture |

---

## 7. Risks & phase-level mitigations

| Risk | Impact | Mitigation | Owned in |
|---|---|---|---|
| OTEL is beta; field names change | Ledger parsing breaks | Isolate behind `otel_adapter.py`; hooks-only mode still works; re-verify at build | Phase 2 |
| Hook latency on every tool call | Sluggish session | Run logging hook `async`; cap work to a single append | Phase 1 |
| Background subagents return no usage | Attribution gap | Record `async_launched` with usage `null`; document the gap | Phase 1 |
| USD cost is estimated, not billed | Misleading absolute figures | Label as estimated; lead with relative breakdowns | Phase 2 |
| Earlier assumptions (`MultiEdit`, OTEL-only agent tagging) | Wrong matchers / missed data | Use `Write|Edit`; take per-agent usage from hooks + OTEL `agent.name` | Phase 1 |
| Content accidentally captured | Privacy/security breach (watchlist origin) | Metadata-only schema; inspection check in the Phase 1 gate | Phase 1 |

---

## 8. Open questions to resolve

These do not block the MVP but should be answered before Phase 5, and one affects an MVP default:

1. **(Affects Phase 2 default)** Local OTLP sink vs `console`-exporter capture — which is the simpler, more reliable default for "no collector"? Pick during the Phase 2 pre-task.
2. How is a "stage" defined and mapped for a personal project (the config schema for stage→tag in FR-3)?
3. Capture the cache-savings metric in MVP, or defer it with the rest of the highlighting layer? (PRD leans defer.)
4. Quality-scoring source for the Phase 5 frontier (Langfuse / Phoenix / Braintrust)?

---

## 9. Definition of done (MVP)

The MVP is complete when **all P0 requirements pass their Phase 1–3 validation gates**, the **P1 hardening gate (Phase 4) passes**, and:

- Install → work → `/profile` shows correct per-agent counts, timeline, and reconciled cost.
- `/profile --html` produces a self-contained, offline-openable, descriptive-only report.
- No prompt/response/file content ever appears in any persisted file.
- No profiler failure can block, deny, or interrupt a tool call or session.
- All five success metrics in §6 meet target.
- No network egress of session data.

Distribution stays a **personal local install** until the above is stable; publishing to a marketplace is a post-MVP step.

---

## Appendix — Schemas & references

**Event log schema (hooks), JSONL under `${CLAUDE_PLUGIN_DATA}`:**
`{ts, session_id, agent_id, agent_type, tool_name, bucket, subtype, duration_ms, tokens{…}|null, stage, schema_version}`

**Ledger schema (OTEL):** per-session token totals by type/model + a USD cost figure, keyed by `session_id`.

**Self-debug log:** hook internal errors only; never written to stdout/context.

**Glossary:** *Hook* = handler at a Claude Code lifecycle point (`PostToolUse` fires after a tool succeeds, observe-only). *Bucket* = read/write/command(test)/agent/other. *Ledger* = local OTEL token/cost store. *Canvas vs annotation* = MVP renders the descriptive canvas; Phase 5 adds opinionated annotation. *Lossless vs lossy* = caching/scoping/JIT-retrieval (~zero generalization risk) vs compression/dropping context (must be validated on held-out workloads).

**References (verify at build time; last verified 2026-05-29):** Claude Code hooks reference, monitoring/OpenTelemetry, and plugins reference at code.claude.com/docs.
