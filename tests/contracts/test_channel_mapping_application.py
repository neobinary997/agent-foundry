import unittest

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.channels.identity import ExternalIdentity, IdentityRejected
from agent_foundry.channels.mock_identity import Account
from tests.mock_accounts import login


class MappingApplicationTests(unittest.TestCase):
    def test_mapping_changes_identity_without_granting_debug_or_changing_web(self) -> None:
        web = ExternalIdentity("web", "console", "tester")
        external = ExternalIdentity("feishu", "app", "sender")
        source = MockIdentitySource(bindings=((web, Account.TESTER), (external, Account.ADMIN)))
        app = start(StorageBackend.MEMORY, identity_source=source, channel_key=b"k" * 32)
        self.addCleanup(app.close)
        admin = login(app, "admin")
        instance = app.channels.create(
            admin,
            name="test",
            channel="feishu",
            application_id="app",
            method="websocket",
            credentials={"app_secret": "synthetic-value"},
        )
        draft = app.create_agent("报告助手", login(app, "developer"))
        app.bots.bind(login(app, "admin"), instance.instance_id, draft.agent_id, draft.version)
        with self.assertRaises(IdentityRejected):
            login(app, external)
        app.mappings.bind(login(app, "admin"), instance.instance_id, external.external_id, "tester")
        tester = login(app, external)
        self.assertEqual(tester.principal_id, "tester")
        with self.assertRaises(PermissionError):
            app.bots.resolve(tester, instance.instance_id)
        app.mappings.change(
            login(app, "admin"), instance.instance_id, external.external_id, "tester", "user"
        )
        self.assertEqual(login(app, external).principal_id, "user")
        self.assertEqual(login(app, web).principal_id, "tester")
        app.mappings.unbind(login(app, "admin"), instance.instance_id, external.external_id)
        with self.assertRaises(IdentityRejected):
            login(app, external)
        self.assertEqual(login(app, web).principal_id, "tester")
