# temporal-soc-basics

A security alert becomes a **case**: fetch the alert, let an "AI" triage and investigate it,
wait for a human analyst to approve, then file exactly one ticket in a SOAR system.

The whole thing is about 300 lines of Python. It exists to show five Temporal basics clearly.
Nothing calls a real LLM, Splunk or SOAR: those are small fake functions in `activities.py`.

## Quickstart

Three terminals, Python 3.11+ and the [Temporal CLI](https://docs.temporal.io/cli).

```bash
# Terminal 1: a local Temporal server with a web UI at http://localhost:8233
temporal server start-dev

# Terminal 2: install and run the worker
python3 -m venv env && source env/bin/activate
pip install -r requirements.txt
python run_worker.py

# Terminal 3: be the analyst (run `source env/bin/activate` first)
python run_workflow.py start a-101         # starts workflow "case-a-101"
python run_workflow.py status a-101        # PENDING_APPROVAL after ~15s
python run_workflow.py approve a-101 vihag # files the SOAR ticket
python run_workflow.py result a-101        # FILED, ticket SOAR-0001
```

Use an alert id starting with `fp-` (for example `fp-7`) to see a false positive close itself.

## The files

| File | What it is |
|---|---|
| `shared.py` | Data shapes and the task queue name, shared by everyone |
| `activities.py` | The steps that **do** things (fake Splunk, fake AI, fake SOAR) |
| `workflows.py` | `CaseWorkflow`: the steps that **decide** what happens, in order |
| `run_worker.py` | The process that runs the code above |
| `run_workflow.py` | The analyst's commands: start, status, approve, reject, result |
| `tests/` | Tests on Temporal's time-skipping test server |

## The five basics, and where each one lives

| Basic | Where (file:line) | What Temporal guarantees |
|---|---|---|
| 1. Workflows decide, activities do | `workflows.py` (whole file) vs `activities.py` | The workflow only orders steps and keeps state. All I/O is in activities, so the workflow can be safely replayed from its history. |
| 2. Durability | `workflows.py:45-50` (`heartbeat_timeout`), `activities.py:43` (`heartbeat`) | Every finished step is saved in the event history. Kill the worker and the restarted one replays history, skips completed activities and only retries the interrupted one. |
| 3. Retries | `workflows.py:18` (`RetryPolicy`), `activities.py:23` (flaky Splunk) | Failed activities are retried with backoff by the server. There are no retry loops in our code. |
| 4. Human in the loop | `workflows.py:56-62` (`wait_condition` + timeout), `:80` (`decide` Update), `:86` (validator), `:96` (`get_status` Query) | The workflow can wait minutes or months for a person at no cost. The Update returns an answer to the caller, the validator refuses bad input before it touches history, and the durable timer escalates if nobody answers. |
| 5. Idempotency | `workflows.py:71` (key from workflow id), `activities.py:60` (SOAR dedupe), `run_workflow.py:36` (`REJECT_DUPLICATE`) | Temporal gives at-least-once activity execution. A stable key makes the outside effect exactly-once. One workflow id per alert means one case per alert. |

## Case states

`NEW → TRIAGED → INVESTIGATING → PENDING_APPROVAL → FILED | REJECTED | ESCALATED`,
or `TRIAGED → CLOSED` for false positives.

## Try each basic

See [DEMO.md](DEMO.md): five short scripts, one per basic, including killing the worker mid-case.

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q        # approve path (with a retried SOAR call), timeout escalation, false positive
ruff check .
```

## What I'd add next

- **Schedules**: a shift report every 8 hours, run by Temporal instead of cron.
- **Versioning**: `workflow.patched()` to change the case flow safely while old cases are still running.
- **Child workflows**: one parent intake workflow that starts a child per alert, or an "ask the AI" side conversation.
- **Signals vs Updates**: a Signal is fire-and-forget; an Update (used here) returns a result and can be validated. A Signal would fit "new evidence arrived".
- **Payload codec**: encrypt alert data before it reaches the Temporal server.
- **Search attributes**: find "all ESCALATED cases" in the UI.
- **Real LLM calls**: replace the fakes with an LLM on its own rate-limited task queue.
