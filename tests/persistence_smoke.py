"""Run explicitly with the loopback SDK smoke suite."""

from agent_foundry.runs import RunStatus
from agent_foundry.storage import SQLiteRunStore
from tests.lifecycle_smoke import ALICE, LifecycleCase


class PersistenceSmoke(LifecycleCase):
    async def test_codex_reopens_native_history(self):
        await self.restart("codex")

    async def test_claude_reopens_native_history(self):
        await self.restart("claude")

    async def restart(self, engine):
        path = self.root / "history.sqlite"
        with SQLiteRunStore(path) as store:
            api = self.framework(engine, store=store)
            first = await api.get_agent("amber", ALICE).execute("start-amber", ALICE)
            record = await api.wait(first.id, ALICE)
            self.assertEqual(record.status, RunStatus.COMPLETED)
            native = store.sessions.native_id(record.session_id)
            self.assertTrue(native)
        with SQLiteRunStore(path) as store:
            fresh = self.framework(engine, store=store)
            self.assertEqual(fresh.get_run(first.id, ALICE), record)
            followup = await fresh.get_agent("amber", ALICE).resume(
                first.session_id, "after-restart", ALICE
            )
            result = await fresh.wait(followup.id, ALICE)
            self.assertEqual(result.status, RunStatus.COMPLETED)
            self.assertEqual(result.session_id, first.session_id)
            self.assertEqual(store.sessions.native_id(result.session_id), native)
            self.assertNotIn(native, repr(result))
        self.assertEqual(self.server.calls, [("amber", "pool_snapshot")])
        for marker in ("start-amber", "snapshot-amber", "after-restart"):
            self.assertIn(marker, self.server.requests["amber"][-1])
