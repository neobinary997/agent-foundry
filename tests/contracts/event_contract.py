import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

from agent_foundry.applications import Handler
from agent_foundry.framework.authorization import AgentAction, PrincipalKind
from agent_foundry.framework.interfaces.storage import Transaction
from agent_foundry.runtimes.simulated import SimulationPause, SimulationPlan
from tests.contracts.audit_contract import context
from tests.contracts.submission_contract import SubmissionFixture


class EventContract(SubmissionFixture):
    retain_native_history = True

    async def test_subscribers_replay_and_follow_the_same_committed_sequence(self) -> None:
        pause = SimulationPause()
        self.runtime.enqueue(
            SimulationPlan(
                chunks=("第一段", "第二段"), reply="结论", pause=pause, pause_after_events=1
            )
        )
        run = await self.entry.execute("材料", self.user)
        early = self.app.events(run.id, context("debug"))
        async with asyncio.timeout(2):
            try:
                pending = await anext(early)
                self.assertEqual((pending.sequence, pending.kind), (1, "PENDING"))
                await pause.reached.wait()
                late = self.app.events(run.id, context("debug"))
                before = [pending, await anext(early), await anext(early)]
                self.assertEqual([await anext(late) for _ in range(3)], before)
                self.assertEqual([event.kind for event in before], ["PENDING", "RUNNING", "DELTA"])
                self.assertEqual(before[-1].text, "第一段")
                left = asyncio.ensure_future(anext(early))
                right = asyncio.ensure_future(anext(late))
                await asyncio.sleep(0)
                self.assertFalse(left.done() or right.done())
            finally:
                pause.release.set()
            after = [await left, *[e async for e in early]]
            self.assertEqual([await right, *[e async for e in late]], after)
            self.assertEqual(
                [(e.sequence, e.kind, e.text) for e in after],
                [(4, "DELTA", "第二段"), (5, "COMPLETED", None)],
            )
            replay = [e async for e in self.app.events(run.id, self.user, after_sequence=3)]
            self.assertEqual(replay, after)
            self.assertEqual([m.body for m in self.snapshot().messages], ["材料", "结论"])

    async def test_split_sensitive_field_cannot_leak_via_replay(self) -> None:
        self.runtime.enqueue(SimulationPlan(chunks=("开始", "to", "ken=", "DEMO_", "VALUE")))
        run = await self.entry.execute("报告", self.user)
        await self.app.wait(run.id, self.user)
        events = [e async for e in self.app.events(run.id, self.user)]
        replayed = "".join(e.text or "" for e in events)
        self.assertTrue(replayed.startswith("开始"))
        self.assertNotIn("DEMO_", replayed)
        self.assertNotIn("VALUE", replayed)
        self.assertEqual(events, list(self.snapshot().events))

    async def test_other_owners_and_scopes_with_history_rights_are_denied_before_replay(
        self,
    ) -> None:
        run = await self.entry.execute("报告", self.user)
        await self.app.wait(run.id, self.user)
        for caller in (
            replace(context("debug"), principal_id="other"),
            replace(context("debug"), principal_kind=PrincipalKind.SERVICE),
            context("debug", "team-b"),
        ):
            self.app.grants.grant(
                context("grant.manage", caller.scope),
                self.draft.agent_id,
                caller.principal_kind,
                caller.principal_id,
                frozenset({AgentAction.DEBUG, AgentAction.READ_OWN_HISTORY}),
            )
            with self.assertRaises(PermissionError):
                await anext(self.app.events(run.id, caller))
            audit = self.app.storage.query_audit(
                context("audit.read", caller.scope), request_id=caller.request_id
            )
            self.assertEqual([(e.action, e.decision) for e in audit], [("run.events", "deny")])

    async def test_revoke_during_replay_blocks_the_next_fragment(self) -> None:
        run = await self.entry.execute("报告", self.user)
        await self.app.wait(run.id, self.user)
        reader = context("debug")
        stream = self.app.events(run.id, reader, after_sequence=2)
        self.assertEqual((await anext(stream)).text, "合成")
        self.app.grants.revoke(
            context("grant.manage"),
            self.draft.agent_id,
            self.user.principal_kind,
            self.user.principal_id,
        )
        with self.assertRaises(PermissionError):
            await anext(stream)
        audit = self.app.storage.query_audit(context("audit.read"), request_id=reader.request_id)
        self.assertEqual(audit[-1].reason_code, "permission_denied")

    async def test_fragment_commit_failure_rolls_back_and_ends_both_streams_once(self) -> None:
        transaction = self.app.storage.transaction

        @contextmanager
        def fail_second_fragment() -> Iterator[Transaction]:
            with transaction() as tx:
                before = tx.runs.list_events()
                yield tx
                after = tx.runs.list_events()
                if after != before and after[-1].text == "未提交":
                    raise OSError("片段提交失败")

        self.runtime.enqueue(SimulationPlan(chunks=("已提交", "未提交", "后续")))
        with patch.object(self.app.storage, "transaction", fail_second_fragment):
            run = await self.entry.execute("报告", self.user)
            events = [e async for e in self.app.events(run.id, self.user)]
        self.assertEqual(
            [(e.sequence, e.kind, e.text) for e in events],
            [
                (1, "PENDING", None),
                (2, "RUNNING", None),
                (3, "DELTA", "已提交"),
                (4, "FAILED", None),
            ],
        )
        self.assertEqual(events, [e async for e in self.app.events(run.id, self.user)])
        self.assertEqual((await self.app.wait(run.id, self.user)).error_code, "storage_failure")
        self.assertEqual([m.role for m in self.snapshot().messages], ["user"])

    async def test_cancelled_observer_does_not_cancel_another_or_the_run(self) -> None:
        pause = SimulationPause()
        self.runtime.enqueue(SimulationPlan(pause=pause))
        run = await self.entry.execute("报告", self.user)
        async with asyncio.timeout(2):
            try:
                await pause.reached.wait()
                one = self.app.events(run.id, self.user, after_sequence=2)
                two = self.app.events(run.id, self.user, after_sequence=2)
                cancelled = asyncio.ensure_future(anext(one))
                other = asyncio.ensure_future(anext(two))
                await asyncio.sleep(0)
                cancelled.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await cancelled
            finally:
                pause.release.set()
            self.assertEqual((await other).sequence, 3)
            self.assertEqual([e.kind async for e in two], ["DELTA", "COMPLETED"])
            self.assertEqual((await self.app.wait(run.id, self.user)).status, "COMPLETED")

    async def test_resume_has_independent_sequences_and_no_extra_messages(self) -> None:
        first = await self.entry.execute("首轮", self.user)
        await self.app.wait(first.id, self.user)
        follow = self.app.get_session_agent(first.session_id, self.user)
        self.runtime.enqueue(SimulationPlan(chunks=("跟进",), reply="追问结论"))
        second = await follow.resume(first.session_id, "追问", context("debug"))
        events = [e async for e in self.app.events(second.id, self.user)]
        self.assertEqual([e.sequence for e in events], [1, 2, 3, 4])
        self.assertEqual({e.run_id for e in events}, {second.id})
        self.assertEqual(events[2].text, "跟进")
        self.assertEqual(
            [m.body for m in self.snapshot().messages], ["首轮", "合成回复", "追问", "追问结论"]
        )
        self.assertEqual(
            [e async for e in self.app.events(second.id, self.user, after_sequence=4)], []
        )
        with self.assertRaises(ValueError):
            await anext(self.app.events(second.id, self.user, after_sequence=-1))

    async def test_revoke_while_waiting_stops_live_delivery(self) -> None:
        pause = SimulationPause()
        self.runtime.enqueue(SimulationPlan(pause=pause))
        run = await self.entry.execute("报告", self.user)
        async with asyncio.timeout(2):
            try:
                await pause.reached.wait()
                stream = self.app.events(run.id, context("debug"), after_sequence=2)
                pending = asyncio.ensure_future(anext(stream))
                await asyncio.sleep(0)
                self.assertFalse(pending.done())
                self.app.grants.revoke(
                    context("grant.manage"),
                    self.draft.agent_id,
                    self.user.principal_kind,
                    self.user.principal_id,
                )
            finally:
                pause.release.set()
            with self.assertRaises(PermissionError):
                await pending

    async def test_grant_must_survive_commit_of_each_replayed_event(self) -> None:
        run = await self.entry.execute("报告", self.user)
        await self.app.wait(run.id, self.user)
        stream = self.app.events(run.id, context("debug"), after_sequence=1)
        self.assertEqual((await anext(stream)).kind, "RUNNING")
        transaction = self.app.storage.transaction

        @contextmanager
        def revoke_during_read() -> Iterator[Transaction]:
            with transaction() as tx:
                with patch.object(tx.runs, "get_event", wraps=tx.runs.get_event) as read:
                    yield tx
                if read.called:
                    self.app.grants.revoke(
                        context("grant.manage"),
                        self.draft.agent_id,
                        self.user.principal_kind,
                        self.user.principal_id,
                    )

        with (
            patch.object(self.app.storage, "transaction", revoke_during_read),
            self.assertRaises(PermissionError),
        ):
            await anext(stream)

    async def test_custom_verification_does_not_publish_unchecked_text(self) -> None:
        self.app.handlers.register("report", Handler(str, lambda _: "摘要"))
        draft = self.app.save_draft(self.draft, {"application_revision": "report"}, self.user)
        self.runtime.enqueue(SimulationPlan(chunks=("内部材料",), reply="内部材料"))
        run = await self.app.get_draft_agent(draft, self.user).execute("报告", self.user)
        events = [e async for e in self.app.events(run.id, self.user)]
        self.assertEqual([e.text for e in events if e.kind == "DELTA"], [None])
        self.assertEqual((await self.app.wait(run.id, self.user)).reply, "摘要")
