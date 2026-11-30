# Demo script

Run `docker compose up --build`, then open http://localhost:8080 (the console) and
http://localhost:8233 (the Temporal UI). Click a case in the list to follow it. The
"Event history" link opens the same case in the Temporal UI.

## 1. Benign: the workflow decides

1. Click **Benign**.
2. The case closes in a few seconds as `CLOSED`, severity low, with no human involved.

In the Event History you'll see `fetch_alert` on attempt 2 (the first Splunk fetch always
fails), `ai_triage`, and the workflow ending. No investigation or draft was run, because the
workflow chose that path.

## 2. Critical: crash-safety and exactly one ticket

1. Click **Critical**. The stage goes `INVESTIGATING`, a 15-second run of Splunk searches.
2. Halfway through, click **kill worker**. The list shows "(no worker to answer query)".
3. Wait about 10 seconds, then click **start worker**. "In flight" shows `ai_investigate attempt 2`
   with last error `activity Heartbeat timeout`. It finishes in fewer seconds than the first try,
   because it resumed from its heartbeat checkpoint. `fetch_alert` and `ai_triage` were not re-run.
4. The case reaches `PENDING_REVIEW` with draft 1. Click **stop SOAR**, then **Approve**.
   `submit_to_soar` now shows a growing attempt count and a server error.
5. Click **start SOAR**. The case is `FILED` with one ticket.
6. Run it again and use **SOAR: lose next reply** instead of stop SOAR. The ticket is filed but
   the reply is lost, so Temporal retries. SOAR sees the same idempotency key and returns the
   same ticket, so there is still exactly one.

## 3. Interactive: human in the loop

1. Click **Interactive** and wait for `PENDING_REVIEW` (draft 1). Click **Open PDF**.
2. Click **Rewrite** with "mention the CFO laptop". Draft 2 has a line saying the feedback was addressed.
3. Click **stop Splunk**, then **Widen** with `72`. `run_tool` retries. Click **start Splunk**.
   Draft 3 adds "72h search ... same C2 IP seen 3 days ago".
4. Click **Lens** with `T1078,T1110`, then **stop LLM** right away. `llm_call` retries while the
   stage stays `DRAFTING`. Click **start LLM**. Draft 4 adds the MITRE finding.
5. Click **Approve**. The case is `FILED`. A fifth "try again" would have escalated instead (`MAX_DRAFTS = 4`).

In the Event History, each click is a `WorkflowExecutionSignaled` event followed by new activities.

To show the timeout, start another **Interactive** case and leave it alone. After 3 minutes in
`PENDING_REVIEW` it becomes `ESCALATED`. The UI shows `TimerStarted` and then `TimerFired`, a
timer held by the server that fires even if the worker is down.

## Reset

**Reset everything** restarts any stopped container, terminates running cases, clears SOAR
tickets and PDFs, and hides older cases from the list.
