# Scenarios

Each scenario button opens a timeline that explains every step, which guarantee it shows,
when to press which chaos button, and what to look for in the console and in the Event History.

![Scenario guide](img/guide-critical.png)

| Scenario | The aha | Chaos to press |
|---|---|---|
| **Benign** | A false positive closes itself in seconds. No human, no LLM. | optional: Postgres STOP before starting |
| **Critical, run 1** | Kill the worker mid-investigation; it resumes from its checkpoint. SOAR outage at approve: the case waits, then files. | Worker STOP/START while INVESTIGATING; SOAR STOP before Approve, then START |
| **Critical, run 2** | Lost reply: the ticket is filed, the reply is lost, Temporal retries, SOAR returns the same ticket. 2 requests, 1 ticket. | SOAR "lose next reply" before Approve |
| **Interactive** | Rewrite, widen and lens rounds, each a recorded Signal with highlighted new lines. LLM outage mid-redraft. | Splunk STOP before Widen; LLM STOP right after Lens |
| **Escalation test** | 45s review timer fires even with the worker down. | optional: Worker STOP during the countdown |

## What it looks like

LLM outage during a redraft: the stage stays DRAFTING, `llm_call` retries, and the next draft's new lines are marked `+`.

![LLM outage](img/chaos-llm-outage.png)

Audit trail and draft history after rewrite → widen 72h → lens T1110:

![Audit trail](img/audit-trail.png)

Lost reply in the Event History: `submit_to_soar` **Attempt 2**, after `WorkflowExecutionSignaled` and `TimerCanceled`:

![Event history](img/temporal-ui-history.png)

SOAR tickets view: one ticket per key, "requests received" shows the retry:

![SOAR tickets](img/soar-tickets.png)
