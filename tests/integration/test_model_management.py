import unittest
from dataclasses import replace

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditReason, AuditResult
from agent_foundry.framework.resources import ProviderConfig
from tests.mock_accounts import login


class ModelManagementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(self.app.close)
        self.models = self.app.models
        self.admin = login(self.app, "admin")
        self.tester = login(self.app, "tester")
        self.config = ProviderConfig(
            "simulated", "model-1", "https://model.invalid/v1", "env:MODEL_KEY"
        )

    def test_save_read_and_select_preserve_revisions(self) -> None:
        first = self.models.save(self.admin, "reports", "报告模型", self.config)
        binding = self.models.select(login(self.app, "admin"), "reports", first.revision)
        draft = self.app.create_agent("报告助手", login(self.app, "developer"))
        configured = self.app.save_draft(
            draft,
            {"instructions": "整理报告", "engine": "simulated", "resources": (binding,)},
            login(self.app, "developer"),
        )
        second = self.models.save(
            login(self.app, "admin"), "reports", "报告模型", replace(self.config, model="model-2")
        )
        self.assertEqual(
            self.models.get(login(self.app, "admin"), "reports", first.revision), first
        )
        self.assertEqual(
            self.models.get(login(self.app, "admin"), "reports", second.revision), second
        )
        self.assertEqual(second.revision, first.revision + 1)
        agent = self.app.get_draft_agent(configured, login(self.app, "developer"))
        self.assertEqual(agent.provider_revision, first.revision)
        self.assertEqual(first.config, self.config)

    def test_denied_and_invalid_do_not_change_revision(self) -> None:
        first = self.models.save(self.admin, "reports", "报告模型", self.config)
        with self.assertRaises(PermissionError):
            self.models.save(self.tester, "reports", "报告模型", self.config)
        with self.assertRaisesRegex(ValueError, "凭据引用") as error:
            self.models.save(
                self.admin,
                "reports",
                "报告模型",
                replace(self.config, credential_ref="synthetic-secret"),
            )
        self.assertNotIn("synthetic-secret", str(error.exception))
        self.assertEqual(self.models.get(self.admin, "reports", first.revision), first)
        with self.assertRaises(LookupError):
            self.models.get(self.admin, "reports", first.revision + 1)

    def test_management_audit_is_correlated_by_request(self) -> None:
        self.models.save(self.admin, "reports", "报告模型", self.config)
        with self.assertRaises(PermissionError):
            self.models.save(self.tester, "reports", "报告模型", self.config)
        auditor = login(self.app, "auditor")
        success = self.app.storage.query_audit(auditor, request_id=self.admin.request_id)
        denied = self.app.storage.query_audit(auditor, request_id=self.tester.request_id)
        self.assertTrue(
            any(
                event.action == AuditAction.PROVIDER_SAVE and event.result == AuditResult.SUCCESS
                for event in success
            )
        )
        self.assertTrue(
            any(
                event.action == AuditAction.PROVIDER_SAVE
                and event.decision == AuditDecision.DENY
                and event.reason_code == AuditReason.PERMISSION_DENIED
                for event in denied
            )
        )
        self.assertNotIn(self.config.credential_ref, str(success))
