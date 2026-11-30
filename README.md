# temporal-soc-basics

A security alert becomes a **case**, and Temporal runs it step by step:

1. Fetch the alert from Splunk, which is flaky on purpose so you can watch retries.
2. Triage it with the AI. Alerts whose id starts with `fp-` are false positives and close themselves.
3. Run a slow "agentic" investigation made of many small Splunk searches.
4. The LLM drafts an incident report and a PDF of it is written.
5. The workflow **waits for the analyst's Signal**: approve, reject, rewrite, widen or lens.
6. On approve, exactly one ticket is filed in SOAR.

The workflow core (`models.py`, `workflow.py`, `activities.py`, `worker.py`, `starter.py`) copies
the layout and the Signal review loop of Temporal's durable-AI tutorial
([Part 2: human in the loop](https://learn.temporal.io/tutorials/ai/building-durable-ai-applications/human-in-the-loop/),
code in [temporalio/edu-ai-workshop-foundations](https://github.com/temporalio/edu-ai-workshop-foundations/tree/main/demos/module_one_03_human_in_the_loop)).
Everything else is a separate service: fake Splunk, LLM and SOAR containers, and a console to drive the demo.
Activities reach them over HTTP, so an outage is a real network failure.

## Architecture

```mermaid
flowchart LR
  console["console :8080<br/>HTML page + FastAPI"] -- start / signal / query --> temporal["Temporal dev server<br/>:7233, UI :8233"]
  console -- stop / start containers --> docker[(docker socket)]
  temporal -- tasks --> worker["worker<br/>CaseWorkflow + activities"]
  worker -- HTTP --> splunk["mock-splunk"]
  worker -- HTTP --> llm["mock-llm"]
  worker -- HTTP --> soar["mock-soar<br/>dedupes on key"]
  worker -- PDFs --> reports[(reports volume)]
  console -- serves PDFs --> reports
```

## Quickstart

```bash
docker compose up --build
```

Then open the console at http://localhost:8080 and the Temporal UI at http://localhost:8233.

If a port is busy (for example a leftover `temporal server start-dev` on 7233), pick other
host ports: `TEMPORAL_PORT=17233 UI_PORT=18233 CONSOLE_PORT=18080 docker compose up --build`.
The console's "Event history" link assumes the UI is on 8233.

To use a real LLM instead of mock-llm (this costs money), add `litellm` to `requirements.txt`
and set `LLM_MODEL` and `LLM_API_KEY` on the worker. Never commit keys.

The plain CLI from the tutorial still works: `TEMPORAL_ADDRESS=localhost:7233 python starter.py`.

## The console

The top 75% is the case list. Pick a case to see its stage, the activity in flight with its
attempt number and last error, the current draft, a PDF link, and the buttons Approve, Reject,
Rewrite, Widen and Lens. Each button sends the same `UserDecisionSignal`.

The bottom 25% has two halves:

- **Scenarios** (left): Benign, Critical and Interactive, each with a hint of which chaos button to press.
- **Chaos** (right): stop or start the LLM, Splunk and SOAR, make SOAR lose its next reply, kill or start
  the worker, and "Reset everything".

## Services

| Service | Port (host) | What it is |
|---|---|---|
| temporal | 7233, UI 8233 | `temporal server start-dev` (in-memory, wiped on restart) |
| worker | none | runs `worker.py` |
| console | 8080 | `console/app.py` + `console/index.html` |
| mock-splunk | internal 8000 | alerts (first fetch of each alert fails), searches, widen/lens tools |
| mock-llm | internal 8000 | deterministic triage and drafts that include the analyst's feedback |
| mock-soar | internal 8000 | ticket store keyed by idempotency key, on a volume |

## Where each guarantee lives

| Guarantee | Where (file:line) | What Temporal does | Show it with |
|---|---|---|---|
| Workflows decide, activities do | `workflow.py` vs `activities.py` | The workflow only orders steps and keeps state; all I/O is in activities, so history can be replayed | Benign closes itself |
| Durability | `workflow.py:76` heartbeat timeout, `activities.py:49-51` heartbeat checkpoint | Finished steps are in history and never re-run; a dead worker is noticed within 5s, and the investigation resumes from its last checkpoint | Critical + kill worker |
| Retries | `workflow.py:36` `RetryPolicy` (backoff up to every 10s, no attempt limit) | The server retries failed activities until the service is back; there are no retry loops in our code | Stop LLM or Splunk, then start it |
| Human in the loop | `workflow.py:48` Signal, `:53` Query, `:84-114` loop + `wait_condition` timeout + `MAX_DRAFTS` | The decision is saved in history; waiting is free; a durable server-side timer escalates | Interactive (3-minute review timeout) |
| Idempotency | `workflow.py:125` key from workflow id, `services/mock_soar.py:22` dedupe | Activities run at least once; the stable key makes the ticket exactly once | Critical + "lose next reply" or stop SOAR |

## What I'd add next

- **Signals vs Updates**: we use a Signal to match the tutorial. It is fire-and-forget, so a
  typo or an early click gets no answer. An **Update** returns a result and has a validator
  that can refuse bad input before it reaches history.
- **Schedules**: a shift report every 8 hours, run by Temporal instead of cron.
- **Versioning**: `workflow.patched()` to change the case flow while old cases are still running.
- **Child workflows**: one intake workflow that starts a child per alert.
- **Payload codec**: encrypt alert data before it reaches the Temporal server.
