# temporal-soc-basics

A security alert becomes a **case**. Temporal runs it step by step:

1. fetch the alert (a flaky fake Splunk, so you can see retries)
2. AI triage (false positives starting with `fp-` close themselves)
3. a slow investigation (kill the worker here to see durability)
4. an LLM drafts an incident report, and a PDF of it is written to `reports/`
5. the workflow **waits for the analyst's Signal**: approve, reject, or one of three "try again" actions
6. on approve, exactly one ticket is filed in a fake SOAR system

The layout, Signal and review loop copy Temporal's durable-AI tutorial
([Part 2: human in the loop](https://learn.temporal.io/tutorials/ai/building-durable-ai-applications/human-in-the-loop/),
code in [temporalio/edu-ai-workshop-foundations](https://github.com/temporalio/edu-ai-workshop-foundations/tree/main/demos/module_one_03_human_in_the_loop)).
That tutorial's research report becomes our incident report.

No paid calls by default: the LLM, Splunk, MITRE hunt and SOAR are small fakes in `activities.py`.

## Quickstart

Three terminals, Python 3.11+ and the [Temporal CLI](https://docs.temporal.io/cli).

```bash
# Terminal 1: local Temporal server, web UI at http://localhost:8233
temporal server start-dev

# Terminal 2: install and run the worker
python3 -m venv env && source env/bin/activate
pip install -r requirements.txt
python worker.py

# Terminal 3: be the analyst (run `source env/bin/activate` first)
python starter.py
```

`starter.py` asks for an alert id (press Enter for `a-101`), then gives you a prompt:

| You type | What happens |
|---|---|
| `query` | Shows the case status, draft number, PDF path and the latest report |
| `approve` | Files the SOAR ticket and finishes |
| `reject` | Asks for a reason, closes the case |
| `rewrite` | Asks for feedback; the LLM redrafts the report with it |
| `widen` | Asks for hours (e.g. `72`); a fake wider Splunk search adds a finding, then a redraft |
| `lens` | Asks for MITRE ids (e.g. `T1078,T1110`); a fake MITRE hunt adds a finding, then a redraft |

After 4 drafts without approval, the case escalates. With no decision for 2 minutes
(`REVIEW_TIMEOUT_SECONDS`), it escalates too.

Real LLM (optional, costs money): `pip install litellm`, then set `LLM_MODEL` (for example
`openai/gpt-4o-mini`) and `LLM_API_KEY` in the worker's terminal. Never commit keys.

## Files (same names as the tutorial)

| File | What it is |
|---|---|
| `models.py` | Data shapes: `UserDecision`, `UserDecisionSignal`, `LLMCallInput`, `PDFGenerationInput`, the case |
| `activities.py` | Steps that **do** things: Splunk, triage, investigate, tools, `llm_call`, `create_pdf`, SOAR |
| `workflow.py` | `CaseWorkflow`: the steps that **decide**, and the review loop |
| `worker.py` | The process that runs the code above |
| `starter.py` | Starts a case and sends the analyst's Signals |
| `tests/` | Tests on Temporal's time-skipping test server |

## What each part shows

| Basic | Where (file:line) | What Temporal guarantees |
|---|---|---|
| 1. Workflows decide, activities do | `workflow.py` vs `activities.py` | The workflow only orders steps and keeps state. All I/O is in activities, so the workflow can be safely replayed from its history. |
| 2. Durability | `workflow.py:76` (`heartbeat_timeout`), `activities.py:49` (`heartbeat`) | Every finished step is saved in the event history. Kill the worker and the restarted one replays history, skips finished activities and only retries the interrupted one. |
| 3. Retries | `workflow.py:36` (`RetryPolicy`), `activities.py:29` (flaky Splunk) | Failed activities are retried with backoff by the server. There are no retry loops in our code. |
| 4. Human in the loop | `workflow.py:48` (Signal), `:53` (Query), `:100-105` (`wait_condition` + timeout) | The analyst's decision is saved in history the moment it arrives. The workflow can wait minutes or months at no cost, and the durable timer escalates if nobody answers. |
| 5. Idempotency | `workflow.py:125` (key from workflow id), `activities.py:111` (SOAR dedupe), `starter.py:36` (`USE_EXISTING`) | Temporal runs activities at least once. A stable key makes the outside effect exactly once. One workflow id per alert means re-running the starter reconnects to the same case. |
| LLM review loop | `workflow.py:84-122`, `activities.py:55` (tools), `:69` (`llm_call`), `:91` (`create_pdf`) | Each LLM draft and PDF is a recorded activity result, so a crash or a long wait never re-pays for finished LLM work. Feedback loops are plain `while` code, capped at `MAX_DRAFTS`. |

## Tests

```bash
pip install -r requirements-dev.txt
pytest -q   # approve (with a retried SOAR call), rewrite+widen+lens, round cap, timeout, false positive
ruff check .
```

## What I'd add next

- **Signals vs Updates**: we use a Signal to match the tutorial. It is fire-and-forget: the
  starter can't tell if an approve came too early or had a typo. An **Update** returns an answer
  and has a validator that can refuse bad input before it reaches history.
- **Schedules**: a shift report every 8 hours, run by Temporal instead of cron.
- **Versioning**: `workflow.patched()` to change the case flow while old cases are still running.
- **Child workflows**: one intake workflow that starts a child per alert.
- **Payload codec**: encrypt alert data before it reaches the Temporal server.
- **Real tools**: swap the fake Splunk/MITRE/LLM activities for real ones, with an LLM rate limit.
