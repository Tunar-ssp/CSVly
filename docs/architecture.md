# Architecture Notes

Deeper rationale for the design decisions; the README covers the overview.

## Why hybrid tools + code-gen (not pure code-gen)

Pure ReAct code-gen cannot give the confirmation UX this product needs: to say
"340 rows will be deleted (7.3%)" **before** anything happens, the operation
must be a deterministic, dry-runnable unit. So:

- **Mutations** are typed tools (`drop_null_rows`, `fill_nulls`, `cast_column`,
  …). Each declares a Gemini function schema, validates args against the live
  frame (errors are fed back to the model for self-repair), computes an exact
  preview by dry run, executes as a pure `df -> df` transform, and emits
  equivalent Polars code for the exported pipeline script. Destructive ones
  pause the agent turn with a `PendingAction` pinned to the current version.
- **Cheap analysis** (`value_counts`, `group_aggregate`, `correlation`,
  `describe_column`, `show_rows`) runs in-process — the common questions answer
  in milliseconds without a sandbox round-trip.
- **Open-ended analysis** goes through `run_analysis_code` in the Docker
  sandbox. Code gets a read-only copy of the current version; mutations from
  code are structurally impossible (RO mount), keeping the event log the single
  source of truth.

## Event sourcing details

- `v0` = uploaded file, immutable (original bytes + normalized parquet).
- Events: `upload | mutation | revert`. `UNIQUE(session_id, version)` and
  `UNIQUE(session_id, seq)` enforced in SQLite.
- **Revert appends** a new event whose parquet equals the target's — history
  never rewrites; undo = revert to `parent_version`; redo = undo the undo.
- `effective_lineage(events, v)` resolves reverts to a pure mutation chain;
  it drives both replay (rebuilding GC'd snapshots) and script export.
- Write order: parquet first, then event append. A crash in between leaves an
  orphan file that snapshot GC removes; the log stays consistent.
- Snapshot GC keeps v0, current, last N, and revert targets; anything else is
  rebuilt on demand by replay.

## Key pool state machine

```
ACTIVE ──429──────────────► COOLING(retry-after or exp backoff 15s→300s)
ACTIVE ──daily quota──────► EXHAUSTED(until reset, fallback 1h)
ACTIVE ──401/403──────────► DEAD (manual)
ACTIVE ──5 consecutive 5xx► COOLING(60s)
COOLING/EXHAUSTED ──timer─► ACTIVE
```

Selection: least-recently-used among ACTIVE keys with sliding-window headroom
(RPM/RPD/TPM per key). `execute()` rotates through up to 5 distinct keys on
429, retries the same key twice with jitter on 5xx, and raises
`AllKeysExhaustedError(earliest_eta)` when nothing is available — surfaced to
the user as a translated "busy, retry in ~Ns" message.

## Sandbox isolation layers

1. Dedicated **internal** bridge network — host can reach the executor's IP,
   the executor has no route out (no NAT on internal networks).
2. Container: read-only rootfs, tmpfs `/work` & `/tmp`, session data mounted
   read-only at `/data`, `mem=1g`, `cpus=1`, `pids=64`, `cap_drop=ALL`,
   `no-new-privileges`, non-root user.
3. Per-execution: fresh subprocess in its own process group, `RLIMIT_CPU=12s`,
   wall-clock kill at 15s (SIGKILL to the whole group), stdout capped at 64KB.
4. Recycling: container replaced after 200 executions, any timeout, or any
   crash; the pool degrades to "analysis-tools-only" if Docker is absent.

Warm-pool trade-off: ~100ms per exec instead of 1.5–3s cold-start per request;
isolation between executions relies on fresh subprocesses + RO data, which is
appropriate for LLM-generated (not adversarial-user) code.

## SSE protocol

`GET /api/sessions/{id}/stream` emits typed events
(`turn_started, token, tool_status, code, chart, confirmation_required,
version_created, message_saved, error, done`) with monotonic ids; a 256-event
replay buffer serves `Last-Event-ID` reconnects; 15s heartbeat comments keep
proxies from idling out the connection.

## i18n contract

The backend never renders prose for UI chrome: warnings, event summaries and
errors travel as `{key, params}` and the frontend translates (AZ/EN). Free-text
LLM answers are generated directly in the session language via a system-prompt
directive.
