import unittest
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from typing import Never
from unittest.mock import patch

from agent_foundry.framework.agents import AgentCreationDenied, AgentService
from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.interfaces.agents import Agent, Draft
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from tests.contracts.audit_contract import context


class AgentCreationContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.addCleanup(self.storage.close)
        self.service = AgentService(self.storage)

    def test_denial_then_authorized_creation_of_the_same_name(self) -> None:
        name = "报告助手"
        caller = context("history.read")
        with self.assertRaises(AgentCreationDenied):
            self.service.create_agent(name, caller)
        creator = context("agent.create")
        draft = self.service.create_agent(name, creator)
        with self.storage.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertEqual(agent.name, name)
            self.assertEqual(agent.agent_id, draft.agent_id)
            self.assertIsNone(agent.active_plan_id)
            self.assertIsNone(agent.current_release_seq)
            self.assertEqual(tx.agents.get_draft(agent.agent_id, 1), draft)
            self.assertIsNone(tx.agents.get_draft(agent.agent_id, 2))
        denied, success = self.storage.query_audit(context("audit.read"))
        self.assertEqual(denied.request_id, caller.request_id)
        self.assertEqual(denied.decision, AuditDecision.DENY)
        self.assertEqual(success.request_id, creator.request_id)
        self.assertEqual(success.result, AuditResult.SUCCESS)
        self.assertEqual(success.target_id, draft.agent_id)

    def test_blank_name_fails_without_a_success_record(self) -> None:
        creator = context("agent.create")
        with self.assertRaises(ValueError):
            self.service.create_agent("  ", creator)
        (failure,) = self.storage.query_audit(context("audit.read"))
        self.assertEqual(failure.request_id, creator.request_id)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        self.assertEqual(failure.reason_code, AuditReason.INVALID_CONFIG)

    def check_creation_failure(self, point: str) -> None:
        transaction = self.storage.transaction
        existing = self.service.create_agent("已有助手", context("agent.create"))
        with self.storage.transaction() as tx:
            old_agent = tx.agents.get_agent(existing.agent_id)
            old_draft = tx.agents.get_draft(existing.agent_id, 1)
        creator = context("agent.create")
        written_ids: list[str] = []
        fault = OSError(f"合成故障 {point}")
        failures = 0

        def fail(*args: object) -> Never:
            nonlocal failures
            failures += 1
            raise fault

        @contextmanager
        def failing_transaction() -> Iterator[Transaction]:
            with transaction() as tx:
                if failures and point != "unavailable":
                    yield tx
                    return
                insert_agent = tx.agents.insert_agent
                append_audit = tx.audit.append

                def insert(agent: Agent) -> None:
                    written_ids.append(agent.agent_id)
                    insert_agent(agent)

                def save_audit(event: AuditEvent) -> None:
                    if point == "unavailable" or (
                        point == "audit" and event.result == AuditResult.SUCCESS
                    ):
                        fail()
                    append_audit(event)

                with (
                    patch.object(tx.agents, "insert_agent", insert),
                    patch.object(tx.agents, "append_draft", fail)
                    if point == "draft"
                    else nullcontext(),
                    patch.object(tx.audit, "append", save_audit),
                ):
                    yield tx
                    if point == "commit":
                        fail()

        self.assertEqual(
            self.storage.query_audit(context("audit.read"), request_id=creator.request_id), ()
        )
        with (
            patch.object(self.storage, "transaction", failing_transaction),
            self.assertLogs("agent_foundry.framework.audit", level="ERROR")
            if point == "unavailable"
            else nullcontext() as logs,
            self.assertRaises(OSError) as error,
        ):
            self.service.create_agent("报告助手", creator)
        self.assertIs(error.exception, fault)
        (agent_id,) = written_ids
        with self.storage.transaction() as tx:
            self.assertEqual(tx.agents.get_agent(existing.agent_id), old_agent)
            self.assertEqual(tx.agents.get_draft(existing.agent_id, 1), old_draft)
            self.assertIsNone(tx.agents.get_agent(agent_id))
            self.assertIsNone(tx.agents.get_draft(agent_id, 1))
        records = self.storage.query_audit(context("audit.read"), request_id=creator.request_id)
        if point == "unavailable":
            assert logs is not None
            self.assertTrue(any(creator.request_id in line for line in logs.output))
            self.assertEqual(failures, 2)
            self.assertEqual(records, ())
        else:
            self.assertEqual(failures, 1)
            (failure,) = records
            self.assertEqual(failure.request_id, creator.request_id)
            self.assertEqual(failure.action, AuditAction.AGENT_CREATE)
            self.assertEqual(failure.target_id, agent_id)
            self.assertEqual(failure.result, AuditResult.FAILURE)
            self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)
        creator = context("agent.create")
        draft = self.service.create_agent("报告助手", creator)
        with self.storage.transaction() as tx:
            agent = tx.agents.get_agent(draft.agent_id)
            assert agent is not None
            self.assertEqual(agent.name, "报告助手")
            self.assertEqual(tx.agents.get_draft(draft.agent_id, 1), draft)
        (success,) = self.storage.query_audit(context("audit.read"), request_id=creator.request_id)
        self.assertEqual(success.action, AuditAction.AGENT_CREATE)
        self.assertEqual(success.result, AuditResult.SUCCESS)
        self.assertEqual(success.target_id, draft.agent_id)

    def test_first_draft_failure_rolls_back(self) -> None:
        self.check_creation_failure("draft")

    def test_success_audit_failure_rolls_back(self) -> None:
        self.check_creation_failure("audit")

    def test_commit_failure_rolls_back(self) -> None:
        self.check_creation_failure("commit")

    def test_unavailable_audit_warns_and_never_returns_success(self) -> None:
        self.check_creation_failure("unavailable")

    def test_listing_candidates_reads_agent_metadata_including_pending_changes(self) -> None:
        first = Agent("first", "助手")
        second = Agent("second", "停用助手", enabled=False)
        with self.storage.transaction() as tx:
            tx.agents.insert_agent(first)
            tx.agents.append_draft(Draft(first.agent_id, 1, instructions="正文"))
        with self.storage.transaction() as tx:
            tx.agents.insert_agent(second)
            self.assertCountEqual(tx.agents.list_agents(), (first, second))

    def test_store_rejects_invalid_agent_references_and_drafts(self) -> None:
        with self.storage.transaction() as tx:
            for agent in (
                Agent("a", "助手", active_plan_id="missing"),
                Agent("a", "助手", current_release_seq=1),
            ):
                with self.assertRaises(ValueError):
                    tx.agents.insert_agent(agent)
            tx.agents.insert_agent(Agent("a", "助手"))
            with self.assertRaises(ValueError):
                tx.agents.insert_agent(Agent("a", "助手"))
            with self.assertRaises(ValueError):
                tx.agents.append_draft(Draft("missing", 1))
            with self.assertRaises(ValueError):
                tx.agents.append_draft(Draft("a", 2))
