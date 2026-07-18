# DataSöhbət — Conversational AI Data Analysis

Final-year AI Engineering diploma project. Upload a CSV/Excel file, get an
instant data profile with smart question suggestions, then chat with an AI
analyst that answers questions, draws interactive charts, and cleans your data
— every transformation versioned, revertible, and exportable as a runnable
Python script.

## Architecture

```
React + Vite + TS (ECharts, i18next AZ/EN, Zustand)
   │  REST (upload / actions / exports) + SSE (chat stream)
   ▼
FastAPI + Pydantic v2
   ├─ Ingestion & Profiling ....... Polars: encoding/delimiter detection, semantic
   │                                types, anomaly warnings, compact LLM profile
   ├─ Agent Orchestrator .......... hybrid: deterministic mutation tools with
   │                                preview+confirm, in-process analysis tools,
   │                                sandboxed code-gen for open-ended analysis
   ├─ Gemini Key Pool ............. 30-key rotation, per-key rate windows,
   │                                429 failover, ACTIVE/COOLING/EXHAUSTED/DEAD
   ├─ Event-Sourced Versioning .... SQLite events + Parquet snapshots; v0 is
   │                                immutable; undo/revert are append-only events
   └─ Docker Sandbox .............. warm executor, internal-only network,
                                    read-only data, CPU/mem/pids limits, recycling
```

Key properties:

- **Original data is never modified.** Every mutation is an event producing a
  new version; revert/undo append events too, so history is always truthful.
- **Destructive changes require confirmation** with an exact dry-run impact
  ("340 rows will be deleted, 7.3%") pinned to the version it was previewed
  against — stale confirmations are rejected.
- **The exported `.py` script reproduces the current version bit-for-bit**
  (property-tested: run script output == stored snapshot).
- **Every LLM answer's code is visible** via the "show code" toggle; charts are
  declarative JSON specs rendered client-side with ECharts (interactive, themed).
- **Degrades gracefully**: no Docker → analysis tools still work; no keys →
  upload/profiling still works; all keys exhausted → translated retry-ETA message.

## Running (development)

```bash
# backend
cd backend
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
cp ../.env.example ../.env         # add your Gemini keys
make -C .. backend                 # uvicorn on :8000

# frontend (second terminal)
cd frontend && npm install
make -C .. frontend                # vite on :5173 (proxies /api)
```

The sandbox image is built automatically on first startup (needs Docker), or
manually: `make sandbox-image`.

## Tests

```bash
make test          # unit + integration + e2e (no Docker/keys needed, ~110 tests)
make test-docker   # sandbox isolation suite (timeout kill, OOM, no-network, RO mount)
make lint
```

## Repository layout

```
backend/app/
  ingestion/    loader, encoding, type inference, profiler, anomaly detectors
  llm/          Gemini client, key pool state machine, prompts, robust parsing
  agent/        orchestrator (ReAct loop), tool registry, confirmation store,
                chart-spec validation; tools/ = mutations + analysis
  sandbox/      executor pool, docker control, in-container exec server
  versioning/   event store, version manager, snapshots, replay, script export
  sessions/     SQLite stores, models, file layout
  streaming/    SSE bus with Last-Event-ID replay
  api/          FastAPI routers + schemas
frontend/src/
  api/          typed client, SSE wrapper
  state/        zustand stores (session, chat, ui)
  features/     upload, profile, suggestions, chat, charts, versions
  i18n/         az.json, en.json
  styles/       tokens.css design system
docs/           architecture notes, original UI mockup
```

## Health & demo endpoints

- `GET /api/health` — overall status incl. sandbox executors
- `GET /api/health/keys` — live key-pool state (masked keys, per-key windows) —
  useful for demonstrating failover by revoking a key mid-session
