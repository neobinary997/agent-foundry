import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class BotOptionsTests(unittest.TestCase):
    def test_options_are_scoped_and_require_management(self) -> None:
        for backend in (StorageBackend.MEMORY, StorageBackend.SQLITE):
            with self.subTest(backend=backend), TemporaryDirectory() as directory:
                path = (
                    Path(directory) / "options.sqlite" if backend == StorageBackend.SQLITE else None
                )
                app = start(backend, sqlite_path=path, identity_source=MockIdentitySource())
                try:
                    draft = configure_agent(app, "simulated", CONFIG)
                    updated = app.save_draft(
                        draft, {"instructions": "新版"}, login(app, "developer")
                    )
                    admin = login(app, "admin")
                    options = app.bots.options(admin)
                    self.assertIn((draft.agent_id, "报告助手", (1, 2, 3)), options)
                    other = replace(admin, scope="other-team")
                    scoped = app.bots.options(other)
                    self.assertIn((draft.agent_id, "报告助手", (1,)), scoped)
                    self.assertEqual(updated.version, 3)
                    with self.assertRaises(PermissionError):
                        app.bots.options(login(app, "developer"))
                finally:
                    app.close()
