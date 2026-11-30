# Demo script

`docker compose up --build`, then open http://localhost:8080 (console) and http://localhost:8233 (Temporal UI).
Each scenario button opens a **timeline guide** with every step, the guarantee it shows, when
to press which chaos button and what to look for. This page is the short version.

![Scenario guide](docs/img/guide-critical.png)

In the console: the case list (top left), the selected case (top right: stage, what's in flight with
attempt and last error, actions, draft history, tool results, audit trail), scenarios (bottom left),
chaos and reset (bottom right). **SOAR tickets & DB** (top bar) shows what the outside systems hold.

## 1. Benign: the workflow decides

Click **Benign** → **Start scenario**. The case is `CLOSED` in about 3 seconds. History: `fetch_alert`
on Attempt 2 (the first Splunk fetch always fails), `ai_triage`, `save_case`. No investigation or LLM.
Optional: press **Postgres STOP** first. The case waits at `save_case` until **START**.

## 2. Critical: crash-safety and exactly one ticket

**Run 1: worker crash and SOAR outage**

1. Start **Critical**. About 5s into `INVESTIGATING`, press **Worker STOP**. Wait about 10s, then press **Worker START**.
   In flight: `ai_investigate attempt 2`, "activity Heartbeat timeout". It finishes faster, from its checkpoint.
2. At `PENDING_REVIEW` (30-minute countdown), press **SOAR STOP**, then **Approve**. The stage is `FILING`, and `submit_to_soar` keeps retrying.

   ![SOAR outage](docs/img/chaos-soar-outage.png)
3. Press **SOAR START**. The case is `FILED`. SOAR tickets: requests = 1.

**Run 2: lost reply (exactly-once)**

1. Start **Critical** again and leave the worker alone. At `PENDING_REVIEW`, press **SOAR: lose next reply**, then **Approve**.
2. The case is `FILED`. SOAR tickets: **one ticket, requests = 2**. History: `submit_to_soar` Attempt 2, Last Failure 502.

   ![SOAR tickets](docs/img/soar-tickets.png)

Why it differs from SOAR STOP: there, the request never arrived. Here the ticket really was filed
and the request came again. Only the idempotency key prevents a second ticket.

## 3. Interactive: a human steers the AI

1. Start **Interactive**. At draft 1, click the **Make it executive-friendly** chip, then **Rewrite**.
2. Press **Splunk STOP**, choose **72h**, click **Widen search** (`run_tool` retries), then press **Splunk START**.
3. Choose **T1110 Brute Force**, click **Apply MITRE lens**, and press **LLM STOP** right away: the stage stays `DRAFTING` while `llm_call` retries. Press **LLM START**.

   ![LLM outage](docs/img/chaos-llm-outage.png)
4. Browse **Draft 1…4**: new lines are marked `+`. Open **Tool results** and the **Audit trail**. Then **Approve**.

## 4. Escalation test: nobody answers

Start **Escalation test** (45-second review timer) and do nothing. Optionally press **Worker STOP** during
the countdown. History: `TimerFired`, and the case is `ESCALATED` (once a worker is back).

![Countdown](docs/img/escalation-countdown.png)

## Reset

**Reset everything** restarts stopped containers, terminates running cases, clears SOAR tickets,
Postgres and PDFs, and clears the case panel.
