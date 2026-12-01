# temporal-soc-basics

A SOC's core business process is alert handling: triage, investigation, response. This app models
that process as one Temporal workflow. Each security alert is the input that starts one run of it,
and that run is a **case**. Every case ends in exactly one outcome (closed, escalated, rejected, or
containment plus **one** SOAR ticket), whatever breaks along the way. One run of the workflow:

1. fetches the alert from Splunk (flaky on purpose; a malformed alert fails fast, non-retryable)
2. triages it with AI (false positives close themselves)
3. runs a slow, heartbeating "agentic" investigation
4. has an LLM draft an incident report and a PDF, and saves the case to the app's Postgres
5. **waits for the analyst**: Approve is a validated Update with an immediate answer; reject, rewrite, widen (24h/72h/7d) and MITRE lens are Signals. The case escalates if nobody answers in time
6. on approve: isolates the host, disables the user, files **exactly one** SOAR ticket; if SOAR refuses the ticket, the containment is **rolled back** (saga)

**Docs site (5-minute read before the demo): https://vihag.github.io/temporal-soc-basics/**

![Console](docs/img/overview.png)

## Quickstart — no keys or accounts needed

The Temporal dev server and all services (mock Splunk, LLM, SOAR, plus Postgres) run in docker
compose. You need Docker and nothing else.

```bash
docker compose up --build
```

- Open the console at http://localhost:8080.
- Open the Temporal UI at http://localhost:8233.
- If a port is busy, remap the ports.
    - Run `TEMPORAL_PORT=17233 UI_PORT=18233 CONSOLE_PORT=18080 docker compose up --build`.
- If you have an older checkout, run `docker compose down -v` first.

## Run the demo

- The five scenario cards are at the bottom left of the console.
- Clicking a card starts a case straight away.
- The **Guide ›** link on each card explains every step.
    - It says what to click.
    - It says what you will see in the console.
    - It names the events to look for in the Temporal UI.
- [DEMO.md](DEMO.md) has the same steps for reading offline.

The Benign scenario looks like this:

1. **Click the Benign card.**
    - See: A new case appears with stage NEW.
    - Watch event history: Workflow Execution Started.
    - Feature: Workflow
2. **Watch:** The first Splunk fetch fails and is retried after 2 seconds.
    - See: The stage stays at NEW for about 2 seconds.
    - Watch event history: fetch_alert Activity Task Started shows Attempt 2.
    - Feature: Retry policy
3. **Watch:** Triage says low and the case closes itself.
    - See: The stage changes to TRIAGED and then CLOSED.
    - Watch event history: Workflow Execution Completed.
    - Feature: Workflow (the decision is plain code)

<sub>Optional: a real LLM via `LLM_MODEL` / `LLM_API_KEY` on the worker (plus `litellm` in requirements). Not needed.</sub>

## Layout

The workflow core (`models.py`, `workflow.py`, `activities.py`, `worker.py`, `starter.py`) follows
Temporal's durable-AI tutorial
([module_one_03_human_in_the_loop](https://github.com/temporalio/edu-ai-workshop-foundations/tree/main/demos/module_one_03_human_in_the_loop)).
Everything else is a separate container: mock Splunk, LLM and SOAR, the app's Postgres, and the console.

## Where each guarantee lives

| Guarantee | Temporal construct | Where | Show it with |
|---|---|---|---|
| Durability | heartbeat + event history | `ai_investigate` checkpoint, `heartbeat_timeout=5s` | Critical run 1, Worker STOP |
| Retries | retry policy (2s ×2 → 30s, unlimited) | `RETRY` in `workflow.py` | any STOP button |
| Fast failure | non-retryable `ApplicationError` | `fetch_alert`, `call()` on 4xx | Malformed alert |
| Human in the loop | Update for Approve (validator), Signals for steering, Query | `user_decision_signal`, `decide`, `get_status` | Interactive |
| Deadlines | server-side Timer | `wait_condition(timeout=…)` | Escalation test |
| Exactly-once effects | idempotency keys | `case-…-soar`, Postgres upsert | Critical run 2 (lose next reply) |
| Undo on failure | compensation (saga) | step 5 in `workflow.py` | Critical run 3 (reject next ticket) |
| Find cases | search attributes `CaseStatus`, `Severity` | `_set_status`, compose flags | Temporal UI: `CaseStatus="ROLLED_BACK"` |

| Compensation in the Temporal UI | Update in the event history |
|---|---|
| ![Compensation](docs/img/temporal-ui-compensation.png) | ![Update](docs/img/temporal-ui-update-events.png) |

Roadmap (versioning, child workflows, continue-as-new, schedules): see the [docs](https://vihag.github.io/temporal-soc-basics/roadmap/).
