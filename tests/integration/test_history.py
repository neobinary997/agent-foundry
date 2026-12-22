import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.audit import AuditEvent
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.execution.submission import RunHandle
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.framework.interfaces.submission import RunEvent
from agent_foundry.framework.sessions import HistoryService
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, WEB_TESTER, configure_agent, login


class HistoryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.app = start(
            StorageBackend.MEMORY,
            identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
            retain_messages=True,
            retain_native_history=True,
        )
        self.addCleanup(self.app.close)
        self.draft = configure_agent(self.app, "simulated", CONFIG)
        self.entry = self.app.get_draft_agent(self.draft, login(self.app, "tester"))
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.engine = engine

    async def test_two_turns_page_by_message_sequence_and_audit_each_page(self) -> None:
        app = self.app
        self.engine.enqueue(SimulationPlan(chunks=("20", "件"), reply="20 件"))
        self.engine.enqueue(SimulationPlan(chunks=("8", "件"), reply="8 件"))
        first = await self.entry.execute(
            "一组 12 件，二组 8 件。合计多少？", login(app, WEB_TESTER)
        )
        await app.wait(first.id, login(app, "tester"))
        follow = app.get_session_agent(first.session_id, login(app, "tester"))
        second = await follow.resume(first.session_id, "二组多少？", login(app, "tester"))
        await app.wait(second.id, login(app, "tester"))

        reader = login(app, FEISHU_TESTER)
        page = app.history.list_messages(first.session_id, reader, limit=3)
        self.assertEqual([m.sequence for m in page], [1, 2, 3])
        tail = app.history.list_messages(
            first.session_id, login(app, "tester"), after_sequence=page[-1].sequence, limit=3
        )
        self.assertEqual(
            [(m.sequence, m.role, m.run_id, m.body) for m in page + tail],
            [
                (1, "user", first.id, "一组 12 件，二组 8 件。合计多少？"),
                (2, "assistant", first.id, "20 件"),
                (3, "user", second.id, "二组多少？"),
                (4, "assistant", second.id, "8 件"),
            ],
        )
        self.assertEqual(
            app.history.list_messages(first.session_id, login(app, "tester"), after_sequence=4), ()
        )
        logs = app.storage.query_audit(login(app, "auditor"), request_id=reader.request_id)
        self.assertEqual(
            [(e.action, e.session_id, e.decision, e.result) for e in logs],
            [
                ("session.messages", first.session_id, "allow", None),
                ("session.messages", first.session_id, None, "success"),
            ],
        )
        self.assertNotIn("二组", repr(logs))
        with self.assertRaises(PermissionError):
            app.storage.query_audit(login(app, "tester"))

    async def test_event_pages_are_scoped_to_each_run_and_match_committed_replay(self) -> None:
        app = self.app
        first = await self.entry.execute("首问", login(app, WEB_TESTER))
        await app.wait(first.id, login(app, "tester"))
        follow = app.get_session_agent(first.session_id, login(app, "tester"))
        self.engine.enqueue(SimulationPlan(chunks=("一", "二", "三"), reply="合成结果"))
        second = await follow.resume(first.session_id, "追问", login(app, "tester"))
        await app.wait(second.id, login(app, "tester"))
        for handle in (first, second):
            expected = [e async for e in app.events(handle.id, login(app, "tester"))]
            actual: list[RunEvent] = []
            sequence = 0
            while page := app.history.list_events(
                handle.id, login(app, FEISHU_TESTER), after_sequence=sequence, limit=2
            ):
                self.assertGreater(page[0].sequence, sequence)
                self.assertLessEqual(len(page), 2)
                actual.extend(page)
                sequence = page[-1].sequence
            self.assertEqual(actual, expected)
            self.assertEqual({e.run_id for e in actual}, {handle.id})

    async def test_session_pages_keep_activity_order_when_an_older_session_is_resumed(self) -> None:
        app = self.app
        handles: list[RunHandle] = []
        for message in ("一", "二", "三"):
            handle = await self.entry.execute(message, login(app, "tester"))
            await app.wait(handle.id, login(app, "tester"))
            handles.append(handle)
        oldest, middle, newest = handles
        first = app.history.list_sessions(login(app, "tester"), limit=1)
        self.assertEqual([s.session_id for s in first.sessions], [newest.session_id])
        self.assertIsNotNone(first.next_cursor)

        follow = app.get_session_agent(oldest.session_id, login(app, "tester"))
        resumed = await follow.resume(oldest.session_id, "追问", login(app, "tester"))
        await app.wait(resumed.id, login(app, "tester"))
        remaining = app.history.list_sessions(
            login(app, "tester"), cursor=first.next_cursor, limit=2
        )
        self.assertEqual(
            [s.session_id for s in remaining.sessions], [middle.session_id, oldest.session_id]
        )
        self.assertIsNone(remaining.next_cursor)
        admin = login(app, "admin")
        latest = app.history.list_sessions(admin, principal_id="tester")
        logs = app.storage.query_audit(login(app, "auditor"), request_id=admin.request_id)
        self.assertEqual(
            [(e.principal_id, e.target_id) for e in logs],
            [("admin", "sessions:tester"), ("admin", "sessions:tester")],
        )
        self.assertEqual(
            [s.session_id for s in latest.sessions],
            [oldest.session_id, newest.session_id, middle.session_id],
        )
        self.assertEqual({s.principal_id for s in latest.sessions}, {"tester"})

    async def test_history_permission_is_per_agent_and_checked_on_every_page(self) -> None:
        app = self.app
        owner = login(app, "tester")
        first = await self.entry.execute("仍可读", owner)
        await app.wait(first.id, owner)
        other = configure_agent(app, "simulated", CONFIG)
        hidden = await app.get_draft_agent(other, owner).execute("撤权", owner)
        await app.wait(hidden.id, owner)
        self.assertEqual(len(app.history.list_messages(hidden.session_id, owner, limit=1)), 1)
        app.grants.revoke(
            login(app, "admin"), other.agent_id, owner.principal_kind, owner.principal_id
        )
        self.assertEqual(
            [s.session_id for s in app.history.list_sessions(owner, limit=1).sessions],
            [first.session_id],
        )
        app.grants.grant(
            login(app, "admin"),
            other.agent_id,
            owner.principal_kind,
            owner.principal_id,
            frozenset({AgentAction.DEBUG}),
        )
        with self.assertRaises(PermissionError):
            app.history.list_messages(hidden.session_id, owner, after_sequence=1)
        with self.assertRaises(PermissionError):
            app.history.list_events(hidden.id, owner)
        self.assertEqual(len(app.history.list_sessions(owner).sessions), 1)
        app.grants.revoke(
            login(app, "admin"), other.agent_id, owner.principal_kind, owner.principal_id
        )
        app.grants.grant(
            login(app, "admin"),
            other.agent_id,
            owner.principal_kind,
            owner.principal_id,
            frozenset({AgentAction.READ_OWN_HISTORY}),
        )
        self.assertEqual(app.history.list_messages(hidden.session_id, owner)[0].body, "撤权")
        self.assertEqual(app.history.list_events(hidden.id, owner)[-1].kind, "COMPLETED")
        self.assertEqual(len(app.history.list_sessions(owner).sessions), 2)

    async def test_sensitive_policy_refuses_memory_instead_of_downgrading_audit(self) -> None:
        app = self.app
        handle = await self.entry.execute("敏感标记", login(app, "tester"))
        await app.wait(handle.id, login(app, "tester"))
        history = HistoryService(app.storage, require_persistent_audit=True)
        with self.assertLogs("agent_foundry.framework", level="ERROR") as alerts:
            with self.assertRaises(PermissionError):
                history.list_messages(handle.session_id, login(app, "tester"))
            with self.assertRaises(PermissionError):
                history.list_events(handle.id, login(app, "tester"))
            with self.assertRaises(PermissionError):
                history.list_sessions(login(app, "tester"))
        self.assertEqual(len(alerts.output), 3)
        self.assertNotIn("敏感标记", repr(alerts.output))

    async def test_granted_employee_and_auditor_cannot_read_another_employees_history(self) -> None:
        app = self.app
        own = await self.entry.execute("甲", login(app, "tester"))
        await app.wait(own.id, login(app, "tester"))
        user = login(app, "user")
        app.grants.grant(
            login(app, "admin"),
            self.draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
        )
        other = await app.get_draft_agent(self.draft, user).execute("乙", user)
        await app.wait(other.id, user)
        self.assertEqual(app.history.list_messages(other.session_id, user)[0].body, "乙")
        for account, visible in (("user", [other.session_id]), ("auditor", [])):
            page = app.history.list_sessions(login(app, account))
            self.assertEqual([s.session_id for s in page.sessions], visible)
            with self.assertRaises(PermissionError):
                app.history.list_sessions(login(app, account), principal_id="tester")
            caller = login(app, account)
            with self.assertRaises(PermissionError):
                app.history.list_messages(own.session_id, caller)
            with self.assertRaises(PermissionError):
                app.history.list_events(own.id, login(app, account))
            audit = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
            self.assertEqual(
                [(e.decision, e.reason_code) for e in audit], [("deny", "permission_denied")]
            )
        admin = login(app, "admin")
        self.assertEqual(app.history.list_messages(own.session_id, admin)[0].body, "甲")
        self.assertEqual(app.history.list_events(own.id, admin)[-1].kind, "COMPLETED")
        records = app.storage.query_audit(login(app, "auditor"), request_id=admin.request_id)
        self.assertEqual({e.principal_id for e in records}, {"admin"})
        self.assertEqual([e.run_id for e in records if e.action == "run.history"], [own.id, own.id])

    async def test_persistent_decision_failure_blocks_readable_messages(self) -> None:
        path = Path(self.enterContext(TemporaryDirectory())) / "history.sqlite"
        app = start(
            StorageBackend.SQLITE,
            sqlite_path=path,
            identity_source=MockIdentitySource(),
            require_persistent_audit=True,
            retain_messages=True,
        )
        self.addCleanup(app.close)
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, login(app, "tester"))
        handle = await entry.execute("合成历史", login(app, "tester"))
        await app.wait(handle.id, login(app, "tester"))
        transaction = app.storage.transaction
        caller = login(app, "admin")

        @contextmanager
        def fail_decision_commit() -> Iterator[Transaction]:
            with transaction() as tx:
                with patch.object(tx.audit, "append", wraps=tx.audit.append) as append:
                    yield tx
                if append.called:
                    event: AuditEvent = append.call_args.args[0]
                    if event.request_id == caller.request_id and event.decision == "allow":
                        raise OSError("审计提交故障")

        with patch.object(app.storage, "transaction", fail_decision_commit):
            page = app.history.list_messages(handle.session_id, login(app, "admin"))
            self.assertEqual(page[0].body, "合成历史")
            with (
                self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
                self.assertRaisesRegex(OSError, "审计提交故障"),
            ):
                app.history.list_messages(handle.session_id, caller)
        logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual(
            [(e.result, e.reason_code) for e in logs], [("failure", "storage_failure")]
        )

    async def test_revocation_during_result_commit_discards_the_message_page(self) -> None:
        app = self.app
        handle = await self.entry.execute("不可交付", login(app, "tester"))
        await app.wait(handle.id, login(app, "tester"))
        caller = login(app, "tester")
        transaction = app.storage.transaction

        @contextmanager
        def revoke_on_success() -> Iterator[Transaction]:
            with transaction() as tx:
                append = tx.audit.append

                def intercept(event: AuditEvent) -> None:
                    append(event)
                    if event.action == "session.messages" and event.result == "success":
                        app.grants.revoke(
                            login(app, "admin"),
                            self.draft.agent_id,
                            caller.principal_kind,
                            caller.principal_id,
                        )

                with patch.object(tx.audit, "append", intercept):
                    yield tx

        with (
            patch.object(app.storage, "transaction", revoke_on_success),
            self.assertRaises(PermissionError),
        ):
            app.history.list_messages(handle.session_id, caller)
        logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual(
            [(e.decision, e.result, e.reason_code) for e in logs],
            [("allow", None, None), (None, "failure", "permission_denied")],
        )

    async def test_failed_decision_prevents_reading_any_body(self) -> None:
        app = self.app
        handle = await self.entry.execute("不可交付", login(app, "tester"))
        await app.wait(handle.id, login(app, "tester"))
        transaction = app.storage.transaction
        reads: list[bool] = []

        @contextmanager
        def reject_decision() -> Iterator[Transaction]:
            with transaction() as tx:
                with (
                    patch.object(tx.audit, "append", wraps=tx.audit.append) as append,
                    patch.object(
                        tx.sessions, "message_page", wraps=tx.sessions.message_page
                    ) as messages,
                    patch.object(tx.runs, "event_page", wraps=tx.runs.event_page) as events,
                ):
                    yield tx
                reads.append(messages.called or events.called)
                if append.called and append.call_args.args[0].decision == "allow":
                    raise OSError("审计提交故障")

        with (
            patch.object(app.storage, "transaction", reject_decision),
            self.assertLogs("agent_foundry.framework.audit", level="ERROR"),
        ):
            with self.assertRaises(OSError):
                app.history.list_messages(handle.session_id, login(app, "tester"))
            with self.assertRaises(OSError):
                app.history.list_events(handle.id, login(app, "tester"))
        self.assertFalse(any(reads))

    async def test_unretained_content_is_not_recovered_from_event_or_message_pages(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        user = login(app, "tester")
        draft = configure_agent(app, "simulated", CONFIG)
        handle = await app.get_draft_agent(draft, user).execute("不留正文", user)
        await app.wait(handle.id, user)
        self.assertEqual(app.history.list_messages(handle.session_id, user), ())
        events = app.history.list_events(handle.id, user)
        self.assertEqual(
            [e.kind for e in events], ["PENDING", "RUNNING", "DELTA", "DELTA", "COMPLETED"]
        )
        self.assertTrue(all(e.text is None for e in events))

    async def test_result_commit_failure_alerts_and_withholds_the_message_page(self) -> None:
        app = self.app
        handle = await self.entry.execute("仅合成内容", login(app, "tester"))
        await app.wait(handle.id, login(app, "tester"))
        caller = login(app, "tester")
        transaction = app.storage.transaction

        @contextmanager
        def fail_result_commit() -> Iterator[Transaction]:
            with transaction() as tx:
                with patch.object(tx.audit, "append", wraps=tx.audit.append) as append:
                    yield tx
                if append.called and append.call_args.args[0].result == "success":
                    raise OSError("结果审计提交故障")

        with (
            patch.object(app.storage, "transaction", fail_result_commit),
            self.assertLogs("agent_foundry.framework", level="ERROR") as alerts,
            self.assertRaisesRegex(OSError, "结果审计提交故障"),
        ):
            app.history.list_messages(handle.session_id, caller)
        self.assertNotIn("仅合成内容", repr(alerts.output))
        logs = app.storage.query_audit(login(app, "auditor"), request_id=caller.request_id)
        self.assertEqual(
            [(e.decision, e.result) for e in logs], [("allow", None), (None, "failure")]
        )
