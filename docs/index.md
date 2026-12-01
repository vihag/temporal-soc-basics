# SOC case desk on Temporal

![Console](img/overview.png)

## What a SOC is

A Security Operations Center, or SOC, is the team that watches over a company's systems around
the clock. Its job is to notice when something suspicious happens, work out whether it is a real
attack, and act on it before it does damage.

Most of what a SOC looks at starts as an **alert**. Detection tools such as a SIEM (security
information and event management system, for example Splunk) collect logs from laptops, servers
and cloud services, and raise an alert when something looks wrong. For example, an alert might say
that on host-129, Microsoft Word started PowerShell with an encoded command, which is a classic
sign of a malicious macro.

An analyst then decides whether the alert is real. If it is, they investigate it, write up what
happened, and hand it to a SOAR platform (security orchestration, automation and response). The
SOAR platform opens an incident ticket and runs containment: it isolates the affected host from
the network and disables the user account that was involved.

## The problem

Handling a single alert well is a long, multi-step process. It touches several systems, it relies
on AI for the first pass, and at the important moments it waits for a person. Each of those
properties is ordinary on its own. Together, they make the process surprisingly fragile.

## Why it's hard

**The process depends on services that fail.** The SIEM times out on a heavy search. The LLM that
triages and drafts the report is rate-limited at the worst moment. The SOAR platform is halfway
through an upgrade when the ticket needs to be filed. None of these failures is unusual, so the
process has to treat each of them as a reason to wait and try again, not as a reason to give up.
If it gives up, the alert is simply dropped, and nobody is told.

**The process runs for minutes and waits for hours.** An AI investigation can take several
minutes, and an analyst may not look at the draft report until much later in their shift. A
program can't sensibly sit in memory for hours waiting for someone to click a button: servers are
restarted, code is deployed, and machines are scaled down overnight. When that happens, everything
the process knew about the case, and how far it had got, disappears with it.

**Some steps must happen exactly once.** Filing a ticket, isolating a host and disabling a user are
real actions with real consequences. If a request to SOAR succeeds but the reply is lost on the
network, a naive retry quietly files a second ticket for the same incident. If containment
succeeds but filing the ticket then fails for good, a host is left cut off from the network with
no ticket explaining why. Both happen without an error anyone sees.

**The process has deadlines.** A critical alert that nobody reviews within a set time must be
escalated. If the timer that enforces that deadline lives inside a process that has crashed, the
deadline simply passes. The cost of a missed escalation is not a late report; it is an attacker who
had an extra day inside the network.

### Why small failure rates matter at SOC volumes

SOCs handle a lot of alerts. In a Ponemon Institute survey of 649 IT and IT security practitioners
in North America, organizations reported receiving
[an average of 4,330 security alerts per day](https://www.crogl.com/resources/press/new-research-report)
(Ponemon Institute for Crogl, *The State of SecOps and the Deployment of AI in the SOC*, 2026).

!!! example "Illustrative arithmetic, not a measured figure"
    Suppose just 0.1% of alerts hit one of the failures above: a crash mid-investigation, a lost
    reply from SOAR, or a timer that never fired.

    4,330 alerts a day × 0.1% ≈ **4 alerts a day** silently dropped, duplicated or left unescalated,
    which is roughly **1,580 a year**. A single one of them can be the breach that went unnoticed.

## The thesis

**A security alert should end in exactly one outcome — closed, escalated, or one ticket with
containment in place — no matter what breaks along the way. This app shows Temporal making that
true with a small amount of plain code.**

The outside world (Splunk, the LLM, SOAR and the app's own Postgres database) runs as mock
services in separate containers. From the console you can stop any of them, kill the worker, lose
a reply or reject a ticket, and watch each case carry on to the right outcome. No keys or accounts
are needed.

## Concepts

**The business process.** A SOC runs a small number of defined business processes, and the most
important one is alert handling: triage, then investigation, then response. This app models that
process as a single Temporal **workflow**, `CaseWorkflow`. The workflow code describes the process
the way you would explain it to a new analyst, step by step, and Temporal makes sure each run of it
survives crashes, outages and long waits.

**The alert.** An alert is not a workflow. It is the input that starts one run of the process. Two
alerts mean two runs; the same alert delivered twice still means one run, because the run's id is
derived from the alert's id.

**The case.** One run of the process, for one alert, is a **case**. The case id is the workflow id,
`case-<alert id>`. A case moves through triage, investigation, an LLM-drafted report and analyst
review, and ends in exactly one outcome: closed, rejected, escalated, filed (with containment), or
rolled back if the ticket could not be filed.

**Activities.** The workflow itself never talks to the outside world. Every step that does,
such as searching Splunk, calling the LLM or filing the ticket, is an **activity**. Temporal retries
activities when a service is down and records each result, so a finished step is never run twice.

**The analyst.** The analyst is the human in the loop. When a draft report is ready, the case waits
for them. From the console they can approve or reject the report, or steer the AI: ask for a
rewrite, widen the search window, or check the evidence against a MITRE ATT&CK technique. Their
decision reaches the waiting workflow as a **Signal** or an **Update**, and a server-side **Timer**
escalates the case if nobody decides in time.

Read next: [the workflow](workflow.md) · [activities and their guarantees](activities.md) ·
[Signals and Updates](messages.md) · [run it](run.md) · [demo script](scenarios.md).
