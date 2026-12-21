import asyncio
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runs import RunStatus, StorageError
from agent_foundry.runtime import (
    Capabilities,
    Event,
    Result,
    Runtime,
    RuntimeRegistry,
    ToolEvent,
    Usage,
    WireProtocol,
)
from agent_foundry.storage import SQLiteRunStore


class Local(Runtime):
    protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

    @property
    def capabilities(self):
        return Capabilities(stream=True, resume=self.persist)

    async def execute(self, request):
        raise AssertionError("unexpected execute")

    async def stream(self, request, emit):
        tool = ToolEvent("lookup", "read", "mcp", "demo")
        emit(Event("tool_call", "raw-input", tool))
        emit(Event("tool_result", "raw-result", tool))
        emit(Event("message", "password=hidden"))
        return Result("token=private", "mapping" if self.persist else None, Usage(5, None), 1)

    async def resume(self, native_session_id, request, emit=None):
        if native_session_id != "mapping":
            raise AssertionError("wrong mapping")
        return Result(request.prompt.splitlines()[-1], native_session_id)


class PersistenceTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "history.sqlite"
        self.owner = CallContext("user", "alice", "group")
        self.allowed = True

    def framework(self, store, *, version="1", persist=True, model="mock"):
        resources = self.root / "resources.toml"
        resources.write_text(f"""
[providers.demo]
model = "{model}"
protocol = "responses"
base_url = "https://example.invalid"
""")
        (self.root / "role.md").write_text("offline")
        definition = self.root / "agent.toml"
        definition.write_text(f"""
id = "demo"
version = "{version}"
current = true
runtime = "local"
provider = "demo"
instructions = "role.md"
persist = {str(persist).lower()}
""")
        registry = RuntimeRegistry()
        registry.register("local", Local)
        factory = AgentFactory(
            AgentRegistry.load([definition]),
            ResourceCatalog.load(resources),
            registry,
            Authorization(lambda *_: ToolPolicy({}, {}, {}) if self.allowed else None),
        )
        return AgentFramework(factory, store=store)

    async def test_restart_restores_ordered_history_and_native_mapping(self):
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            agent = api.get_agent("demo", self.owner)
            first = await agent.execute("api_key=synthetic", self.owner)
            before = await api.wait(first.id, self.owner)
            self.assertEqual(before.status, RunStatus.COMPLETED)
            second = await agent.resume(first.session_id, "two", self.owner)
            followup = await api.wait(second.id, self.owner)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            self.assertEqual(api.get_run(first.id, self.owner), before)
            self.assertEqual(await api.wait(second.id, self.owner), followup)
            agent = api.get_agent("demo", self.owner)
            third = await agent.resume(first.session_id, "three", self.owner)
            self.assertEqual((await api.wait(third.id, self.owner)).output, "three")
            self.assertEqual(first.session_id, third.session_id)
            self.assertEqual(len({first.id, second.id, third.id}), 3)
            self.assertNotIn("mapping", repr(before))

    async def test_unfinished_work_is_never_replayed_or_left_pending(self):
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            first = await api.get_agent("demo", self.owner).execute("hello", self.owner)
            await api.wait(first.id, self.owner)
            running = store.create(first.session_id, "interrupted")
            store.start(running.id)
            store.observe(running.id, Event("message", "partial"))
            queued = store.create(first.session_id, "queued")
        for _ in range(2):
            with SQLiteRunStore(self.path) as store:
                api = self.framework(store)
                for initial, status in ((running, RunStatus.FAILED), (queued, RunStatus.CANCELLED)):
                    record = api.get_run(initial.id, self.owner)
                    self.assertEqual(record.status, status)
                    self.assertIn("中断", record.error)
                    self.assertEqual(record.events[-1].kind, status.lower())
                    self.assertEqual([e.kind for e in record.events].count(status.lower()), 1)
                    self.assertIsNone(record.output)
                self.assertIsNone(store.sessions.native_id(first.session_id))

    async def test_private_history_and_transient_sessions(self):
        with SQLiteRunStore(self.path) as store:
            self.assertEqual(self.path.stat().st_mode & 0o077, 0)
            api = self.framework(store)
            saved = await api.get_agent("demo", self.owner).execute("api_key=synthetic", self.owner)
            record = await api.wait(saved.id, self.owner)
            tools = [event for event in record.events if event.tool]
            self.assertEqual([(e.tool.name, e.text) for e in tools], [("read", ""), ("read", "")])
            ephemeral = self.framework(store, persist=False)
            run = await ephemeral.get_agent("demo", self.owner).execute("no-disk", self.owner)
            await ephemeral.wait(run.id, self.owner)
        contents = self.path.read_bytes()
        self.assertNotIn(b"raw-input", contents)
        self.assertNotIn(b"raw-result", contents)
        for text in ("synthetic", "private", "hidden", "no-disk", run.id, run.session_id):
            self.assertNotIn(text.encode(), contents)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            with self.assertRaises(PermissionError):
                api.get_run(run.id, self.owner)
            with self.assertRaises(PermissionError):
                await api.get_agent("demo", self.owner).resume(run.session_id, "test", self.owner)

    async def test_recheck_scope_revocation_and_pinned_configuration(self):
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            first = await api.get_agent("demo", self.owner).execute("one", self.owner)
            await api.wait(first.id, self.owner)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            agent = api.get_agent("demo", self.owner)
            for ctx in (
                CallContext("user", "alice", "elsewhere"),
                CallContext("user", "bob", "group"),
                self.owner,
            ):
                self.allowed = ctx != self.owner
                with self.assertRaises(PermissionError):
                    api.get_run(first.id, ctx)
                with self.assertRaises(PermissionError):
                    await agent.resume(first.session_id, "two", ctx)
            self.allowed = True
            for changed in (
                self.framework(store, version="2"),
                self.framework(store, model="other"),
            ):
                with self.assertRaises(ValueError):
                    await changed.get_agent("demo", self.owner).resume(
                        first.session_id, "two", self.owner
                    )

    def test_single_owner_and_single_writer(self):
        def probe():
            script = """
import sqlite3
import sys
from pathlib import Path
from agent_foundry.storage import SQLiteRunStore

try:
    with SQLiteRunStore(Path(sys.argv[1])):
        print("opened")
except sqlite3.OperationalError as exc:
    if exc.sqlite_errorcode != sqlite3.SQLITE_BUSY:
        raise
    print("busy")
"""
            return subprocess.run(
                [sys.executable, "-c", script, self.path],
                check=True,
                stdout=subprocess.PIPE,
                text=True,
                timeout=10,
            ).stdout.strip()

        with SQLiteRunStore(self.path):
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(probe(), "busy")
            with self.assertRaises(sqlite3.OperationalError) as error, SQLiteRunStore(self.path):
                self.fail("second writer opened")
            self.assertEqual(error.exception.sqlite_errorcode, sqlite3.SQLITE_BUSY)
            self.assertEqual(probe(), "busy")
        self.assertEqual(probe(), "opened")

    def test_rejects_shared_files_symlinks_and_directories(self):
        self.path.touch(mode=0o600)
        link = self.root / "link"
        link.symlink_to(self.path)
        for path in (link, self.root):
            with self.subTest(path=path), self.assertRaises(PermissionError), SQLiteRunStore(path):
                self.fail("non-regular history opened")
        self.path.chmod(0o640)
        with self.assertRaises(PermissionError), SQLiteRunStore(self.path):
            self.fail("shared history opened")

    def test_rejects_history_replaced_during_connect(self):
        connect = sqlite3.connect

        def replace_then_connect(*args, **kwargs):
            self.path.rename(self.root / "original")
            self.path.touch(mode=0o600)
            return connect(*args, **kwargs)

        with (
            patch("agent_foundry.storage.sqlite3.connect", replace_then_connect),
            self.assertRaises(PermissionError),
            SQLiteRunStore(self.path),
        ):
            self.fail("replaced history opened")
        self.assertEqual(self.path.stat().st_size, 0)

    async def test_failed_submission_releases_unpublished_session(self):
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            agent = api.get_agent("demo", self.owner)
            with patch("agent_foundry.factory.uuid4", return_value="unpublished"):
                with (
                    patch.object(store, "create", side_effect=StorageError("unavailable")),
                    self.assertRaises(StorageError),
                ):
                    await agent.execute("one", self.owner)
                self.assertIsNone(store.sessions.get("unpublished"))
                retry = await agent.execute("two", self.owner)
                self.assertEqual((await api.wait(retry.id, self.owner)).status, RunStatus.COMPLETED)

    async def test_persistent_write_failure_ends_wait_without_exposing_driver_errors(self):
        with SQLiteRunStore(self.path):
            pass
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TRIGGER fail_writes BEFORE INSERT ON events
                WHEN NEW.seq > 1
                BEGIN SELECT RAISE(ABORT, 'private storage error'); END;
            """)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            run = await api.get_agent("demo", self.owner).execute("test", self.owner)
            async with asyncio.timeout(1):
                with self.assertRaisesRegex(StorageError, "重启") as error:
                    await api.wait(run.id, self.owner)
                self.assertNotIn("private", str(error.exception))

    async def test_interrupted_transaction_cannot_publish_a_partial_completion(self):
        with SQLiteRunStore(self.path):
            pass
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TRIGGER interrupt_completion BEFORE INSERT ON events
                WHEN json_extract(NEW.event, '$.kind') = 'completed'
                BEGIN SELECT RAISE(ABORT, 'simulated interruption'); END;
            """)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            first = await api.get_agent("demo", self.owner).execute("hello", self.owner)
            async with asyncio.timeout(2):
                record = await api.wait(first.id, self.owner)
            self.assertEqual(record.status, RunStatus.FAILED)
            self.assertIsNone(record.output)
            self.assertIsNone(store.sessions.native_id(first.session_id))
        with SQLiteRunStore(self.path) as store:
            self.assertEqual(self.framework(store).get_run(first.id, self.owner), record)
            self.assertNotIn("completed", [event.kind for event in record.events])

    async def test_interrupted_followup_invalidates_native_history(self):
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            first = await api.get_agent("demo", self.owner).execute("hello", self.owner)
            await api.wait(first.id, self.owner)
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TRIGGER interrupt_followup BEFORE INSERT ON events
                WHEN json_extract(NEW.event, '$.kind') = 'completed'
                BEGIN SELECT RAISE(ABORT, 'simulated interruption'); END;
            """)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            agent = api.get_agent("demo", self.owner)
            followup = await agent.resume(first.session_id, "two", self.owner)
            record = await api.wait(followup.id, self.owner)
            self.assertEqual(record.status, RunStatus.FAILED)
            with self.assertRaisesRegex(ValueError, "原生会话"):
                await agent.resume(first.session_id, "retry", self.owner)
        with SQLiteRunStore(self.path) as store:
            self.assertIsNone(store.sessions.native_id(first.session_id))
            self.assertEqual(self.framework(store).get_run(followup.id, self.owner), record)

    async def test_failed_start_write_notifies_waiters_without_running_model(self):
        with SQLiteRunStore(self.path):
            pass
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("""
                CREATE TRIGGER interrupt_start BEFORE INSERT ON events
                WHEN json_extract(NEW.event, '$.kind') = 'started'
                BEGIN SELECT RAISE(ABORT, 'simulated interruption'); END;
            """)
        with SQLiteRunStore(self.path) as store:
            api = self.framework(store)
            run = await api.get_agent("demo", self.owner).execute("test", self.owner)
            async with asyncio.timeout(1):
                record = await api.wait(run.id, self.owner)
            self.assertEqual(record.status, RunStatus.CANCELLED)
            self.assertIsNone(record.started_at)
            self.assertIn("存储", record.error)
