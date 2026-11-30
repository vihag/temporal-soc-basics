"""Tests run against Temporal's time-skipping test server: a 2-minute wait takes no real time."""

import concurrent.futures
import json
import uuid

import pytest
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from activities import ACTIVITIES
from models import CaseInput, UserDecision, UserDecisionSignal
from workflow import CaseWorkflow


@pytest.fixture(autouse=True)
def fast_fakes(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # PDFs and soar_tickets.json land in a temp folder
    monkeypatch.setenv("FLAKY_FETCH_FAILURES", "1")  # still exercises one retry
    monkeypatch.setenv("INVESTIGATE_SECONDS", "0")


@pytest.fixture
async def env():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        with concurrent.futures.ThreadPoolExecutor() as pool:
            async with Worker(
                env.client,
                task_queue="t",
                workflows=[CaseWorkflow],
                activities=ACTIVITIES,
                activity_executor=pool,
            ):
                yield env


async def start_case(env, alert_id=None, timeout=120):
    alert_id = alert_id or uuid.uuid4().hex
    return await env.client.start_workflow(
        CaseWorkflow.run, CaseInput(alert_id, timeout), id=f"case-{alert_id}", task_queue="t"
    )


async def decide(env, handle, decision, text="", draft=1):
    """Wait until the given draft is up for review, then send the analyst's signal."""
    while True:
        case = await handle.query(CaseWorkflow.get_status)
        if case.status == "PENDING_REVIEW" and case.drafts == draft:
            break
        await env.sleep(1)
    await handle.signal(CaseWorkflow.user_decision_signal, UserDecisionSignal(decision, text))


async def test_approve_files_exactly_one_ticket(env, monkeypatch, tmp_path):
    monkeypatch.setenv("SOAR_LOSE_REPLY", "1")  # first submit "succeeds" but reply is lost
    handle = await start_case(env)
    await decide(env, handle, UserDecision.APPROVE)
    result = await handle.result()
    assert (result.status, result.ticket_id, result.drafts) == ("FILED", "SOAR-0001", 1)
    assert len(json.loads((tmp_path / "soar_tickets.json").read_text())) == 1  # no double-file
    assert (tmp_path / result.pdf).exists()


async def test_rewrite_widen_lens_then_approve(env):
    handle = await start_case(env)
    await decide(env, handle, UserDecision.REWRITE, "mention the CFO laptop", draft=1)
    await decide(env, handle, UserDecision.WIDEN, "72", draft=2)
    await decide(env, handle, UserDecision.LENS, "T1078,T1110", draft=3)
    await decide(env, handle, UserDecision.APPROVE, draft=4)
    result = await handle.result()
    assert (result.status, result.drafts) == ("FILED", 4)
    assert "mention the CFO laptop" in result.report  # rewrite feedback
    assert "72h Splunk search" in result.report  # widen tool finding
    assert "MITRE T1078,T1110 hunt" in result.report  # lens tool finding


async def test_too_many_rounds_escalates(env):
    handle = await start_case(env)
    for draft in (1, 2, 3, 4):  # the 4th "try again" is one too many
        await decide(env, handle, UserDecision.REWRITE, f"try {draft}", draft=draft)
    result = await handle.result()
    assert (result.status, result.drafts) == ("ESCALATED", 4)


async def test_no_decision_escalates(env):
    result = await (await start_case(env, timeout=120)).result()  # time-skipping jumps ahead
    assert result.status == "ESCALATED"


async def test_false_positive_closes_without_human(env):
    result = await (await start_case(env, "fp-" + uuid.uuid4().hex)).result()
    assert result.status == "CLOSED"
