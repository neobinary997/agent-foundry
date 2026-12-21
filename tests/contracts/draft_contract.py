import json
import unittest
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

from agent_foundry.framework.agents import AgentService
from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.authorization import AgentAction, CallContext, PrincipalKind
from agent_foundry.framework.authorization.service import GrantService
from agent_foundry.framework.interfaces.agents import Draft, DraftConflict
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.resources import ResourceCatalog
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG


class DraftContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.addCleanup(self.storage.close)
        self.service = AgentService(self.storage)
        self.draft = self.service.create_agent("助手", context("agent.create"))
        self.editor = context("editor")
        GrantService(self.storage).grant(
            context("grant.manage"),
            self.draft.agent_id,
            self.editor.principal_kind,
            self.editor.principal_id,
            frozenset({AgentAction.EDIT}),
        )

    def test_partial_saves_preserve_previous_revision(self) -> None:
        first = self.service.save_draft(self.draft, {"instructions": "整理报告"}, self.editor)
        second = self.service.save_draft(first, {"engine": "simulated"}, context("editor"))
        self.assertEqual((first.version, second.version), (2, 3))
        self.assertEqual(second.instructions, "整理报告")
        self.assertEqual(second.engine, "simulated")
        with self.storage.transaction() as tx:
            agent = tx.agents.get_agent(self.draft.agent_id)
            assert agent is not None
            self.assertIsNone(agent.current_release_seq)
            self.assertIsNone(agent.active_plan_id)
            self.assertEqual(tx.agents.get_draft(self.draft.agent_id, 2), first)
            self.assertEqual(tx.agents.get_draft(self.draft.agent_id, 3), second)

        grant = GrantService(self.storage).current_grant(self.editor, self.draft.agent_id)
        assert grant is not None
        self.assertEqual(grant.actions, {AgentAction.EDIT})

    def test_untrusted_draft_fields_are_ignored(self) -> None:
        forged = replace(self.draft, instructions="伪造", engine="伪造")
        saved = self.service.save_draft(forged, {"instructions": "真实"}, self.editor)
        self.assertIsNone(saved.engine)
        self.assertEqual(saved.instructions, "真实")

    def test_denied_invalid_and_stale_saves_are_audited(self) -> None:
        stranger = context("agent.edit", scope="other")
        with self.assertRaises(PermissionError):
            self.service.save_draft(self.draft, {"engine": "x"}, stranger)
        (denied,) = self.storage.query_audit(
            context("audit.read", scope="other"), request_id=stranger.request_id
        )
        self.assertEqual(denied.decision, AuditDecision.DENY)
        for payload in ('{"engine": 5}', '{"version": 5}', '{"resources": []}', "{}"):
            invalid = context("editor")
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                self.service.save_draft(self.draft, json.loads(payload), invalid)
            events = self.storage.query_audit(context("audit.read"), request_id=invalid.request_id)
            self.assertEqual(events[-1].reason_code, AuditReason.INVALID_CONFIG)
            self.assertEqual(events[-1].result, AuditResult.FAILURE)
            self.assertEqual(events[-1].action, AuditAction.DRAFT_SAVE)
        self.service.save_draft(self.draft, {"engine": "x"}, self.editor)
        with self.assertRaises(DraftConflict):
            self.service.save_draft(self.draft, {"engine": "y"}, context("editor"))

    def test_revoked_editor_cannot_save(self) -> None:
        GrantService(self.storage).revoke(
            context("grant.manage"),
            self.draft.agent_id,
            self.editor.principal_kind,
            self.editor.principal_id,
        )
        with self.assertRaises(PermissionError):
            self.service.save_draft(self.draft, {"engine": "x"}, self.editor)

    def test_missing_revision_beyond_storage_range_is_not_a_storage_failure(self) -> None:
        with self.assertRaises(LookupError):
            self.service.save_draft(
                replace(self.draft, version=2**63), {"engine": "x"}, self.editor
            )
        _, result = self.storage.query_audit(
            context("audit.read"), request_id=self.editor.request_id
        )
        self.assertEqual(result.reason_code, AuditReason.NOT_FOUND)
        with self.storage.transaction() as tx:
            store = tx.agents
        with self.assertRaises(RuntimeError):
            store.get_draft(self.draft.agent_id, 2**63)

    def test_invalid_unicode_cannot_create_an_unreadable_revision(self) -> None:
        with self.assertRaises(ValueError):
            self.service.save_draft(self.draft, {"instructions": "\ud800"}, self.editor)
        _, failure = self.storage.query_audit(
            context("audit.read"), request_id=self.editor.request_id
        )
        self.assertEqual(failure.reason_code, AuditReason.INVALID_CONFIG)
        with self.storage.transaction() as tx:
            self.assertIsNone(tx.agents.get_draft(self.draft.agent_id, 2))

    def test_invalid_draft_reference_is_audited_without_payload(self) -> None:
        for draft in (
            replace(self.draft, agent_id='{"body":"synthetic"}'),
            replace(self.draft, version=True),
            replace(self.draft, version=0),
        ):
            caller = context("editor")
            with self.subTest(draft=draft), self.assertRaises(ValueError):
                self.service.save_draft(draft, {"engine": "x"}, caller)
            (failed,) = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(failed.result, AuditResult.FAILURE)
            self.assertEqual(failed.reason_code, AuditReason.INVALID_CONFIG)
            self.assertNotIn("synthetic", repr(failed))

    def test_concurrent_editors_preserve_all_committed_revisions(self) -> None:
        other = replace(context("editor"), principal_id="other")
        GrantService(self.storage).grant(
            context("grant.manage"),
            self.draft.agent_id,
            PrincipalKind.USER,
            other.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        barrier = Barrier(2)

        def save(editor: CallContext) -> Draft | None:
            barrier.wait(timeout=10)
            try:
                return self.service.save_draft(
                    self.draft, {"instructions": editor.principal_id}, editor
                )
            except DraftConflict:
                return None

        editors = (self.editor, other)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(save, editors))
        (winner,) = [draft for draft in results if draft is not None]
        self.assertEqual(winner.version, 2)
        for editor, result in zip(editors, results, strict=True):
            decision, outcome = self.storage.query_audit(
                context("audit.read"), request_id=editor.request_id
            )
            self.assertEqual(decision.decision, AuditDecision.ALLOW)
            if result is None:
                self.assertEqual(outcome.result, AuditResult.FAILURE)
                self.assertEqual(outcome.reason_code, AuditReason.CONFLICT)
            else:
                self.assertEqual(outcome.result, AuditResult.SUCCESS)
                self.assertEqual(result.instructions, editor.principal_id)
        retry = replace(context("editor"), principal_id=editors[results.index(None)].principal_id)
        third = self.service.save_draft(winner, {"instructions": retry.principal_id}, retry)
        self.assertEqual(third.version, 3)
        self.assertEqual(third.instructions, retry.principal_id)
        with self.storage.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(self.draft.agent_id, 1), self.draft)
            self.assertEqual(tx.agents.get_draft(self.draft.agent_id, 2), winner)
            self.assertEqual(tx.agents.get_draft(self.draft.agent_id, 3), third)

    def test_success_audit_failure_rolls_back_revision(self) -> None:
        transaction = self.storage.transaction
        caller = context("editor")
        failed = False

        @contextmanager
        def failing_transaction() -> Iterator[Transaction]:
            nonlocal failed
            with transaction() as tx:
                append = tx.audit.append

                def save(event: AuditEvent) -> None:
                    nonlocal failed
                    if event.result == AuditResult.SUCCESS and not failed:
                        failed = True
                        raise PermissionError("合成审计故障")
                    append(event)

                with patch.object(tx.audit, "append", save):
                    yield tx

        with (
            patch.object(self.storage, "transaction", failing_transaction),
            self.assertRaisesRegex(PermissionError, "合成审计故障"),
        ):
            self.service.save_draft(self.draft, {"engine": "simulated"}, caller)
        with self.storage.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(self.draft.agent_id, 1), self.draft)
            self.assertIsNone(tx.agents.get_draft(self.draft.agent_id, 2))
        events = self.storage.query_audit(context("audit.read"), request_id=caller.request_id)
        self.assertEqual(events[-1].result, AuditResult.FAILURE)
        self.assertEqual(events[-1].reason_code, AuditReason.STORAGE_FAILURE)
        self.assertFalse(any(event.result == AuditResult.SUCCESS for event in events))

    def test_bound_model_revision_is_preserved_after_update(self) -> None:
        catalog = ResourceCatalog(self.storage)
        model = catalog.save_provider(context("resource.manage"), "model", "模型", CONFIG)
        bound = self.service.save_draft(
            self.draft, {"resources": ((model.resource_id, model.revision),)}, self.editor
        )
        catalog.save_provider(
            context("resource.manage"), "model", "新版", replace(CONFIG, model="next")
        )
        inherited = self.service.save_draft(bound, {"instructions": "新指令"}, self.editor)
        cleared = self.service.save_draft(inherited, {"resources": ()}, self.editor)
        self.assertEqual(cleared.resources, ())
        with self.storage.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(bound.agent_id, bound.version), bound)
            self.assertEqual(inherited.resources, (("model", 1),))
            self.assertEqual(
                tx.resources.get_provider(self.editor.scope, *bound.resources[0]), model
            )

    def test_invalid_bindings_do_not_create_revision(self) -> None:
        catalog = ResourceCatalog(self.storage)
        catalog.save_provider(context("resource.manage"), "model", "模型", CONFIG)
        catalog.save_provider(
            context("resource.manage"), "model", "新版", replace(CONFIG, model="next")
        )
        cases = (
            ((("model", 1), ("model", 1)), ValueError, AuditReason.INVALID_CONFIG),
            ((("model", 1), ("model", 2)), ValueError, AuditReason.INVALID_CONFIG),
            ((("model", 3),), LookupError, AuditReason.NOT_FOUND),
            ((("model", 2**63),), ValueError, AuditReason.INVALID_CONFIG),
            ((("model", True),), ValueError, AuditReason.INVALID_CONFIG),
            ((("bad id", 1),), ValueError, AuditReason.INVALID_CONFIG),
            (json.loads('[["model", 1]]'), ValueError, AuditReason.INVALID_CONFIG),
        )
        for bindings, error, reason in cases:
            caller = context("editor")
            with self.subTest(bindings=bindings), self.assertRaises(error):
                self.service.save_draft(self.draft, {"resources": bindings}, caller)
            _, failure = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(failure.reason_code, reason)
            with self.storage.transaction() as tx:
                self.assertIsNone(tx.agents.get_draft(self.draft.agent_id, 2))

    def test_store_rejects_invalid_bindings_before_writing_the_revision(self) -> None:
        ResourceCatalog(self.storage).save_provider(
            context("resource.manage"), "model", "模型", CONFIG
        )
        for bindings in (
            (("missing", 1),),
            (("model", 1), ("missing", 1)),
            (("model", 1), ("model", 1)),
            json.loads('[["model", 1]]'),
            (json.loads('["model", 1]'),),
            (("\ud800", 1),),
            (("model", True),),
            (("model", 2**63),),
        ):
            with self.subTest(bindings=bindings), self.storage.transaction() as tx:
                with self.assertRaises(ValueError):
                    tx.agents.append_draft(replace(self.draft, version=2, resources=bindings))
                self.assertIsNone(tx.agents.get_draft(self.draft.agent_id, 2))

    def test_out_of_range_provider_lookup_still_requires_an_open_transaction(self) -> None:
        with self.storage.transaction() as tx:
            resources = tx.resources
            self.assertIsNone(resources.get_provider("team-a", "missing", 2**63))
        with self.assertRaises(RuntimeError):
            resources.get_provider("team-a", "missing", 2**63)

    def test_other_scope_cannot_inherit_bound_resources(self) -> None:
        catalog = ResourceCatalog(self.storage)
        catalog.save_provider(context("resource.manage"), "model", "模型", CONFIG)
        bound = self.service.save_draft(self.draft, {"resources": (("model", 1),)}, self.editor)
        other = context("editor", scope="team-b")
        GrantService(self.storage).grant(
            context("grant.manage", scope=other.scope),
            bound.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.EDIT}),
        )
        with self.assertRaises(LookupError):
            self.service.save_draft(bound, {"instructions": "修改"}, other)
        with self.storage.transaction() as tx:
            self.assertIsNone(tx.agents.get_draft(bound.agent_id, 3))
        cleared = self.service.save_draft(bound, {"resources": ()}, other)
        self.assertEqual(cleared.resources, ())

    def test_application_revision_is_saved_and_inherited(self) -> None:
        self.assertEqual(self.draft.application_revision, "generic-v1")
        saved = self.service.save_draft(
            self.draft, {"application_revision": "reports-v2"}, self.editor
        )
        inherited = self.service.save_draft(saved, {"instructions": "整理"}, self.editor)
        cleared = self.service.save_draft(inherited, {"application_revision": None}, self.editor)
        self.assertEqual(inherited.application_revision, "reports-v2")
        self.assertIsNone(cleared.application_revision)
        with self.storage.transaction() as tx:
            self.assertEqual(tx.agents.get_draft(saved.agent_id, saved.version), saved)
            self.assertEqual(tx.agents.get_draft(cleared.agent_id, cleared.version), cleared)

    def test_application_revision_rejects_invalid_values(self) -> None:
        for payload in ('{"application_revision": 5}', '{"application_revision": "\\ud800"}'):
            caller = context("editor")
            with self.assertRaises(ValueError):
                self.service.save_draft(self.draft, json.loads(payload), caller)
            _, failure = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(failure.reason_code, AuditReason.INVALID_CONFIG)

    def test_forged_application_revision_is_ignored(self) -> None:
        forged = replace(self.draft, application_revision="forged")
        saved = self.service.save_draft(forged, {"engine": "simulated"}, self.editor)
        self.assertEqual(saved.application_revision, "generic-v1")
