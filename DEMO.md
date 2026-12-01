# Demo script

## Before you start

- Run `docker compose up --build`.
- Open the console at http://localhost:8080.
- Open the Temporal UI at http://localhost:8233.
- Clicking a scenario card starts a case straight away.
- Each card also has a **Guide ›** link. It shows these same steps inside the console.
- **Watch event history** means the Temporal UI at http://localhost:8233.
    - Open the case and click **Event history ↗** to open its workflow.
    - Then open the **Event History** tab.
- The same script is on the docs site: https://vihag.github.io/temporal-soc-basics/scenarios/

![Guide for the Critical scenario](docs/img/guide-critical.png)

## Benign: a false positive closes itself

The workflow decides on its own. No analyst and no LLM draft are needed.

Without Temporal you would build:

- A jobs table with a status column.
- A retry loop around every call to another service.
- Code that resumes half-done jobs after a crash.

Steps:

1. **Click the Benign card.**
    - See: A new case appears with stage NEW.
    - Watch event history: Workflow Execution Started.
    - Feature: Workflow
2. **Watch:** The first Splunk fetch fails and is retried after 2 seconds.
    - See: The stage stays at NEW for about 2 seconds.
    - Watch event history: fetch_alert Activity Task Started shows Attempt 2.
    - Watch event history: Its Last Failure shows a 503 from Splunk.
    - Feature: Retry policy
3. **Watch:** Triage says low and the case closes itself.
    - See: The stage changes to TRIAGED and then CLOSED.
    - Watch event history: ai_triage Activity Task Completed with severity low.
    - Watch event history: No ai_investigate or llm_call events.
    - Watch event history: Workflow Execution Completed.
    - Feature: Workflow (the decision is plain code)

### Optional: Postgres outage

1. **Click Postgres STOP and then the Benign card.**
    - See: The stage shows CLOSING while save_case retries.
    - See: In flight shows save_case with a rising attempt.
    - Watch event history: Upsert Workflow Search Attributes with CaseStatus CLOSING.
    - Watch event history: No Workflow Execution Completed yet.
    - Feature: Retry policy
2. **Click Postgres START.**
    - See: The stage changes to CLOSED after Postgres START.
    - See: SOAR tickets & DB shows one row with stage CLOSED.
    - Watch event history: save_case Activity Task Started shows an Attempt above 1.
    - Watch event history: Workflow Execution Completed.
    - Feature: Idempotent upsert

## Critical: crash, outage, lost reply and rollback

Three runs of the same case type. Each run breaks something different.

Without Temporal you would build:

- Lease columns and a reaper to find jobs whose worker died.
- Storage for checkpoints.
- A table to stop duplicate tickets.
- Bookkeeping to undo containment by hand.

### Run 1: the worker crashes, then SOAR goes down

1. **Click the Critical card.**
    - See: The stage reaches INVESTIGATING with severity high.
    - Watch event history: Upsert Workflow Search Attributes with Severity high.
    - Feature: Search attribute
2. **Click Worker STOP about 5 seconds into INVESTIGATING.**
    - See: The list shows "no worker" next to the stage.
    - See: The stage still shows. It comes from the CaseStatus search attribute.
    - Watch event history: Nothing new yet.
    - Feature: Heartbeat
3. **Wait 10 seconds and click Worker START.**
    - See: In flight shows ai_investigate at attempt 2.
    - See: The last error is "activity Heartbeat timeout".
    - See: The investigation resumes from its checkpoint.
    - Watch event history: ai_investigate Activity Task Started shows Attempt 2.
    - Watch event history: fetch_alert and ai_triage completed only once.
    - Feature: Heartbeat checkpoint
4. **Watch:** The LLM writes draft 1.
    - See: The stage reaches PENDING_REVIEW.
    - See: A 30-minute countdown starts.
    - Watch event history: llm_call Activity Task Completed holds the draft.
    - Watch event history: Timer Started for 30 minutes.
    - Feature: Timer
5. **Click SOAR STOP and then Approve.**
    - See: A green line says "APPROVE accepted on draft 1".
    - See: The stage shows CONTAINING.
    - See: In flight shows contain with a rising attempt.
    - Watch event history: Workflow Execution Update Accepted.
    - Watch event history: Timer Canceled.
    - Watch event history: Workflow Execution Update Completed.
    - Feature: Update and retry policy
6. **Click SOAR START.**
    - See: The stage changes to FILED.
    - See: SOAR tickets & DB shows one ticket with 1 request.
    - Watch event history: contain Activity Task Started shows an Attempt above 1.
    - Watch event history: submit_to_soar Activity Task Completed.
    - Feature: Retry policy

![SOAR outage in the console](docs/img/chaos-soar-outage.png)

### Run 2: SOAR loses its reply

1. **Click the Critical card and wait for PENDING_REVIEW.**
    - See: Draft 1 and the countdown appear.
    - Watch event history: Timer Started.
    - Feature: Timer
2. **Click "lose next reply" and then Approve.**
    - See: The stage changes to FILED.
    - See: SOAR tickets & DB shows one ticket with 2 requests.
    - Watch event history: submit_to_soar Activity Task Started shows Attempt 2.
    - Watch event history: Its Last Failure is a 502.
    - Watch event history: The same ticket id comes back.
    - Feature: Idempotency key

![Retry in the event history](docs/img/temporal-ui-history.png)

### Run 3: SOAR rejects the ticket

1. **Click the Critical card and wait for PENDING_REVIEW.**
    - See: Draft 1 and the countdown appear.
    - Watch event history: Timer Started.
    - Feature: Timer
