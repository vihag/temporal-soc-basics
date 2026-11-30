# Demo scripts

Before each one: Terminal 1 runs `temporal server start-dev`, and every other terminal has run
`source env/bin/activate`. Watch any case in the UI at `http://localhost:8233`, open the
workflow, and read its **Event History**. That history is what Temporal replays.

## 1. Workflows decide, activities do

```bash
python run_worker.py                     # terminal 2
python run_workflow.py start fp-1                 # terminal 3
python run_workflow.py result fp-1                # CLOSED, no human needed
python run_workflow.py start a-1                  # same code, a different decision
```

Open `workflows.py`. There are no network calls, file reads or clocks in it: only
`execute_activity`, waits and `if` statements. The `if triage.severity == "low"` branch is the
workflow **deciding**. In the UI, every `ActivityTaskScheduled` event is the workflow asking a
worker to **do** something.

## 2. Durability: kill the worker mid-case

```bash
python run_worker.py                     # terminal 2
python run_workflow.py start a-2                  # terminal 3
# wait ~5s until `python run_workflow.py status a-2` says INVESTIGATING, then in terminal 2:
#   Ctrl+C (or kill -9 the process)
# wait 10 seconds. The case is still there in the UI, paused on ai_investigate.
python run_worker.py                     # terminal 2 again
python run_workflow.py status a-2                 # PENDING_APPROVAL about 10s later
```

What to look for in the Event History:

- `fetch_alert` and `ai_triage` show `ActivityTaskCompleted` once. The new worker does **not**
  run them again (its log has no "Splunk timeout" lines).
- `ai_investigate`'s `ActivityTaskStarted` shows `attempt: 2`. Its last failure says why:
  - after Ctrl+C: `Worker is shutting down and this activity did not complete in time`
  - after `kill -9`: `activity Heartbeat timeout`. The worker died without a word, so the server
    noticed the missing heartbeats (none for 3s) and handed the step to the next worker.

Note: `status` is a Query, which needs a running worker to answer. While the worker is down use
the UI or `temporal workflow describe -w case-a-2` instead.

## 3. Retries: flaky Splunk

`fetch_alert` fails its first 2 attempts on purpose (change with `FLAKY_FETCH_FAILURES=4`).

```bash
python run_workflow.py start a-3
```

The worker log shows `Splunk timeout (attempt 1)`, `(attempt 2)`, then success. In the UI the
`fetch_alert` `ActivityTaskStarted` event shows `attempt: 3`. Our code has no retry loop: the
`RetryPolicy` in `workflows.py` is the whole retry logic. Set `FLAKY_FETCH_FAILURES=9` on the
worker to see it give up after 5 attempts and fail the case.

## 4. Human in the loop: Update, validator, Query, timeout

```bash
python run_workflow.py start a-4
python run_workflow.py approve a-4                # too early -> "Refused: Case is INVESTIGATING ..."
python run_workflow.py status a-4                 # wait for PENDING_APPROVAL
python run_workflow.py reject a-4                 # no reason -> "Refused: A rejection needs a reason"
python run_workflow.py approve a-4 vihag          # "approved"
python run_workflow.py result a-4                 # FILED
```

Refused updates never appear in the Event History: the validator stops them first.

Now let it time out (15 seconds instead of 2 minutes):

```bash
APPROVAL_TIMEOUT_SECONDS=15 python run_workflow.py start a-5
python run_workflow.py result a-5                 # ESCALATED after ~25s
```

The UI shows a `TimerStarted` and `TimerFired` pair. That timer lives on the server, so it
fires even if every worker is down at that moment.

## 5. Idempotency: a lost reply doesn't file two tickets

Restart the worker with a switch that files the ticket and then "loses" the reply:

```bash
SOAR_LOSE_REPLY=1 python run_worker.py   # terminal 2
python run_workflow.py start a-6
python run_workflow.py approve a-6 vihag          # once PENDING_APPROVAL
python run_workflow.py result a-6
cat soar_tickets.json                    # still ONE ticket for case-a-6-soar
```

The worker log shows `Network dropped after the ticket was filed`, then Temporal retries and the
log shows `Duplicate submit for case-a-6-soar, reusing ticket`. Temporal runs activities **at
least once**; the key `case-a-6-soar` (built from the workflow id) makes the effect **exactly
once**.

One case per alert works the same way: `python run_workflow.py start a-6` again is refused with
"Workflow execution already started", because the workflow id `case-a-6` is reused.
