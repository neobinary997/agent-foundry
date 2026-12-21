import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.applications import Handler
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.agents import Draft, DraftConfigurationError
from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.authorization import AgentAction, PrincipalKind
from agent_foundry.framework.interfaces.agents import Agent, DraftChanges
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.runtimes.simulated import SimulatedRuntime
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


class MemoryDraftAgentTests(unittest.TestCase):
    backend = StorageBackend.MEMORY

    def setUp(self) -> None:
        path = None
        if self.backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "debug.sqlite"
        self.app = start(self.backend, sqlite_path=path)
        self.addCleanup(self.app.close)
        runtime = self.app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        self.runtime = runtime
        self.actor = context("editor")
        draft = self.app.create_agent("助手", context("agent.create"))
        self.app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            self.actor.principal_kind,
            self.actor.principal_id,
            frozenset({AgentAction.EDIT, AgentAction.DEBUG}),
        )
        self.app.resources.save_provider(context("resource.manage"), "model", "模型", CONFIG)
        self.draft = self.app.save_draft(
            draft,
            {"instructions": "汇总报告", "engine": "simulated", "resources": (("model", 1),)},
            self.actor,
        )

    def test_entry_pins_stored_revision_even_after_later_edits(self) -> None:
        entry = self.app.get_draft_agent(self.draft, context("debug"))
        self.assertEqual((entry.agent_id, entry.version), (self.draft.agent_id, 2))
        self.assertEqual((entry.resource_id, entry.provider_revision), ("model", 1))
        self.assertEqual(entry.application_revision, "generic-v1")
        self.assertTrue(entry.configuration_fingerprint)
        self.app.resources.save_provider(
            context("resource.manage"), "model", "模型", replace(CONFIG, model="new")
        )
        newer = self.app.save_draft(self.draft, {"resources": (("model", 2),)}, self.actor)
        forged = replace(self.draft, instructions="伪造", engine="bad", resources=())
        self.assertEqual(self.app.get_draft_agent(forged, context("debug")), entry)
        current = self.app.get_draft_agent(newer, context("debug"))
        self.assertEqual(current.provider_revision, 2)
        self.assertNotEqual(current.configuration_fingerprint, entry.configuration_fingerprint)
        self.assertNotIn(CONFIG.credential_ref, repr(entry))
        self.assertEqual(self.runtime.call_count, 0)

    def test_debug_grant_is_specific_to_the_actor_scope_and_agent(self) -> None:
        other = self.app.create_agent("另一个", context("agent.create"))
        for caller, target in (
            (replace(context("agent.debug"), principal_id="other"), self.draft),
            (replace(context("agent.debug"), principal_kind=PrincipalKind.SERVICE), self.draft),
            (context("agent.debug", "team-b"), self.draft),
            (context("agent.debug"), other),
        ):
            with self.subTest(caller=caller, agent_id=target.agent_id):
                with self.assertRaises(PermissionError):
                    self.app.get_draft_agent(target, caller)
                (denied,) = self.app.storage.query_audit(
                    context("audit.read", caller.scope), request_id=caller.request_id
                )
                self.assertEqual(denied.decision, AuditDecision.DENY)
                self.assertEqual(denied.reason_code, AuditReason.PERMISSION_DENIED)
                self.assertEqual(denied.target_id, target.agent_id)
                self.assertIsNone(denied.run_id)
                self.assertIsNone(denied.session_id)
        self.assertEqual(self.runtime.call_count, 0)

    def test_decision_and_result_are_separate_and_do_not_contain_the_prompt(self) -> None:
        caller = context("debug")
        self.app.get_draft_agent(self.draft, caller)
        decision, result = self.app.storage.query_audit(
            context("audit.read"), request_id=caller.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(result.result, AuditResult.SUCCESS)
        self.assertNotIn("汇总报告", repr((decision, result)))
        self.assertNotIn(CONFIG.credential_ref, repr((decision, result)))

    def assert_rejected(self, draft: Draft, message: str, reason: str) -> None:
        caller = context("debug")
        with self.assertRaisesRegex(DraftConfigurationError, message) as caught:
            self.app.get_draft_agent(draft, caller)
        self.assertEqual(caught.exception.reason, reason)
        decision, result = self.app.storage.query_audit(
            context("audit.read"), request_id=caller.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(result.result, AuditResult.FAILURE)
        self.assertEqual(result.reason_code, reason)
        self.assertIsNone(result.run_id)
        self.assertIsNone(result.session_id)
        self.assertEqual(self.runtime.call_count, 0)

    def test_each_missing_requirement_is_reported_without_execution(self) -> None:
        self.app.resources.save_provider(
            context("resource.manage"), "other", "其他", replace(CONFIG, protocol="responses")
        )
        cases: tuple[tuple[DraftChanges, str, str], ...] = (
            ({"instructions": None}, "指令", "missing_instructions"),
            ({"instructions": "  "}, "指令", "missing_instructions"),
            ({"engine": None}, "引擎", "engine_unavailable"),
            ({"engine": "unregistered"}, "引擎", "engine_unavailable"),
            ({"resources": ()}, "模型服务", "model_required"),
            ({"resources": (("model", 1), ("other", 1))}, "模型服务", "model_required"),
            ({"resources": (("other", 1),)}, "协议", "protocol_mismatch"),
            ({"application_revision": None}, "处理器", "handler_unavailable"),
            ({"application_revision": "missing"}, "处理器", "handler_unavailable"),
        )
        current = self.draft
        for change, message, reason in cases:
            with self.subTest(change=change):
                incomplete = self.app.save_draft(current, change, self.actor)
                self.assert_rejected(incomplete, message, reason)
                current = self.app.save_draft(
                    incomplete,
                    {
                        "instructions": "汇总报告",
                        "engine": "simulated",
                        "resources": (("model", 1),),
                        "application_revision": "generic-v1",
                    },
                    self.actor,
                )
                self.app.get_draft_agent(current, context("debug"))
        self.assertEqual(self.runtime.call_count, 0)

    def test_handler_is_pinned_and_its_capabilities_are_not_silently_dropped(self) -> None:
        def unexpected(text: str) -> str:
            raise AssertionError("装配期间不应调用应用处理器")

        self.app.handlers.register(
            "report-v2", Handler(unexpected, unexpected, frozenset({"streaming"}))
        )
        self.app.handlers.register(
            "report-v3", Handler(unexpected, unexpected, frozenset({"streaming", "tools"}))
        )
        with self.assertRaises(ValueError):
            self.app.handlers.register("report-v3", Handler(str, str))
        second = self.app.save_draft(self.draft, {"application_revision": "report-v2"}, self.actor)
        third = self.app.save_draft(second, {"application_revision": "report-v3"}, self.actor)
        entry = self.app.get_draft_agent(second, context("debug"))
        self.assertEqual(entry.application_revision, "report-v2")
        self.assert_rejected(third, "能力", "capability_missing")
        self.assertEqual(self.app.get_draft_agent(second, context("debug")), entry)

    def test_disabled_agent_cannot_be_assembled(self) -> None:
        disabled = replace(self.draft, agent_id="disabled", version=1)
        with self.app.storage.transaction() as tx:
            tx.agents.insert_agent(Agent(disabled.agent_id, "停用助手", enabled=False))
            tx.agents.append_draft(disabled)
        self.app.grants.grant(
            context("grant.manage"),
            disabled.agent_id,
            self.actor.principal_kind,
            self.actor.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        self.assert_rejected(disabled, "停用", "agent_disabled")

    def test_cross_scope_grant_does_not_expose_provider(self) -> None:
        caller = context("debug", "team-b")
        self.app.grants.grant(
            context("grant.manage", caller.scope),
            self.draft.agent_id,
            caller.principal_kind,
            caller.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        with self.assertRaisesRegex(ValueError, "模型服务修订不可用"):
            self.app.get_draft_agent(self.draft, caller)
        _, failure = self.app.storage.query_audit(
            context("audit.read", caller.scope), request_id=caller.request_id
        )
        self.assertEqual(failure.reason_code, AuditReason.MODEL_UNAVAILABLE)
        self.assertEqual(self.runtime.call_count, 0)

    def test_audit_faults_block_entry_and_cannot_be_mistaken_for_permission_denial(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def fail_audit() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    if event.decision == decision_to_fail and event.result == result_to_fail:
                        raise PermissionError("审计故障")
                    append(event)

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        for caller, decision_to_fail, result_to_fail in (
            (context("debug"), AuditDecision.ALLOW, None),
            (replace(context("debug"), principal_id="other"), AuditDecision.DENY, None),
            (context("debug"), None, AuditResult.SUCCESS),
        ):
            with (
                self.subTest(decision=decision_to_fail, result=result_to_fail),
                patch.object(self.app.storage, "transaction", fail_audit),
                self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
                self.assertRaisesRegex(PermissionError, "审计故障"),
            ):
                self.app.get_draft_agent(self.draft, caller)
            events = self.app.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(len(events), 1 if result_to_fail is None else 2)
            if result_to_fail is not None:
                self.assertEqual(events[0].decision, AuditDecision.ALLOW)
            failure = events[-1]
            self.assertEqual(failure.action, AuditAction.DRAFT_DEBUG)
            self.assertEqual(failure.result, AuditResult.FAILURE)
            self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)
        self.app.get_draft_agent(self.draft, context("debug"))
        self.assertEqual(self.runtime.call_count, 0)

    def test_revocation_after_allow_blocks_configuration_read(self) -> None:
        transaction = self.app.storage.transaction
        caller = context("debug")

        @contextmanager
        def revoke_after_decision() -> Iterator[Transaction]:
            allowed = False
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    nonlocal allowed
                    append(event)
                    allowed = (
                        event.action == AuditAction.DRAFT_DEBUG
                        and event.decision == AuditDecision.ALLOW
                    )

                with patch.object(tx.audit, "append", intercept):
                    yield tx
            if allowed:
                self.app.grants.revoke(
                    context("grant.manage"),
                    self.draft.agent_id,
                    caller.principal_kind,
                    caller.principal_id,
                )

        with (
            patch.object(self.app.storage, "transaction", revoke_after_decision),
            self.assertRaises(PermissionError),
        ):
            self.app.get_draft_agent(self.draft, caller)
        decision, failure = self.app.storage.query_audit(
            context("audit.read"), request_id=caller.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(failure.reason_code, AuditReason.PERMISSION_DENIED)
        self.assertEqual(self.runtime.call_count, 0)

    def test_invalid_references_never_fall_back_to_latest(self) -> None:
        self.assert_rejected(replace(self.draft, version=True), "修订", "invalid_config")
        caller = context("debug")
        with self.assertRaises(LookupError):
            self.app.get_draft_agent(replace(self.draft, version=2**63), caller)
        _, result = self.app.storage.query_audit(
            context("audit.read"), request_id=caller.request_id
        )
        self.assertEqual(result.reason_code, AuditReason.NOT_FOUND)
        self.assertEqual(self.runtime.call_count, 0)


class SQLiteDraftAgentTests(MemoryDraftAgentTests):
    backend = StorageBackend.SQLITE
