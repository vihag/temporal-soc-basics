# Architecture

```mermaid
flowchart LR
  subgraph demo["Demo tooling"]
    console["console :8080<br/>page + FastAPI"]
  end
  subgraph core["Workflow core (tutorial-sized)"]
    temporal["Temporal dev server<br/>:7233 · UI :8233<br/>search attributes: CaseStatus, Severity"]
    worker["worker<br/>CaseWorkflow + activities"]
  end
  subgraph ext["Outside world (mocks)"]
    splunk["mock-splunk<br/>alerts, searches, widen, lens"]
    llm["mock-llm<br/>triage, drafts"]
    soar["mock-soar<br/>tickets + containment,<br/>dedupes on key"]
    pg[("postgres<br/>app system of record")]
  end
  console -- "start · Signal · Update · Query" --> temporal
  console -. "stop / start containers" .-> ext
  temporal -- tasks --> worker
  worker -- HTTP --> splunk & llm & soar
  worker -- SQL upsert --> pg
```

| Part | Files | Role |
|---|---|---|
| Workflow core | `models.py`, `workflow.py`, `activities.py`, `worker.py`, `starter.py` | Same layout as Temporal's durable-AI tutorial. Everything Temporal-specific lives here. |
| Mocks | `services/mock_*.py` | Fixed, made-up data; each in its own container so chaos buttons can kill it. |
| Console | `console/app.py`, `console/static/*` | Demo tooling: lists cases (visibility + Query), sends Signals/Updates, stops containers via the Docker socket, resets everything. The core doesn't need it. |
| App DB | `postgres` container | The SOC app's own records, separate from Temporal's storage. |

Everything runs with `docker compose up --build`: one compose file, one Dockerfile for all
Python services, the official `temporalio/temporal` image for the dev server.

## Why the app has its own Postgres

Temporal's storage (here, the dev server's built-in store) holds *execution state*: event
histories, timers and task queues. It is not the application's database, and it isn't meant to be
queried like one. The SOC app keeps its own system of record, the cases and their outcomes, in
Postgres, written by the idempotent `save_case` activity. Keeping the two apart is the normal
pattern: the app's data can be queried, reported on and migrated without touching Temporal's
internals.
