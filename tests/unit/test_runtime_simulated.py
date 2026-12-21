import asyncio
import unittest
from dataclasses import replace

from agent_foundry.framework.interfaces.runtime import Event, Request, RuntimeFailure
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPause, SimulationPlan
from tests.contracts.runtime_contract import report_request


class SimulatedRuntimeTest(unittest.IsolatedAsyncioTestCase):
    async def test_observes_configuration_and_can_remove_native_history(self) -> None:
        observed_revisions: list[tuple[str, str, str, str]] = []

        def observe(request: Request) -> None:
            observed_revisions.append(
                (
                    request.agent_revision,
                    request.application_revision,
                    request.provider_revision,
                    request.configuration_fingerprint,
                )
            )

        async def emit(event: Event) -> None:
            pass

        runtime = SimulatedRuntime(observe_request=observe)
        request = report_request(retain_native_history=True)
        result = await runtime.execute(request, emit)
        native_session_id = result.native_session_id
        assert native_session_id is not None
        self.assertTrue(await runtime.has_native_history(request.session_id, native_session_id))
        self.assertEqual(observed_revisions, [("draft-1", "report-v1", "provider-1", "config-1")])
        self.assertEqual(runtime.call_count, 1)

        runtime.set_native_history(request.session_id, native_session_id, available=False)
        self.assertFalse(await runtime.has_native_history(request.session_id, native_session_id))

    async def test_late_success_after_cancellation(self) -> None:
        await self._check_late_outcome(None)

    async def test_late_failure_after_cancellation(self) -> None:
        await self._check_late_outcome("迟到失败")

    async def test_normal_pause_honors_cancellation_before_first_event(self) -> None:
        pause = SimulationPause()
        runtime = SimulatedRuntime(SimulationPlan(pause=pause))
        events: list[Event] = []

        async def emit(event: Event) -> None:
            events.append(event)

        task = asyncio.create_task(runtime.execute(report_request(), emit))
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            task.cancel()
            await asyncio.wait({task}, timeout=1)
            self.assertTrue(task.cancelled())
            self.assertEqual(events, [])
        finally:
            pause.release.set()

    async def _check_late_outcome(self, failure: str | None) -> None:
        pause = SimulationPause(ignore_cancellation=True)
        runtime = SimulatedRuntime()
        runtime.enqueue(
            SimulationPlan(
                chunks=("合成", "报告"),
                reply="合成报告",
                failure=failure,
                pause=pause,
                pause_after_events=1,
            )
        )
        events: list[Event] = []

        async def emit(event: Event) -> None:
            events.append(event)

        request = report_request()
        task = asyncio.create_task(runtime.execute(request, emit))
        try:
            await asyncio.wait_for(pause.reached.wait(), timeout=1)
            self.assertEqual(events, [Event("合成")])
            self.assertEqual(runtime.call_count, 1)
            task.cancel()
            await asyncio.sleep(0)
            self.assertFalse(task.done())

            independent = replace(request, run_id="run-2", session_id="session-2")
            result = await runtime.execute(independent, emit)
            self.assertEqual(result.reply, "合成回复")
            self.assertEqual(runtime.call_count, 2)
            self.assertFalse(task.done())
        finally:
            pause.release.set()

        if failure is None:
            result = await task
            self.assertEqual(result.reply, "合成报告")
        else:
            with self.assertRaisesRegex(RuntimeFailure, failure):
                await task
