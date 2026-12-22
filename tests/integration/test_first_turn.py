import asyncio
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

from agent_foundry.applications import Handler
from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.authorization import AgentAction, PrincipalKind
from agent_foundry.framework.interfaces.runtime import NativeHistoryUnavailable, Request
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPause, SimulationPlan
from tests.contracts.audit_contract import context
from tests.contracts.provider_contract import CONFIG
from tests.contracts.submission_contract import configure
from tests.mock_accounts import configure_agent, login


class FirstTurnTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_start_and_pinned_verification_before_delivery(self) -> None:
        app = start(
            StorageBackend.MEMORY, identity_source=MockIdentitySource(), retain_messages=True
        )
        self.addCleanup(app.close)
        user = login(app, "tester")
        app.handlers.register("report", Handler(str, lambda text: f"已核验 {text}"))
        draft = app.save_draft(
            configure_agent(app, "simulated", CONFIG),
            {"application_revision": "report"},
            login(app, "developer"),
        )
        entry = app.get_draft_agent(draft, user)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        pause = SimulationPause()
        engine.enqueue(SimulationPlan(reply="结论", pause=pause, pause_after_events=1))
        first = await entry.execute("材料", user)
        self.assertEqual(app.get_run(first.id, user).status, "PENDING")
        app.save_draft(draft, {"application_revision": "generic-v1"}, login(app, "developer"))
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            self.assertEqual(app.get_run(first.id, user).status, "RUNNING")
            with app.storage.transaction() as tx:
                self.assertEqual(
                    [e.kind for e in tx.runs.list_events()], ["PENDING", "RUNNING", "DELTA"]
                )
                self.assertEqual(len(tx.sessions.list_messages()), 1)
        finally:
            pause.release.set()
        result = await asyncio.wait_for(app.wait(first.id, user), timeout=1)
        self.assertEqual(result, app.get_run(first.id, user))
        self.assertEqual((result.status, result.reply), ("COMPLETED", "已核验 结论"))
        self.assertIsNotNone(result.started_at)
        self.assertIsNotNone(result.ended_at)
        with app.storage.transaction() as tx:
            self.assertEqual(
                [(m.sequence, m.role, m.body) for m in tx.sessions.list_messages()],
                [(1, "user", "材料"), (2, "assistant", "已核验 结论")],
            )
            self.assertEqual(
                [(e.sequence, e.kind) for e in tx.runs.list_events()],
                [(1, "PENDING"), (2, "RUNNING"), (3, "DELTA"), (4, "DELTA"), (5, "COMPLETED")],
            )
            self.assertIsNone(tx.sessions.list_sessions()[0].active_run_id)

    async def test_capacity_counts_pending_only_and_wait_cancellation_is_local(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource(), pending_capacity=1)
        self.addCleanup(app.close)
        user = login(app, "tester")
        entry = app.get_draft_agent(configure_agent(app, "simulated", CONFIG), user)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        pause = SimulationPause()
        engine.enqueue(SimulationPlan(pause=pause))
        first = await entry.execute("材料一", user)
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            waiting = asyncio.create_task(app.wait(first.id, user))
            second = await entry.execute("材料二", user)
            await asyncio.sleep(0)
            self.assertEqual(app.get_run(second.id, user).status, "PENDING")
            with self.assertRaisesRegex(RuntimeError, "容量"):
                await entry.execute("材料三", user)
            waiting.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiting
        finally:
            pause.release.set()
        self.assertEqual((await app.wait(first.id, user)).status, "COMPLETED")
        self.assertEqual((await app.wait(second.id, user)).status, "COMPLETED")
        third = await entry.execute("材料三", user)
        self.assertEqual((await app.wait(third.id, user)).status, "COMPLETED")

    async def test_engine_and_verification_errors_are_single_sanitized_failures(self) -> None:
        app = start(
            StorageBackend.MEMORY, identity_source=MockIdentitySource(), retain_messages=True
        )
        self.addCleanup(app.close)
        user = login(app, "tester")

        def reject(reply: str) -> str:
            raise ValueError(reply)

        app.handlers.register("reject", Handler(str, reject))
        draft = app.save_draft(
            configure_agent(app, "simulated", CONFIG),
            {"application_revision": "reject"},
            login(app, "developer"),
        )
        entry = app.get_draft_agent(draft, user)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        engine.enqueue(SimulationPlan(failure="敏感信息"))
        engine.enqueue(SimulationPlan(reply="敏感信息"))
        for reason in ("engine_failure", "verification_failure"):
            with self.subTest(reason=reason):
                first = await entry.execute("材料", user)
                result = await app.wait(first.id, user)
                self.assertEqual(result, app.get_run(first.id, user))
                self.assertEqual(
                    (result.status, result.error_code, result.reply), ("FAILED", reason, None)
                )
                with app.storage.transaction() as tx:
                    self.assertEqual(
                        [e.kind for e in tx.runs.list_events() if e.run_id == first.id],
                        ["PENDING", "RUNNING", "DELTA", "DELTA", "FAILED"],
                    )
                    self.assertFalse(
                        [m for m in tx.sessions.list_messages() if m.role == "assistant"]
                    )
                    self.assertNotIn("敏感信息", repr((tx.runs.list_runs(), tx.runs.list_events())))
                logs = app.storage.query_audit(login(app, "auditor"))
                self.assertNotIn("敏感信息", repr(logs))
                self.assertEqual(
                    [e.reason_code for e in logs if e.run_id == first.id and e.result == "failure"],
                    [reason],
                )

    async def test_run_requires_current_owner_kind_scope_and_debug_grant(self) -> None:
        app = start(StorageBackend.MEMORY, retain_messages=True)
        self.addCleanup(app.close)
        user = context("debug")
        draft = configure(app)
        entry = app.get_draft_agent(draft, user)
        first = await entry.execute("材料", user)
        for caller in (
            replace(user, principal_id="other"),
            replace(user, principal_kind=PrincipalKind.SERVICE),
            context("debug", "team-b"),
        ):
            app.grants.grant(
                context("grant.manage", caller.scope),
                draft.agent_id,
                caller.principal_kind,
                caller.principal_id,
                frozenset({AgentAction.DEBUG}),
            )
            caller = replace(caller, request_id=context("debug").request_id)
            with self.assertRaises(PermissionError):
                app.get_run(first.id, caller)
            with self.assertRaises(PermissionError):
                await app.wait(first.id, caller)
            audit = app.storage.query_audit(
                context("audit.read", caller.scope), request_id=caller.request_id
            )
            self.assertEqual(
                [(e.action, e.decision) for e in audit], [("run.get", "deny"), ("run.wait", "deny")]
            )
        result = await app.wait(first.id, user)
        self.assertEqual(result.reply, "合成回复")
        self.assertEqual(result, app.get_run(first.id, user))
        app.grants.revoke(
            context("grant.manage"), draft.agent_id, user.principal_kind, user.principal_id
        )
        with self.assertRaises(PermissionError):
            app.get_run(first.id, user)
        with self.assertRaises(PermissionError):
            await app.wait(first.id, user)

    async def test_revocation_after_start_commit_blocks_engine(self) -> None:
        app = start(StorageBackend.MEMORY, identity_source=MockIdentitySource())
        self.addCleanup(app.close)
        user = login(app, "tester")
        draft = configure_agent(app, "simulated", CONFIG)
        entry = app.get_draft_agent(draft, user)
        transaction = app.storage.transaction
        revoked = asyncio.Event()

        @contextmanager
        def revoke_after_start() -> Iterator[Transaction]:
            with transaction() as tx:
                before = tx.runs.list_events()
                yield tx
                after = tx.runs.list_events()
            if before != after and after[-1].kind == "RUNNING":
                app.grants.revoke(
                    login(app, "admin"), draft.agent_id, user.principal_kind, user.principal_id
                )
                revoked.set()

        with patch.object(app.storage, "transaction", revoke_after_start):
            first = await entry.execute("材料", user)
            await asyncio.wait_for(revoked.wait(), timeout=1)
        engine = app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        self.assertEqual(engine.call_count, 0)
        with app.storage.transaction() as tx:
            self.assertEqual(
                [e.kind for e in tx.runs.list_events()], ["PENDING", "RUNNING", "FAILED"]
            )
        logs = app.storage.query_audit(login(app, "auditor"))
        self.assertTrue(any(e.run_id == first.id and e.decision == "deny" for e in logs))
        app.grants.grant(
            login(app, "admin"),
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.READ_OWN_HISTORY}),
        )
        self.assertEqual((await app.wait(first.id, user)).error_code, "permission_denied")

    async def test_native_history_is_independent_and_only_recovery_gets_mapping(self) -> None:
        for messages in (False, True):
            for history in (False, True):
                with self.subTest(messages=messages, history=history):
                    app = start(
                        StorageBackend.MEMORY,
                        identity_source=MockIdentitySource(),
                        retain_messages=messages,
                        retain_native_history=history,
                    )
                    self.addCleanup(app.close)
                    user = login(app, "tester")
                    requests: list[Request] = []
                    engine = SimulatedRuntime(observe_request=requests.append)
                    app.runtimes.register("report", engine)
                    draft = configure_agent(app, "report", CONFIG)
                    entry = app.get_draft_agent(draft, login(app, "tester"))
                    engine.enqueue(SimulationPlan(reply="合成结论\ntoken=DEMO_VALUE"))
                    first = await entry.execute("合成材料", user)
                    result = await app.wait(first.id, login(app, "tester"))
                    self.assertEqual(result.status, "COMPLETED")
                    (request,) = requests
                    self.assertEqual(request.retain_native_history, history)
                    self.assertEqual(result.reply, "合成结论\n[已脱敏]" if messages else None)
                    with app.storage.transaction() as tx:
                        mapping = tx.sessions.get_recovery_mapping(first.session_id)
                        self.assertEqual(len(tx.sessions.list_messages()), 2 if messages else 0)
                        public = (
                            tx.sessions.list_sessions(),
                            tx.runs.list_runs(),
                            tx.runs.list_events(),
                            tx.sessions.list_messages(),
                            result,
                            app.get_run(first.id, login(app, "tester")),
                            first,
                        )
                    stream = [e async for e in app.events(first.id, login(app, "tester"))]
                    self.assertEqual(
                        [event.text for event in stream if event.kind == "DELTA"],
                        ["合成", "回复"] if messages else [None, None],
                    )
                    audit = app.storage.query_audit(
                        login(app, "auditor"), request_id=user.request_id
                    )
                    self.assertEqual(
                        {e.action for e in audit if e.run_id == first.id and e.result == "success"},
                        {"run.submit", "run.execute"},
                    )
                    self.assertNotIn("DEMO_VALUE", repr((public, audit)))
                    if not messages:
                        self.assertNotIn("合成结论", repr((public, audit)))
                        self.assertNotIn("合成材料", repr((public, audit)))
                    if not history:
                        self.assertIsNone(mapping)
                        with self.assertRaises(NativeHistoryUnavailable):
                            app.get_session_agent(first.session_id, login(app, "tester"))
                        continue
                    assert mapping is not None
                    self.assertEqual(mapping.engine, "report")
                    native = mapping.native_session_id
                    self.assertTrue(await engine.has_native_history(first.session_id, native))
                    self.assertFalse(
                        await engine.for_turn().has_native_history(first.session_id, native)
                    )
                    self.assertFalse(await engine.has_native_history("another", native))
                    self.assertNotIn(
                        native,
                        repr((public, mapping, app.storage.query_audit(login(app, "auditor")))),
                    )
