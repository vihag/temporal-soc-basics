# Demo script

`docker compose up --build`, then open http://localhost:8080 (console) and http://localhost:8233 (Temporal UI).
Scenario buttons start a case at once; the **Guide** link under each shows every step, the
Temporal construct in play, and where it appears in the event history. Full version:
https://vihag.github.io/temporal-soc-basics/scenarios/

![Guide](docs/img/guide-critical.png)

1. **Benign** — closes itself in seconds. `fetch_alert` Attempt 2 (retry policy). Optional: **Postgres STOP** first; `save_case` waits.
2. **Critical, run 1** — ~5s into INVESTIGATING press **Worker STOP**, then START: `ai_investigate` attempt 2, resumed from its heartbeat checkpoint. At PENDING_REVIEW: **SOAR STOP**, **Approve**, **SOAR START**: `contain` retries, then FILED.
3. **Critical, run 2** — **lose next reply**, **Approve**: one ticket, requests received = 2 (idempotency key).
4. **Critical, run 3** — **reject next ticket**, **Approve**: non-retryable 422, containment undone in reverse, ROLLED_BACK (compensation).

   ![Compensation](docs/img/compensation-console.png)
5. **Interactive** — press **Approve (Update)** while INVESTIGATING: refused by the validator. Then Rewrite, Widen 7d (with **Splunk STOP/START**), Lens T1110 (with **LLM STOP/START**), and finish with **Approve (Update)**: the console gets the workflow's answer.

   ![Update](docs/img/update-rejected.png)
6. **Escalation test** — do nothing (optionally **Worker STOP** during the 45s countdown): Timer Fired on time, ESCALATED.
7. **Malformed alert** — INVALID in ~2s: `fetch_alert` fails once with a non-retryable error, no endless retries.
8. **Temporal UI** — filter with `CaseStatus IN ("ROLLED_BACK","INVALID","ESCALATED")` or `Severity="high"`.

   ![Search](docs/img/temporal-ui-search.png)

**Reset everything** restarts stopped containers, ends all cases, clears tickets, containment, Postgres, PDFs and the case panel.