2. **Click "reject next ticket" and then Approve.**
    - See: The stage shows ROLLING_BACK and then ROLLED_BACK.
    - See: The audit trail shows two Containment lines.
    - See: Then it shows two Compensation lines in reverse order.
    - See: SOAR tickets & DB shows both actions "rolled back" and no ticket.
    - Watch event history: submit_to_soar Activity Task Failed after one attempt.
    - Watch event history: The failure is non-retryable.
    - Watch event history: Two undo_containment activities follow.
    - Feature: Non-retryable error and compensation

![Compensation in the console](docs/img/compensation-console.png)

![Compensation in the Temporal UI](docs/img/temporal-ui-compensation.png)

## Interactive: the analyst steers the AI

You review each draft and ask for changes. Two services fail along the way.

Without Temporal you would build:

- A table of pending decisions.
- A poller or webhook to resume the job after a click.
- Request checks in the API layer.
- A retry loop around the LLM call.

Steps:

1. **Click the Interactive card.**
    - See: The stage reaches INVESTIGATING.
    - Watch event history: Workflow Execution Started.
    - Feature: Workflow
2. **Click Approve while the stage is INVESTIGATING.**
    - See: A red line says "Rejected by validator".
    - Watch event history: Nothing. Rejected Updates are not recorded.
    - Feature: Update validator
3. **Watch:** Draft 1 arrives.
    - See: PENDING_REVIEW with a 30-minute countdown.
    - Watch event history: Timer Started.
    - Feature: Timer
4. **Click the chip "Add containment steps" and then Rewrite.**
    - See: Draft 2 appears.
    - See: New lines are marked with a plus sign.
    - Watch event history: Workflow Execution Signaled.
    - Watch event history: Timer Canceled and a new Timer Started.
    - Feature: Signal
5. **Click Splunk STOP and then Widen search with 7d.**
    - See: In flight shows run_tool retrying.
    - Watch event history: run_tool Activity Task Started shows a rising Attempt.
    - Feature: Retry policy
6. **Click Splunk START.**
    - See: An events table appears under Tool results.
    - See: Draft 3 adds a timeline.
    - Watch event history: run_tool Activity Task Completed.
    - Feature: Activity
7. **Apply the T1110 lens and then click LLM STOP right away.**
    - See: The stage stays at DRAFTING.
    - See: In flight shows llm_call retrying.
    - Watch event history: llm_call Activity Task Started shows a rising Attempt.
    - Feature: Retry policy
8. **Click LLM START.**
    - See: Draft 4 adds a MITRE mapping section.
    - Watch event history: llm_call Activity Task Completed.
    - Feature: Activity
9. **Click Approve.**
    - See: A green line shows the answer from the workflow.
    - See: The stage changes to FILED.
    - Watch event history: Workflow Execution Update Accepted.
    - Watch event history: Workflow Execution Update Completed.
    - Feature: Update

![Update rejected](docs/img/update-rejected.png)

![LLM outage](docs/img/chaos-llm-outage.png)

![Update accepted](docs/img/update-accepted.png)

## Escalation test: nobody answers

The review timeout is 45 seconds. Nobody decides, so the case escalates.

Without Temporal you would build:

- A cron job that scans for overdue cases.
- A sleep() in your own process would die with it.

Steps:

1. **Click the Escalation test card.**
    - See: PENDING_REVIEW after about 20 seconds.
    - See: A 45-second countdown starts.
    - Watch event history: Timer Started for 45 seconds.
    - Feature: Timer
2. **Click Worker STOP during the countdown.**
    - See: The list shows "no worker".
    - See: The countdown keeps running.
    - Watch event history: Nothing new yet.
    - Feature: Timer on the server
3. **Click Worker START after the countdown ends.**
    - See: The stage changes to ESCALATED.
    - Watch event history: Timer Fired at the deadline while the worker was down.
    - Watch event history: Upsert Workflow Search Attributes with CaseStatus ESCALATED.
    - Feature: Timer
    - Why it matters: The deadline is a business SLA. The timer lives on the server, so it fires even if every worker has crashed.

![Countdown](docs/img/escalation-countdown.png)

## Malformed alert: bad input fails fast

The alert has no host. Retrying cannot fix that, so the case stops at once.

Without Temporal you would build:

- A list of errors not to retry in every retry loop.
- Without it, a broken alert is retried forever.

Steps:

1. **Click the Malformed alert card.**
    - See: The stage changes to INVALID in about 2 seconds.
    - See: The note says the alert has no host.
    - Watch event history: fetch_alert Activity Task Failed on attempt 2.
    - Watch event history: The failure type is MalformedAlert and it is non-retryable.
    - Watch event history: Workflow Execution Completed. The workflow did not fail.
    - Feature: Non-retryable error
2. **Watch:** Compare its history with an outage run above.
    - Watch event history: An outage shows a growing Attempt.
    - Watch event history: An outage has no Activity Task Failed event.
    - Feature: Retry policy

![Non-retryable failure](docs/img/temporal-ui-nonretryable.png)

## Find cases in the Temporal UI

Paste one of these filters into the search box on the Workflows page:

- `CaseStatus IN ("ROLLED_BACK","INVALID","ESCALATED")`
- `Severity="high"`

![Search attribute filter](docs/img/temporal-ui-search.png)

## Reset

**Reset everything** puts the demo back to a clean start.

- It restarts any stopped containers.
- It ends all running cases.
- It clears SOAR tickets and containment actions.
- It clears the Postgres table and the PDFs.
- It clears the case panel.
