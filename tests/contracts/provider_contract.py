import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.interfaces.storage import Storage, Transaction
from agent_foundry.framework.resources import ProviderConfig, ResourceCatalog
from tests.contracts.audit_contract import context

CONFIG = ProviderConfig("simulated", "model-1", "https://model.invalid/v1", "env:MODEL_KEY")


class ProviderContract(unittest.TestCase):
    def create_storage(self) -> Storage:
        raise NotImplementedError

    def setUp(self) -> None:
        self.storage = self.create_storage()
        self.catalog = ResourceCatalog(self.storage)
        self.manager = context("resource.manage")

    def test_save_without_agent_preserves_each_revision_and_audits_change(self) -> None:
        first = self.catalog.save_provider(self.manager, "model", "初版", CONFIG)
        second_config = replace(CONFIG, model="model-2")
        second = self.catalog.save_provider(
            context("resource.manage"), "model", "新版", second_config
        )
        self.assertEqual((first.revision, second.revision), (1, 2))
        self.assertEqual(first.config, CONFIG)
        self.assertEqual(second.config, second_config)
        self.assertNotEqual(first.digest, second.digest)
        for saved in (first, second):
            self.assertEqual(
                self.catalog.get_provider(context("resource.manage"), "model", saved.revision),
                saved,
            )
        decision, result = self.storage.query_audit(
            context("audit.read"), request_id=self.manager.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(result.result, AuditResult.SUCCESS)
        self.assertEqual(result.action, AuditAction.PROVIDER_SAVE)
        self.assertEqual(result.target_id, "model")
        self.assertNotIn(CONFIG.credential_ref, str((decision, result)))

    def test_agent_permissions_do_not_grant_resource_access(self) -> None:
        for action in (AuditAction.PROVIDER_SAVE, AuditAction.PROVIDER_READ):
            caller = context("agent.create")
            with self.assertRaises(PermissionError):
                if action == AuditAction.PROVIDER_SAVE:
                    self.catalog.save_provider(caller, "model", "名称", CONFIG)
                else:
                    self.catalog.get_provider(caller, "model", 1)
            (denied,) = self.storage.query_audit(
                context("audit.read"), request_id=caller.request_id
            )
            self.assertEqual(denied.action, action)
            self.assertEqual(denied.decision, AuditDecision.DENY)
            self.assertEqual(denied.reason_code, AuditReason.PERMISSION_DENIED)
        first = self.catalog.save_provider(self.manager, "model", "名称", CONFIG)
        self.assertEqual(first.revision, 1)

    def test_invalid_config_leaves_old_revision_and_only_failure_audit(self) -> None:
        first = self.catalog.save_provider(self.manager, "model", "初版", CONFIG)
        for bad in (
            replace(CONFIG, protocol="unknown"),
            replace(CONFIG, model="  "),
            replace(CONFIG, endpoint="garbage"),
            replace(CONFIG, endpoint="https://user%40model.invalid/v1"),
            replace(CONFIG, endpoint="https://model..invalid/v1"),
            replace(CONFIG, endpoint="https://model.invalid:99999"),
            replace(CONFIG, endpoint="https://user:synthetic@model.invalid"),
            replace(CONFIG, endpoint="https://model.invalid/?key=synthetic"),
            replace(CONFIG, credential_ref="synthetic"),
            replace(CONFIG, credential_ref="env:"),
        ):
            with self.subTest(bad=bad):
                caller = context("resource.manage")
                with self.assertRaises(ValueError):
                    self.catalog.save_provider(caller, "model", "新版", bad)
                decision, failure = self.storage.query_audit(
                    context("audit.read"), request_id=caller.request_id
                )
                self.assertEqual(decision.decision, AuditDecision.ALLOW)
                self.assertEqual(failure.result, AuditResult.FAILURE)
                self.assertEqual(failure.reason_code, AuditReason.INVALID_CONFIG)
                self.assertNotIn("synthetic", str((decision, failure)))
        with self.storage.transaction() as tx:
            self.assertEqual(tx.resources.latest_provider("team-a", "model"), first)

    def test_missing_revision_or_other_scope_never_falls_back_to_latest(self) -> None:
        self.catalog.save_provider(self.manager, "model", "初版", CONFIG)
        for scope, revision in (("team-a", 2), ("team-b", 1)):
            caller = context("resource.manage", scope)
            with self.assertRaises(LookupError):
                self.catalog.get_provider(caller, "model", revision)
            _, failure = self.storage.query_audit(
                context("audit.read", scope), request_id=caller.request_id
            )
            self.assertEqual(failure.action, AuditAction.PROVIDER_READ)
            self.assertEqual(failure.result, AuditResult.FAILURE)
            self.assertEqual(failure.reason_code, AuditReason.NOT_FOUND)

    def test_success_audit_failure_rolls_back_change_and_records_failure(self) -> None:
        first = self.catalog.save_provider(context("resource.manage"), "model", "初版", CONFIG)
        transaction = self.storage.transaction

        @contextmanager
        def fail_success_audit() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def fail(event: AuditEvent) -> None:
                    append(event)
                    if event.result == AuditResult.SUCCESS:
                        raise RuntimeError("成功审计故障")

                with patch.object(tx.audit, "append", fail):
                    yield tx

        with (
            patch.object(self.storage, "transaction", fail_success_audit),
            self.assertRaisesRegex(RuntimeError, "成功审计故障"),
        ):
            self.catalog.save_provider(self.manager, "model", "新版", replace(CONFIG, model="new"))
        with self.storage.transaction() as tx:
            self.assertEqual(tx.resources.latest_provider("team-a", "model"), first)
        decision, failure = self.storage.query_audit(
            context("audit.read"), request_id=self.manager.request_id
        )
        self.assertEqual(decision.decision, AuditDecision.ALLOW)
        self.assertEqual(failure.result, AuditResult.FAILURE)
        self.assertEqual(failure.reason_code, AuditReason.STORAGE_FAILURE)

    def test_other_scope_cannot_modify_or_claim_resource(self) -> None:
        first = self.catalog.save_provider(self.manager, "model", "初版", CONFIG)
        caller = context("resource.manage", "team-b")
        with self.assertRaises(PermissionError):
            self.catalog.save_provider(caller, "model", "新版", CONFIG)
        _, failure = self.storage.query_audit(
            context("audit.read", "team-b"), request_id=caller.request_id
        )
        self.assertEqual(failure.reason_code, AuditReason.PERMISSION_DENIED)
        with self.storage.transaction() as tx:
            self.assertEqual(tx.resources.latest_provider("team-a", "model"), first)
            self.assertIsNone(tx.resources.latest_provider("team-b", "model"))

    def test_invalid_identifier_name_or_revision_rejected_without_payload_in_audit(self) -> None:
        with self.assertRaises(ValueError):
            self.catalog.save_provider(self.manager, '{"body":"synthetic"}', "名称", CONFIG)
        records = self.storage.query_audit(
            context("audit.read"), request_id=self.manager.request_id
        )
        self.assertNotIn("synthetic", str(records))
        self.assertEqual(records[-1].reason_code, AuditReason.INVALID_CONFIG)
        with self.assertRaises(ValueError):
            self.catalog.save_provider(context("resource.manage"), "model", " ", CONFIG)
        self.catalog.save_provider(context("resource.manage"), "model", "名称", CONFIG)
        for revision in (0, -1, True, 2**63):
            with self.subTest(revision=revision), self.assertRaises(ValueError):
                self.catalog.get_provider(context("resource.manage"), "model", revision)

    def test_store_rejects_overwrite_gaps_and_writes_after_transaction(self) -> None:
        provider = self.catalog.save_provider(self.manager, "model", "初版", CONFIG)
        for revision in (1, 3):
            with self.assertRaises(ValueError), self.storage.transaction() as tx:
                tx.resources.append_provider(replace(provider, revision=revision, name="新版"))
        with self.storage.transaction() as tx:
            resources = tx.resources
            self.assertEqual(resources.latest_provider("team-a", "model"), provider)
        with self.assertRaises(RuntimeError):
            resources.append_provider(replace(provider, revision=2))
