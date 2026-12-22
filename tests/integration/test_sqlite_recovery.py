import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import aclosing, closing
from pathlib import Path

from agent_foundry.bootstrap import Application, StorageBackend, StorageUnavailable, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPause, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import configure_agent, login


def open_app(path: Path) -> Application[object]:
    return start(
        StorageBackend.SQLITE,
        sqlite_path=path,
        identity_source=MockIdentitySource(),
        retain_messages=True,
        retain_native_history=True,
        max_concurrency=1,
    )


async def interrupt_worker(path: Path) -> None:
    # 子进程不运行退出清理，遗留的临时工作目录由父测试的临时目录统一管理。
    tempfile.tempdir = str(path.parent)
    app = open_app(path)
    draft = configure_agent(app, "simulated", CONFIG)
    entry = app.get_draft_agent(draft, login(app, "tester"))
    sessions = []
    for message in ("甲首问", "乙首问"):
        first = await entry.execute(message, login(app, "tester"))
        await app.wait(first.id, login(app, "tester"))
        sessions.append(first.session_id)
    engine = app.runtimes.resolve("simulated")
    assert isinstance(engine, SimulatedRuntime)
    pause = SimulationPause()
    engine.enqueue(SimulationPlan(pause=pause))
    running, queued = sessions
    first_follow = app.get_session_agent(running, login(app, "tester"))
    await first_follow.resume(running, "追问", login(app, "tester"))
    await asyncio.wait_for(pause.reached.wait(), 2)
    second_follow = app.get_session_agent(queued, login(app, "tester"))
    await second_follow.resume(queued, "追问", login(app, "tester"))
    os._exit(0)


class SQLiteRecoveryTests(unittest.IsolatedAsyncioTestCase):
    async def test_start_refuses_to_recover_a_live_turn(self) -> None:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "live.sqlite"
        async with aclosing(open_app(path)) as app:
            draft = configure_agent(app, "simulated", CONFIG)
            entry = app.get_draft_agent(draft, login(app, "tester"))
            engine = app.runtimes.resolve("simulated")
            assert isinstance(engine, SimulatedRuntime)
            pause = SimulationPause()
            engine.enqueue(SimulationPlan(pause=pause))
            turn = await entry.execute("首问", login(app, "tester"))
            try:
                await asyncio.wait_for(pause.reached.wait(), 2)
                with self.assertRaisesRegex(StorageUnavailable, "执行者"):
                    open_app(path).close()
                self.assertEqual(app.get_run(turn.id, login(app, "tester")).status, "RUNNING")
            finally:
                pause.release.set()
            self.assertEqual((await app.wait(turn.id, login(app, "tester"))).status, "COMPLETED")

    def test_process_exit_recovers_both_turns_without_replay(self) -> None:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "interrupted.sqlite"
        subprocess.run([sys.executable, "-m", __name__, str(path)], check=True, timeout=10)
        with closing(open_app(path)) as app:
            with app.storage.transaction() as tx:
                first, second, running, queued = tx.runs.list_runs()
            self.assertEqual((first.status, second.status), ("COMPLETED", "COMPLETED"))
            self.assertEqual((running.status, queued.status), ("FAILED", "CANCELLED"))
            self.assertEqual(
                (running.session_id, queued.session_id), (first.session_id, second.session_id)
            )
            for run, expected in (
                (running, ["PENDING", "RUNNING", "FAILED"]),
                (queued, ["PENDING", "CANCELLED"]),
            ):
                events = app.history.list_events(run.run_id, login(app, "tester"))
                self.assertEqual([event.kind for event in events], expected)
                logs = app.storage.query_audit(login(app, "auditor"), request_id=run.request_id)
                self.assertEqual(
                    [e.run_id for e in logs if e.action == "run.recover" and e.result == "success"],
                    [run.run_id],
                )
            sessions = app.history.list_sessions(login(app, "tester")).sessions
            self.assertEqual([s.active_run_id for s in sessions], [None, None])
            with self.assertRaises(NativeHistoryUnavailable):
                app.get_session_agent(running.session_id, login(app, "tester"))
            app.get_session_agent(queued.session_id, login(app, "tester"))
            messages = app.history.list_messages(first.session_id, login(app, "tester"))
            self.assertEqual([m.body for m in messages], ["甲首问", "合成回复", "追问"])
            engine = app.runtimes.resolve("simulated")
            assert isinstance(engine, SimulatedRuntime)
            self.assertEqual(engine.call_count, 0)


if __name__ == "__main__":
    asyncio.run(interrupt_worker(Path(sys.argv[1])))
