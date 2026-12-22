import asyncio
from decimal import Decimal

from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.runtime import (
    ModelCallResult,
    ModelUsage,
    ResponseEvidence,
    UsageCost,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.runtimes.simulated import SimulatedRuntime, SimulationPlan
from tests.contracts.provider_contract import CONFIG
from tests.contracts.test_sdk import Loopback
from tests.mock_accounts import configure_agent, login
from tests.web_client import WebHttpCase


class WebHistoryTests(WebHttpCase):
    retain_messages = True
    retain_native_history = True

    def test_session_catalog_is_scoped_and_does_not_include_message_content(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        self.assertEqual(self.request("/api/history/sessions", {})[0], 401)
        self.request("/api/login", {"account": "tester"})
        status, first = self.request(
            "/api/agents/debug",
            {"agent_id": draft.agent_id, "version": draft.version, "message": "不出现在摘要"},
        )
        self.assertEqual(status, 200)
        status, catalog = self.request("/api/history/sessions", {})
        self.assertEqual(status, 200)
        sessions = catalog["sessions"]
        assert isinstance(sessions, list)
        self.assertEqual([s["session_id"] for s in sessions], [first["session_id"]])
        self.assertEqual(sessions[0]["agent_id"], draft.agent_id)
        self.assertEqual(sessions[0]["version"], draft.version)
        self.assertNotIn("不出现在摘要", str(catalog))
        self.request("/api/login", {"account": "user"})
        self.assertEqual(self.request("/api/history/sessions", {})[1]["sessions"], [])

    def test_two_turns_link_messages_to_the_original_runs_and_events(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        self.request("/api/login", {"account": "tester"})
        status, first = self.request(
            "/api/agents/debug",
            {"agent_id": draft.agent_id, "version": draft.version, "message": "首问"},
        )
        self.assertEqual(status, 200)
        session_id = str(first["session_id"])

        async def follow_up() -> tuple[str, str]:
            second = await self.app.debug.resume(login(self.app, "tester"), session_id, "追问")
            await self.app.debug.wait(login(self.app, "tester"), second.run_id)
            return second.run_id, second.request_id

        second = asyncio.run(follow_up())
        key = {"session_id": session_id}
        status, detail = self.request("/api/history/detail", key)
        self.assertEqual(status, 200)
        self.assertEqual((detail["agent_id"], detail["version"]), (draft.agent_id, draft.version))
        messages, runs = detail["messages"], detail["runs"]
        assert isinstance(messages, list) and isinstance(runs, list)
        self.assertEqual([m["body"] for m in messages], ["首问", "合成回复", "追问", "合成回复"])
        self.assertEqual([m["sequence"] for m in messages], [1, 2, 3, 4])
        self.assertEqual([m["run_id"] for m in messages], [first["run_id"]] * 2 + [second[0]] * 2)
        self.assertEqual(
            [(r["run_id"], r["request_id"]) for r in runs],
            [(first["run_id"], first["request_id"]), second],
        )
        tail = self.request("/api/history/detail", {**key, "after_sequence": 2})[1]
        self.assertEqual(tail["messages"], messages[2:])
        metadata = self.request("/api/history/detail", {**key, "include_messages": False})[1]
        self.assertEqual(metadata["runs"], runs)
        self.assertEqual(metadata["messages"], [])
        self.assertIsNone(metadata["next_after"])
        for run in runs:
            self.assertEqual(
                (run["status"], run["engine"], run["model"]),
                ("COMPLETED", "simulated", CONFIG.model),
            )
            status, page = self.request("/api/history/events", {"run_id": run["run_id"]})
            self.assertEqual(status, 200)
            events = page["events"]
            assert isinstance(events, list)
            self.assertEqual([e["sequence"] for e in events], list(range(1, len(events) + 1)))
            self.assertEqual(
                [e["kind"] for e in events if e["kind"] != "DELTA"],
                ["PENDING", "RUNNING", "COMPLETED"],
            )
            self.assertNotIn("合成回复", str(page))

    def test_lookup_preserves_call_granularity_and_distinguishes_zero_from_unknown(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        runtime = self.app.runtimes.resolve("simulated")
        assert isinstance(runtime, SimulatedRuntime)
        usage = ModelUsage(
            UsageSource.PROVIDER,
            UsageGranularity.CALL,
            input_tokens=0,
            cost=UsageCost(Decimal("0.000070"), "USD"),
        )
        calls = tuple(
            ModelCallResult(
                UsageGranularity.CALL,
                model=model,
                evidence=ResponseEvidence.PROVIDER_RESPONSE,
                usage=stats,
            )
            for model, stats in (("a", usage), ("b", None))
        )
        runtime.enqueue(SimulationPlan(model_calls=calls))
        self.request("/api/login", {"account": "tester"})
        status, turn = self.request(
            "/api/agents/debug",
            {"agent_id": draft.agent_id, "version": draft.version, "message": "多次调用"},
        )
        self.assertEqual(status, 200)
        status, found = self.request("/api/history/lookup", {"request_id": turn["request_id"]})
        self.assertEqual(status, 200)
        records = found["usage"]
        assert isinstance(records, list)
        self.assertEqual(
            [(r["granularity"], r["model"]) for r in records], [("call", "a"), ("call", "b")]
        )
        self.assertEqual(
            records[0]["usage"],
            {
                "input_tokens": 0,
                "output_tokens": None,
                "call_count": None,
                "cost": {"amount": "0.000070", "currency": "USD"},
            },
        )
        self.assertIsNone(records[1]["usage"])

    def test_history_access_is_independent_of_debug_and_rechecked_on_direct_links(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        self.request("/api/login", {"account": "tester"})
        status, run = self.request(
            "/api/agents/debug",
            {"agent_id": draft.agent_id, "version": draft.version, "message": "仅本人可见"},
        )
        self.assertEqual(status, 200)
        key = {"session_id": run["session_id"]}
        event_key = {"run_id": run["run_id"]}
        lookup = {"request_id": run["request_id"]}
        other = login(self.app, "user")
        self.app.grants.grant(
            login(self.app, "admin"),
            draft.agent_id,
            other.principal_kind,
            other.principal_id,
            frozenset({AgentAction.READ_OWN_HISTORY}),
        )
        self.request("/api/login", {"account": "user"})
        self.assertEqual(self.request("/api/history/detail", key)[0], 403)
        self.assertEqual(self.request("/api/history/events", event_key)[0], 403)
        self.assertEqual(self.request("/api/history/lookup", lookup)[0], 403)

        tester = login(self.app, "tester")
        self.request("/api/login", {"account": "tester"})
        self.app.grants.revoke(
            login(self.app, "admin"), draft.agent_id, tester.principal_kind, tester.principal_id
        )
        self.assertFalse(self.request("/api/agents/debuggable")[1]["can_read_history"])
        self.assertEqual(self.request("/api/history/sessions", {})[1]["sessions"], [])
        for path, body in (("detail", key), ("events", event_key), ("lookup", lookup)):
            status, denied = self.request("/api/history/" + path, body)
            self.assertEqual(status, 403)
            self.assertNotIn("仅本人可见", str(denied))

        self.app.grants.grant(
            login(self.app, "admin"),
            draft.agent_id,
            tester.principal_kind,
            tester.principal_id,
            frozenset({AgentAction.READ_OWN_HISTORY}),
        )
        access = self.request("/api/agents/debuggable")[1]
        self.assertTrue(access["can_read_history"])
        self.assertEqual(access["agents"], [])
        self.assertEqual(self.request("/api/history/detail", key)[0], 200)
        self.assertEqual(self.request("/api/history/lookup", lookup)[0], 200)


class WebRunLookupTests(WebHttpCase):
    retain_messages = True

    def setUp(self) -> None:
        self.success = Loopback(self, "claude")
        self.failure = Loopback(self, "codex", failing=True)
        self.provider_credentials = {
            server.config.endpoint: server.config.credential_ref
            for server in (self.success, self.failure)
        }
        super().setUp()

    def test_lookup_after_reopen_preserves_terminal_results_without_replaying(self) -> None:
        self.request("/api/login", {"account": "tester"})
        samples = []
        for engine, server, outcome in (
            ("claude", self.success, "COMPLETED"),
            ("codex", self.failure, "FAILED"),
        ):
            draft = configure_agent(self.app, engine, server.config)
            status, turn = self.request(
                "/api/agents/debug",
                {"agent_id": draft.agent_id, "version": draft.version, "message": "合成输入"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(turn["status"], outcome)
            self.assertEqual(len(server.requests), 1)
            samples.append((draft, server, turn))

        self.stop_web()
        self.start_web()
        self.assertEqual(self.request("/api/history/lookup", {"request_id": "missing"})[0], 401)
        self.request("/api/login", {"account": "tester"})
        self.assertEqual(self.request("/api/history/lookup", {"request_id": "missing"})[0], 403)
        for draft, server, turn in samples:
            status, found = self.request("/api/history/lookup", {"request_id": turn["request_id"]})
            self.assertEqual(status, 200)
            self.assertEqual(found["session_id"], turn["session_id"])
            self.assertEqual((found["agent_id"], found["version"]), (draft.agent_id, draft.version))
            run = found["run"]
            assert isinstance(run, dict)
            for key in ("request_id", "run_id", "status"):
                self.assertEqual(run[key], turn[key])
            self.assertEqual(run["model"], server.config.model)
            _, page = self.request("/api/history/events", {"run_id": run["run_id"]})
            events = page["events"]
            assert isinstance(events, list)
            self.assertEqual(
                [event["kind"] for event in events if event["kind"] != "DELTA"],
                ["PENDING", "RUNNING", turn["status"]],
            )
            if turn["status"] == "COMPLETED":
                self.assertIsNone(found["failure_stage"])
                self.assertIsNone(found["error_code"])
                usage = found["usage"]
                assert isinstance(usage, list)
                (record,) = usage
                self.assertEqual(record["granularity"], "turn")
                self.assertEqual(
                    record["usage"],
                    {"input_tokens": 1, "output_tokens": 2, "call_count": None, "cost": None},
                )
            else:
                self.assertEqual(found["failure_stage"], "engine")
                self.assertEqual(found["error_code"], "engine_failure")
                self.assertEqual(found["usage"], [])
            for private in ("合成输入", "合成报告", "synthetic failure", "server_error"):
                self.assertNotIn(private, str(found))
            self.assertEqual(len(server.requests), 1)


class WebHistoryRetentionTests(WebHttpCase):
    def test_metadata_only_history_does_not_reveal_input_or_partial_output(self) -> None:
        draft = configure_agent(self.app, "simulated", CONFIG)
        engine = self.app.runtimes.resolve("simulated")
        assert isinstance(engine, SimulatedRuntime)
        engine.enqueue(SimulationPlan(chunks=("未授权片段",), failure="供应商原文"))

        async def fail_turn() -> tuple[str, str, str]:
            turn = await self.app.debug.submit(
                login(self.app, "tester"), draft.agent_id, draft.version, "禁留输入"
            )
            await self.app.debug.wait(login(self.app, "tester"), turn.run_id)
            return turn.session_id, turn.run_id, turn.request_id

        session_id, run_id, request_id = asyncio.run(fail_turn())
        self.request("/api/login", {"account": "tester"})
        status, detail = self.request("/api/history/detail", {"session_id": session_id})
        self.assertEqual(status, 200)
        self.assertEqual(detail["messages"], [])
        status, page = self.request("/api/history/events", {"run_id": run_id})
        self.assertEqual(status, 200)
        events = page["events"]
        assert isinstance(events, list)
        self.assertEqual([e["kind"] for e in events], ["PENDING", "RUNNING", "DELTA", "FAILED"])
        status, found = self.request("/api/history/lookup", {"request_id": request_id})
        self.assertEqual(status, 200)
        self.assertNotEqual(found["request_id"], request_id)
        self.assertEqual(found["session_id"], session_id)
        self.assertEqual((found["agent_id"], found["version"]), (draft.agent_id, draft.version))
        self.assertEqual([found["run"]], detail["runs"])
        self.assertEqual(
            (found["failure_stage"], found["error_code"]), ("engine", "engine_failure")
        )
        self.assertEqual(found["usage"], [])
        for private in ("禁留输入", "未授权片段", "供应商原文"):
            self.assertNotIn(private, str((detail, page, found)))
        self.assertEqual(engine.call_count, 1)
