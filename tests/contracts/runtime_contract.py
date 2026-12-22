import unittest
from dataclasses import replace
from pathlib import Path

from agent_foundry.framework.interfaces.runtime import (
    Event,
    NativeHistoryUnavailable,
    Request,
    Result,
    Runtime,
    RuntimeFailure,
)
from tests.contracts.provider_contract import CONFIG


def report_request(*, retain_native_history: bool = False) -> Request:
    return Request(
        request_id="request-1",
        run_id="run-1",
        session_id="session-1",
        message="整理这份合成材料",
        instructions="按报告格式整理",
        agent_revision="draft-1",
        application_revision="report-v1",
        provider_revision="provider-1",
        configuration_fingerprint="config-1",
        workdir=Path("/synthetic/work/run-1"),
        provider=CONFIG,
        retain_native_history=retain_native_history,
    )


class RuntimeContract(unittest.IsolatedAsyncioTestCase):
    request = staticmethod(report_request)

    def create_runtime(self, *, failing: bool = False) -> Runtime:
        """提供使用合成输入、返回两段合成输出的离线适配器。"""
        raise NotImplementedError

    async def collect(self, runtime: Runtime, request: Request) -> tuple[list[Event], Result]:
        events: list[Event] = []

        async def emit(event: Event) -> None:
            events.append(event)

        return events, await runtime.execute(request, emit)

    async def test_each_turn_isolated_from_another_turns_native_history(self) -> None:
        registered = self.create_runtime()
        first = registered.for_turn()
        second = registered.for_turn()
        self.assertIsNot(first, registered)
        self.assertIsNot(first, second)
        self.assertEqual(first.capabilities, registered.capabilities)
        request = self.request(retain_native_history=True)
        _, result = await self.collect(first, request)
        native = result.native_session_id
        assert native is not None
        self.assertTrue(await first.has_native_history(request.session_id, native))
        self.assertFalse(await second.has_native_history(request.session_id, native))

    async def test_recovery_turn_can_only_use_the_authorized_history(self) -> None:
        registered = self.create_runtime()
        request = self.request(retain_native_history=True)
        _, first = await self.collect(registered.for_turn(), request)
        _, other = await self.collect(registered.for_turn(), replace(request, session_id="other"))
        native = first.native_session_id
        assert native and other.native_session_id
        with self.assertRaises(NativeHistoryUnavailable):
            registered.for_recovery("other", native)
        turn = registered.for_recovery(request.session_id, native)
        self.assertIsNot(turn, registered)
        self.assertFalse(await turn.has_native_history("other", other.native_session_id))
        with self.assertRaises(NativeHistoryUnavailable):
            await self.collect(turn, request)
        _, continued = await self.collect(turn, replace(request, native_session_id=native))
        self.assertEqual(continued.native_session_id, native)
        self.assertFalse(await registered.for_turn().has_native_history(request.session_id, native))

    async def test_streams_fragments_and_returns_final_reply(self) -> None:
        runtime = self.create_runtime()
        events, result = await self.collect(runtime, self.request())

        self.assertTrue(runtime.capabilities.streaming)
        self.assertEqual(events, [Event(text="合成"), Event(text="报告")])
        self.assertEqual(result.reply, "合成报告")
        self.assertIsNone(result.native_session_id)

    async def test_recovers_native_history_in_the_original_session(self) -> None:
        runtime = self.create_runtime()
        request = self.request(retain_native_history=True)
        _, result = await self.collect(runtime, request)

        self.assertTrue(runtime.capabilities.recovery)
        native_session_id = result.native_session_id
        assert native_session_id is not None
        self.assertTrue(await runtime.has_native_history(request.session_id, native_session_id))
        self.assertFalse(await runtime.has_native_history("other-session", native_session_id))

        followup = replace(
            request,
            request_id="request-2",
            run_id="run-2",
            message="补上总结",
            workdir=self.request().workdir,
            native_session_id=native_session_id,
        )
        _, continued = await self.collect(runtime, followup)
        self.assertEqual(continued.native_session_id, native_session_id)

        with self.assertRaises(NativeHistoryUnavailable):
            await self.collect(runtime, replace(followup, session_id="other-session"))

    async def test_unavailable_native_history_does_not_start_a_new_session(self) -> None:
        runtime = self.create_runtime()
        request = replace(self.request(retain_native_history=True), native_session_id="missing")

        self.assertFalse(await runtime.has_native_history(request.session_id, "missing"))
        with self.assertRaises(NativeHistoryUnavailable):
            await self.collect(runtime, request)

    async def test_reports_runtime_failure_after_partial_output(self) -> None:
        runtime = self.create_runtime(failing=True)
        events: list[Event] = []

        async def emit(event: Event) -> None:
            events.append(event)

        with self.assertRaises(RuntimeFailure):
            await runtime.execute(self.request(), emit)
        self.assertEqual(events, [Event(text="合成")])
