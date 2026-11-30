# Demo scripts

Setup for every script: Terminal 1 runs `temporal server start-dev`, Terminal 2 runs
`python worker.py`, Terminal 3 runs `python starter.py`. Run `source env/bin/activate` in every
terminal first. To watch a case, open it at `http://localhost:8233` and read its **Event History**.
That history is what Temporal replays.

## 1. Workflows decide, activities do

In `starter.py`, enter `fp-1`, type `query` (status `CLOSED`), then `approve` to exit (the
case is already finished). Run it again with `a-1`: the same code takes the long path.

Open `workflow.py`. It has no network calls, file writes or clocks: only `execute_activity`,
waits and `if` statements. In the UI, every `ActivityTaskScheduled` event is the workflow asking
a worker to **do** something.

## 2. Durability: kill the worker mid-case

1. Start a case `a-2` in the starter.
2. About 5 seconds later (`query` says `INVESTIGATING`), stop the worker in Terminal 2 with Ctrl+C or `kill -9`.
3. Wait 10 seconds, then start `python worker.py` again.
4. Type `query`. About 10 seconds later it's `PENDING_REVIEW` with draft 1.

In the Event History:

- `fetch_alert` and `ai_triage` completed once. The new worker didn't run them again (its log
  has no "Splunk timeout" lines).
- `ai_investigate`'s `ActivityTaskStarted` shows `attempt: 2`. Its last failure is
  `activity Heartbeat timeout` after `kill -9`, or `Worker is shutting down...` after Ctrl+C.

A `query` has to be answered by a worker, so while the worker is down it waits or fails.
The starter itself can also be closed: run it again with the same alert id and it reconnects.

## 3. Retries: flaky Splunk

`fetch_alert` fails its first 2 attempts on purpose (change this with `FLAKY_FETCH_FAILURES` on the worker).
The worker log shows `Splunk timeout (attempt 1)` and `(attempt 2)`, then success. In the UI,
`fetch_alert`'s `ActivityTaskStarted` shows `attempt: 3`. The `RetryPolicy` in `workflow.py`
is the whole retry logic. With `FLAKY_FETCH_FAILURES=9` it gives up after 5 attempts.

## 4. Human in the loop: the review loop with Signals

Start case `a-4` and wait for `query` to show `PENDING_REVIEW drafts=1`. Then:

```
Your decision: rewrite
Feedback for the report: mention the CFO laptop
Your decision: widen
Hours to search (e.g. 72): 72
Your decision: lens
MITRE technique ids (e.g. T1078,T1110): T1078,T1110
Your decision: query        <- drafts=4, the report now has all three additions
Your decision: approve      <- Result: FILED  ticket=SOAR-0001
```

Open the PDFs: `reports/case-a-4-draft-1.pdf` up to `-draft-4.pdf`. Each draft adds one thing:
the feedback line, the "72h Splunk search" finding, the "MITRE T1078,T1110 hunt" finding.
In the UI, each choice is a `WorkflowExecutionSignaled` event followed by new activities
(`run_tool` for widen/lens, then `llm_call` and `create_pdf`).

A fourth "try again" instead of approve escalates the case (`MAX_DRAFTS = 4`).

To see the timeout, start with `REVIEW_TIMEOUT_SECONDS=15 python starter.py`, then don't decide.
`query` shows `ESCALATED` after the draft has been waiting 15 seconds. The UI shows a `TimerStarted` and
`TimerFired` pair. That timer lives on the server, so it fires even if every worker is down.

## 5. Idempotency: a lost reply doesn't file two tickets

Restart the worker with a switch that files the ticket and then "loses" the reply:

```bash
SOAR_LOSE_REPLY=1 python worker.py
```

Run a case to `approve`, then `cat soar_tickets.json`: one ticket for `case-a-5-soar`, with the
PDF path attached. The worker log shows `Network dropped after the ticket was filed`, then
`Duplicate submit for case-a-5-soar, reusing ticket`. Temporal runs activities **at least
once**; the key built from the workflow id makes the effect **exactly once**.
