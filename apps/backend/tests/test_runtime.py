import asyncio
import unittest
from datetime import UTC, datetime, timedelta

from opspilot.runtime import (
    Call,
    Decision,
    Limits,
    MemoryStore,
    Observation,
    Runtime,
    Task,
    Tool,
    ToolError,
    Verdict,
)
from pydantic import BaseModel, ConfigDict

now = datetime.now(UTC)
task = Task(
    diagnosis_id="d",
    service="orders",
    objective="investigate",
    start=now - timedelta(minutes=1),
    end=now,
)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    key: int


def call(id, key=1):
    return Call(id=id, name="query", arguments={"key": key})


def policy(ctx, results):
    return Verdict(progress=True, pending_checks=("latency",))


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.contexts = []
        self.executed = []
        self.rounds = [(call("a"), call("bad", "1")), ()]

    async def model(self, ctx, max_tokens):
        self.contexts.append(ctx)
        return Decision(calls=self.rounds.pop(0), input_tokens=5, output_tokens=3)

    async def query(self, args):
        self.executed.append(args.key)
        return Observation(summary="ok", evidence_refs=(f"E{args.key}",))

    def runtime(self, **kw):
        return Runtime(self.model, {"query": Tool(Query, self.query)}, policy, **kw)

    async def test_model_observes_validated_results(self):
        state = await self.runtime().run(task)
        self.assertEqual(state.stop_reason, "model_finished")
        self.assertEqual(self.executed, [1])
        self.assertEqual(
            [(r.id, r.status) for r in self.contexts[1].results],
            [("a", "success"), ("bad", "invalid_argument")],
        )
        self.assertEqual(state.evidence_refs, ["E1"])

    async def test_parallel_order_cache_and_clipped_context(self):
        ready = asyncio.Event()

        async def parallel(args):
            if args.key == 1:
                await asyncio.wait_for(ready.wait(), 1)
            else:
                ready.set()
            return await self.query(args)

        self.rounds = [(call("a"), call("b", 2), call("c")), (call("d"),), ()]
        state = await Runtime(
            self.model, {"query": Tool(Query, parallel)}, policy, limits=Limits(context_chars=1)
        ).run(task)
        self.assertEqual(self.executed, [2, 1])
        self.assertEqual([e.call_id for e in state.events if e.cached], ["c", "d"])
        self.assertEqual([r.id for r in state.history], list("abcd"))
        ctx = self.contexts[-1]
        self.assertEqual(ctx.results[-1].observation.summary, "o")
        self.assertEqual(set(ctx.evidence_refs), {"E1", "E2"})
        self.assertEqual(ctx.pending_checks, ("latency",))
        self.assertEqual(ctx.remaining_calls, 6)
        self.assertEqual(ctx.remaining_tokens, 15984)

    async def test_no_progress_and_sufficient(self):
        for verdict, reason, rounds in [
            (Verdict(progress=False), "no_progress", 2),
            (Verdict(progress=True, sufficient=True), "evidence_sufficient", 1),
        ]:
            self.rounds = [(call("a"),), (call("b"),)]
            state = await Runtime(
                self.model, {"query": Tool(Query, self.query)}, lambda *_, v=verdict: v
            ).run(task)
            self.assertEqual((state.stop_reason, state.round), (reason, rounds))

    async def test_budgets(self):
        for limits, expected in [(Limits(calls=1), [1]), (Limits(tokens=7), [])]:
            self.executed.clear()
            self.rounds = [(call("a"), call("b", 2))]
            state = await self.runtime(limits=limits).run(task)
            self.assertEqual(state.stop_reason, "budget_exhausted")
            self.assertEqual(self.executed, expected)

    async def test_retry_charged_failure_isolated(self):
        async def flaky(args):
            if args.key == 1:
                await asyncio.sleep(1)
            if args.key == 2:
                raise ToolError()
            return await self.query(args)

        self.rounds = [(call("a"), call("b", 2), call("c", 3)), ()]
        state = await Runtime(
            self.model, {"query": Tool(Query, flaky)}, policy, limits=Limits(tool_timeout=0.01)
        ).run(task)
        self.assertEqual([r.status for r in state.history], ["timeout", "error", "success"])
        self.assertEqual(state.calls_used, 4)

    async def test_cancel_is_terminal(self):
        started = asyncio.Event()

        async def slow(args):
            started.set()
            await asyncio.sleep(1)

        runtime = Runtime(self.model, {"query": Tool(Query, slow)}, policy)
        running = asyncio.create_task(runtime.run(task))
        await asyncio.wait_for(started.wait(), 1)
        running.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await running
        self.assertEqual((await runtime.run(task)).stop_reason, "cancelled")
        self.assertEqual(len(self.contexts), 1)

    async def test_committed_sibling_is_not_repeated_after_crash(self):
        class CrashStore(MemoryStore):
            crash = True

            async def save(self, state):
                await super().save(state)
                if self.crash and "a" in state.results:
                    self.crash = False
                    self.deadline = state.deadline
                    raise RuntimeError("worker lost")

        store = CrashStore()

        async def partial(args):
            if args.key == 2:
                await asyncio.sleep(1)
            return await self.query(args)

        self.rounds = [(call("a"), call("b", 2)), ()]
        with self.assertRaises(ExceptionGroup) as errors:
            await Runtime(self.model, {"query": Tool(Query, partial)}, policy, store=store).run(
                task
            )
        self.assertIsInstance(errors.exception.exceptions[0], RuntimeError)
        state = await self.runtime(store=store).run(task)
        self.assertEqual(self.executed, [1, 2])
        self.assertEqual(state.calls_used, 3)
        self.assertEqual(state.tokens_used, 16)
        self.assertEqual(state.deadline, store.deadline)
        self.assertEqual(state.stop_reason, "model_finished")

    async def test_time_limits(self):
        async def pending(ctx, limit):
            await asyncio.sleep(1)

        for limits, reason in [
            (Limits(seconds=0.01), "budget_exhausted"),
            (Limits(deadline_seconds=0.01), "deadline_exceeded"),
        ]:
            state = await Runtime(pending, {}, policy, limits=limits).run(task)
            self.assertEqual(state.stop_reason, reason)

    async def test_duplicate_timeouts_share_one_retry_across_rounds(self):
        async def unavailable(args):
            self.executed.append(args.key)
            raise TimeoutError

        self.rounds = [(call("a"), call("b")), (call("c"),), ()]
        state = await Runtime(self.model, {"query": Tool(Query, unavailable)}, policy).run(task)
        self.assertEqual(self.executed, [1, 1])
        self.assertEqual([r.status for r in state.history], ["timeout"] * 3)

    async def test_exact_token_limit_blocks_dispatch(self):
        state = await self.runtime(limits=Limits(tokens=8)).run(task)
        self.assertEqual(state.stop_reason, "budget_exhausted")
        self.assertEqual(self.executed, [])

    async def test_interrupted_model_cannot_reuse_unsettled_tokens(self):
        async def interrupted(ctx, limit):
            raise RuntimeError("worker lost")

        store = MemoryStore()
        with self.assertRaises(RuntimeError):
            await Runtime(interrupted, {}, policy, store=store).run(task)
        await asyncio.sleep(0.01)
        recovered = await self.runtime(store=store).run(task)
        self.assertEqual(recovered.stop_reason, "budget_exhausted")
        self.assertGreaterEqual(recovered.elapsed, 0.01)
        self.assertFalse(self.contexts)

    async def test_unregistered_tool_does_not_consume_calls(self):
        self.rounds = [(Call(id="x", name="shell", arguments={}),), ()]
        state = await self.runtime().run(task)
        self.assertEqual(state.history[0].status, "denied")
        self.assertEqual(state.calls_used, 0)

    async def test_transient_error_succeeds_on_second_attempt(self):
        async def flaky(args):
            if not self.executed:
                self.executed.append(args.key)
                raise ConnectionError()
            return await self.query(args)

        self.rounds = [(call("one"),), ()]
        state = await Runtime(self.model, {"query": Tool(Query, flaky)}, policy).run(task)
        self.assertEqual(state.calls_used, 2)
        self.assertEqual(state.history[0].status, "success")
        self.assertEqual([e.status for e in state.events if e.kind == "tool"], ["error", "success"])
