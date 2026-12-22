import unittest
from dataclasses import replace
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.audit import AuditAction, AuditDecision, AuditResult
from tests.contracts.test_sdk import Loopback
from tests.mock_accounts import login


class ModelProbeTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_probe_uses_pinned_revision_and_audits(self) -> None:
        server = Loopback(self, "codex")
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
            provider_credentials={server.config.endpoint: server.config.credential_ref},
        )
        self.addCleanup(app.close)
        admin = login(app, "admin")
        first = app.models.save(admin, "probe", "测试", server.config)
        self.assertEqual(server.requests, [])
        result = await app.models.test(admin, "probe", first.revision)
        self.assertTrue(result.success)
        self.assertEqual(server.requests[0][1], server.config.model)
        self.assertEqual(
            (result.resource_id, result.revision, result.request_id),
            ("probe", first.revision, admin.request_id),
        )
        self.assertEqual(len(server.requests), 1)
        tester = login(app, "tester")
        with self.assertRaises(PermissionError):
            await app.models.test(tester, "probe", first.revision)
        self.assertEqual(len(server.requests), 1)
        auditor = login(app, "auditor")
        events = app.storage.query_audit(auditor, request_id=tester.request_id)
        self.assertTrue(
            any(
                e.action == AuditAction.PROVIDER_TEST and e.decision == AuditDecision.DENY
                for e in events
            )
        )
        events = app.storage.query_audit(auditor, request_id=admin.request_id)
        self.assertTrue(
            any(
                e.action == AuditAction.PROVIDER_TEST and e.result == AuditResult.SUCCESS
                for e in events
            )
        )
        self.assertNotIn(server.config.credential_ref, str(events))

    async def test_failed_and_untrusted_probe_never_falls_back(self) -> None:
        server = Loopback(self, "codex", failing=True)
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
            provider_credentials={server.config.endpoint: server.config.credential_ref},
        )
        self.addCleanup(app.close)
        admin = login(app, "admin")
        first = app.models.save(admin, "probe", "测试", server.config)
        second = app.models.save(
            admin, "probe", "测试", replace(server.config, credential_ref="env:OTHER_KEY")
        )
        denied = await app.models.test(admin, "probe", second.revision)
        self.assertFalse(denied.success)
        self.assertEqual(denied.reason, "model_unavailable")
        self.assertEqual(server.requests, [])
        failed = await app.models.test(admin, "probe", first.revision)
        self.assertFalse(failed.success)
        self.assertEqual(failed.reason, "engine_failure")
        self.assertEqual(len(server.requests), 1)
        self.assertNotIn(server.config.credential_ref, str(failed))
        self.assertNotIn("synthetic", str(failed))

    async def test_failed_access_audit_blocks_probe_before_sdk_request(self) -> None:
        server = Loopback(self, "codex")
        app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(),
            provider_credentials={server.config.endpoint: server.config.credential_ref},
        )
        self.addCleanup(app.close)
        app.models.save(login(app, "admin"), "probe", "测试", server.config)
        admin = login(app, "admin")
        with app.storage.transaction() as tx:
            store = type(tx.audit)
        with (
            patch.object(store, "append", side_effect=OSError("合成写入故障")),
            self.assertLogs("agent_foundry.framework.audit", "ERROR") as logs,
            self.assertRaises(OSError),
        ):
            await app.models.test(admin, "probe", 1)
        self.assertIn(admin.request_id, str(logs.output))
        self.assertEqual(server.requests, [])
