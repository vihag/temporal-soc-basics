# temporal-soc-basics

A security alert becomes a **case**. A Temporal workflow fetches it, lets an AI triage and
investigate it, has an LLM draft an incident report (and a PDF of it), **waits for an analyst**,
and files **exactly one** SOAR ticket. Splunk, the LLM, SOAR and Postgres are separate containers,
so you can break any of them from the console and watch Temporal carry the case through.

![Console](img/overview.png)

## Architecture

```mermaid
flowchart LR
  subgraph demo["Demo tooling"]
    console["console :8080<br/>page + FastAPI"]
  end
  subgraph core["Workflow core (tutorial-lean)"]
    temporal["Temporal dev server<br/>:7233 · UI :8233"]
    worker["worker<br/>CaseWorkflow + activities"]
  end
  subgraph ext["Outside world (mocks)"]
    splunk["mock-splunk"]
    llm["mock-llm"]
    soar["mock-soar<br/>dedupes on key"]
    pg[("postgres<br/>app system of record")]
  end
  console -- "start · signal · query" --> temporal
  console -. "stop / start containers" .-> ext
  temporal -- tasks --> worker
  worker -- HTTP --> splunk & llm & soar
  worker -- SQL upsert --> pg
```

## The guarantees, and where they live

| Guarantee | Where | What Temporal does | Scenario |
|---|---|---|---|
| Workflows decide, activities do | `workflow.py` vs `activities.py` | The workflow only orders steps and keeps state. I/O lives in activities, so history can be replayed. | Benign |
| Durability | heartbeats in `ai_investigate`, `heartbeat_timeout=5s` | Finished steps are never re-run. A dead worker is detected in 5s, and the step resumes from its checkpoint. | Critical, run 1 |
| Retries | one `RetryPolicy` (1s → 10s backoff, unlimited) | Outages become waits, not failures. There are no retry loops in our code. | Any chaos STOP |
| Human in the loop | `user_decision_signal`, `get_status`, `wait_condition(timeout)` | The decision is recorded in history; waiting costs nothing; a server-side timer escalates. | Interactive, Escalation |
| Idempotency | SOAR key = workflow id; Postgres upsert by workflow id | At-least-once activities + stable keys = exactly-once effects. | Critical, run 2 |

**Why is there a separate Postgres?** Temporal's storage (here the dev server's built-in store)
holds workflow *execution state*: event histories, timers, task queues. It is not your
application's database. The SOC app keeps its own system of record (cases, dispositions)
in Postgres, written by an idempotent activity. Keeping them apart is the normal pattern:
you can query, report on and migrate your app data without touching Temporal internals.

Read next: [the workflow](workflow.md) · [scenarios](scenarios.md) · [run it](run.md).
