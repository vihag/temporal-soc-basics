# temporal-soc-basics

A security alert becomes a **case**. A Temporal workflow:

1. fetches the alert from Splunk (flaky on purpose, to show retries)
2. triages it with AI (`fp-` false positives close themselves)
3. runs a slow, heartbeating "agentic" investigation
4. has an LLM draft an incident report and a PDF, and saves the case to the app database
5. **waits for the analyst's Signal**: approve, reject, rewrite, widen (24h/72h/7d) or MITRE lens
6. on approve, files **exactly one** SOAR ticket

**Docs site (read this first, it takes 5 minutes): https://vihag.github.io/temporal-soc-basics/**

![Console](docs/img/overview.png)

The workflow core (`models.py`, `workflow.py`, `activities.py`, `worker.py`, `starter.py`) follows
the layout and Signal loop of Temporal's durable-AI tutorial
([human in the loop](https://learn.temporal.io/tutorials/ai/building-durable-ai-applications/human-in-the-loop/),
[code](https://github.com/temporalio/edu-ai-workshop-foundations/tree/main/demos/module_one_03_human_in_the_loop)).
Everything else is a separate container: mock Splunk, LLM and SOAR, the app's Postgres, and the console.

## Quickstart

```bash
docker compose up --build
```

Then open the console at http://localhost:8080 and the Temporal UI at http://localhost:8233.
If a port is busy, remap it: `TEMPORAL_PORT=17233 UI_PORT=18233 CONSOLE_PORT=18080 docker compose up --build`.
Pick a scenario at the bottom left. It opens a step-by-step guide; see [DEMO.md](DEMO.md).

## Architecture

```mermaid
flowchart LR
  console["console :8080"] -- "start · signal · query" --> temporal["Temporal dev server :7233 · UI :8233"]
  console -. "stop / start (docker socket)" .-> mocks
  temporal -- tasks --> worker["worker: CaseWorkflow + activities"]
  subgraph mocks["outside world"]
    splunk["mock-splunk"]
    llm["mock-llm"]
    soar["mock-soar"]
    pg[("postgres: app DB")]
  end
  worker -- HTTP --> splunk & llm & soar
  worker -- upsert --> pg
```

**Why a separate Postgres?** Temporal's own storage (the dev server's built-in store here)
holds *execution state*: histories, timers, task queues. The SOC app keeps its own system of
record (cases and dispositions) in Postgres, written by an idempotent `save_case` activity.
Keeping them apart is the normal pattern: app data can be queried, reported on and migrated
without touching Temporal.

## Where each guarantee lives

| Guarantee | Where | What Temporal does | Show it with |
|---|---|---|---|
| Workflows decide, activities do | `workflow.py` vs `activities.py` | The workflow only orders steps and keeps state; I/O is in activities, so history can be replayed | Benign |
| Durability | `workflow.py` `heartbeat_timeout=5s`; `activities.py` heartbeat checkpoint | Finished steps are never re-run; a dead worker is detected in 5s and the step resumes from its checkpoint | Critical run 1 + Worker STOP |
| Retries | `workflow.py` `RETRY` (1s → 10s backoff, unlimited) | Outages become waits; there are no retry loops in our code | any STOP button |
| Human in the loop | `user_decision_signal`, `get_status`, `wait_condition(timeout)` | Decisions are recorded in history; waiting is free; a server-side timer escalates | Interactive, Escalation test |
| Idempotency | SOAR key `case-…-soar`; Postgres upsert by workflow id | At-least-once activities + stable keys = exactly-once effects | Critical run 2 (lose next reply) |

| Draft history and audit trail | Lost reply in the Event History |
|---|---|
| ![Audit](docs/img/audit-trail.png) | ![History](docs/img/temporal-ui-history.png) |

## What I'd add next

- **Updates instead of Signals** for decisions: they return a result, and a validator can refuse bad input (we use Signals to match the tutorial).
- **Schedules**: a shift report every 8 hours.
- **Versioning**: `workflow.patched()` to change the flow while cases are in flight.
- **Child workflows**: one intake workflow that starts a child per alert.
- **Payload codec**: encrypt alert data before it reaches the Temporal server.
