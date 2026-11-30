"""Tests run against Temporal's time-skipping test server: a 2-minute wait takes no real time."""

import json
import uuid

import pytest
from temporalio.client import WorkflowUpdateFailedError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from activities import ai_investigate, ai_triage, fetch_alert, submit_to_soar
from shared import CaseInput, Decision
from workflows import CaseWorkflow

ACTIVITIES = [fetch_alert, ai_triage, ai_investigate, submit_to_soar]


@pytest.fixture(autouse=True)
def fast_fakes(monkeypatch, tmp_path):
    monkeypatch.setenv("FLAKY_FETCH_FAILURES", "1")  # still exercises one retry
    monkeypatch.setenv("INVESTIGATE_SECONDS", "0")
    monkeypatch.setenv("SOAR_FILE", str(tmp_path / "soar.json"))


def worker(env):
    return Worker(env.client, task_queue="t", workflows=[CaseWorkflow], activities=ACTIVITIES)


async def start_case(env, alert_id, timeout=120):
    return await env.client.start_workflow(
        CaseWorkflow.run, CaseInput(alert_id, timeout), id=f"case-{alert_id}", task_queue="t"
    )


async def wait_for_pending(env, handle):
    while (await handle.query(CaseWorkflow.get_status)).status != "PENDING_APPROVAL":
        await env.sleep(1)


async def test_approve_files_exactly_one_ticket(monkeypatch, tmp_path):
    monkeypatch.setenv("SOAR_LOSE_REPLY", "1")  # first submit "succeeds" but reply is lost
    async with await WorkflowEnvironment.start_time_skipping() as env, worker(env):
        handle = await start_case(env, uuid.uuid4().hex)
        await wait_for_pending(env, handle)
        # Validator: rejection without a reason is refused.
        with pytest.raises(WorkflowUpdateFailedError):
            await handle.execute_update(CaseWorkflow.decide, Decision(False, "ana"))
        await handle.execute_update(CaseWorkflow.decide, Decision(True, "ana"))
        result = await handle.result()
    assert result.status == "FILED"
    assert result.ticket_id == "SOAR-0001"
    tickets = json.loads((tmp_path / "soar.json").read_text())
    assert len(tickets) == 1  # retried submit did not double-file


async def test_no_decision_escalates():
    async with await WorkflowEnvironment.start_time_skipping() as env, worker(env):
        handle = await start_case(env, uuid.uuid4().hex, timeout=120)
        result = await handle.result()  # time-skipping jumps past the 2-minute wait
    assert result.status == "ESCALATED"


async def test_false_positive_closes_without_human():
    async with await WorkflowEnvironment.start_time_skipping() as env, worker(env):
        result = await (await start_case(env, "fp-" + uuid.uuid4().hex)).result()
    assert result.status == "CLOSED"
