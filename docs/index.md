# SOC case desk on Temporal

**A security alert should end in exactly one outcome — closed, escalated, or one ticket with
containment in place — no matter what breaks along the way. This app shows Temporal making
that true with a small amount of plain code.**

![Console](img/overview.png)

## What a SOC is

A Security Operations Center is the team that watches a company's systems around the clock.
Detection tools (a SIEM such as Splunk) raise **alerts**: "PowerShell launched by a Word macro on
host-129". Analysts decide which alerts are real, investigate them, write up what happened, and
hand real incidents to a **SOAR** (security orchestration) platform that opens a ticket and runs
containment: isolate the host, disable the user.

## The problem

Handling one alert is a long, multi-step process that crosses many unreliable systems and
waits on people:

- It calls flaky services: the SIEM times out, the LLM is rate-limited, SOAR is mid-upgrade.
- It runs for minutes (AI investigation) to hours (waiting for an analyst).
- It must have **side effects exactly once**: two tickets for one incident, or a host left
  isolated with no ticket, are real operational damage.
- It has **deadlines**: an unreviewed critical alert must escalate on time.

## Why it matters

Each failure mode is silent. A worker crash mid-investigation, a lost reply from SOAR, or a
missed review deadline doesn't throw an error anyone sees — the case just sits, or happens twice.
At SOC volumes, "rarely" means every day, and a missed alert is a breach that went unnoticed.

## How this app solves it

Every alert becomes one Temporal **workflow**. The workflow code reads like the happy path;
Temporal supplies durability, retries, timers and exactly-once bookkeeping. The outside world
(Splunk, LLM, SOAR, the app's Postgres) is mocked as separate containers so you can break any of
them from the console and watch the case carry on. No keys or accounts needed.

## Concepts

| Concept | In this app |
|---|---|
| **Case** | One alert's journey: triage → investigation → LLM-drafted report → analyst review → containment + one SOAR ticket. Case id = workflow id = `case-<alert id>`. |
| **Analyst** | The human in the loop. Approves, rejects, or steers the AI (rewrite, widen the search window, apply a MITRE ATT&CK lens) from the console, via a Signal or an Update. |
| **Workflow** | `CaseWorkflow`: the durable code that decides what happens next. It does no I/O itself; it calls **activities** (the steps that touch the outside world) and waits. |

Next: [the guarantees](guarantees.md) · [architecture](architecture.md) · [run it](run.md) · [demo script](scenarios.md).
