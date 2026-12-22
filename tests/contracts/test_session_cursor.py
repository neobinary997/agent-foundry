import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


class MemorySessionCursorTests(unittest.IsolatedAsyncioTestCase):
    backend = StorageBackend.MEMORY

    async def test_session_cursor_is_isolated_from_other_owners(self) -> None:
        path = None
        if self.backend == StorageBackend.SQLITE:
            path = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite"
        app = start(self.backend, sqlite_path=path, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        first = await entry.execute("首份报告", login(app, "tester"))
        await app.wait(first.id, login(app, "tester"))
        second = await entry.execute("第二份报告", login(app, "tester"))
        await app.wait(second.id, login(app, "tester"))
        page = app.history.list_sessions(login(app, "tester"), limit=1)
        self.assertIsNotNone(page.next_cursor)
        self.assertEqual(page.sessions[0].session_id, second.session_id)

        other = app.get_draft_agent(draft, login(app, "admin"))
        handle = await other.execute("另一主体的报告", login(app, "admin"))
        await app.wait(handle.id, login(app, "admin"))
        self.assertEqual(app.history.list_sessions(login(app, "tester"), limit=1), page)
        tail = app.history.list_sessions(login(app, "tester"), cursor=page.next_cursor)
        self.assertEqual([s.session_id for s in tail.sessions], [first.session_id])


class SQLiteSessionCursorTests(MemorySessionCursorTests):
    backend = StorageBackend.SQLITE
