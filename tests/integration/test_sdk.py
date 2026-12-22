import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.channels import MockIdentitySource
from agent_foundry.framework.interfaces.resources import ProviderConfig
from agent_foundry.framework.interfaces.runtime import (
    ModelUsage,
    ResponseEvidence,
    UsageGranularity,
    UsageSource,
)
from agent_foundry.framework.interfaces.usage import TURN_RECORD_ID
from agent_foundry.runtimes.sdk import SDKRuntime
from tests.contracts.runtime_contract import report_request
from tests.contracts.test_sdk import Loopback
from tests.mock_accounts import FEISHU_TESTER, TESTER_BINDINGS, WEB_TESTER, configure_agent, login


class SDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_untrusted_service_cannot_use_host_credentials(self) -> None:
        app = start(
            StorageBackend.MEMORY, retain_messages=True, identity_source=MockIdentitySource()
        )
        self.addCleanup(app.close)
        for engine, protocol in (("codex", "responses"), ("claude", "anthropic_messages")):
            with self.subTest(engine=engine):
                config = ProviderConfig(
                    protocol, "deepseek-flash", "https://invalid.test", "env:UNTRUSTED"
                )
                draft = configure_agent(app, engine, config)
                user = login(app, "tester")
                first = await app.get_draft_agent(draft, user).execute("首问", user)
                view = await app.wait(first.id, user)
                self.assertEqual(
                    (view.status, view.model, view.reply), ("FAILED", "deepseek-flash", None)
                )

    async def test_pinned_model_and_history_reach_only_the_selected_service(self) -> None:
        for engine in ("codex", "claude"):
            with self.subTest(engine=engine):
                server = Loopback(self, engine)
                server.commentary = engine == "codex"
                config = server.config
                app = start(
                    StorageBackend.MEMORY,
                    retain_messages=True,
                    retain_native_history=True,
                    identity_source=MockIdentitySource(bindings=TESTER_BINDINGS),
                    provider_credentials={config.endpoint: config.credential_ref},
                )
                self.addCleanup(app.close)
                draft = configure_agent(app, engine, config)
                user = login(app, WEB_TESTER)
                first = await app.get_draft_agent(draft, user).execute("首轮标记XYZ", user)
                self.assertEqual((await app.wait(first.id, user)).reply, "合成报告")
                app.resources.save_provider(
                    login(app, "admin"), engine, engine, replace(config, model="other-model")
                )
                caller = login(app, FEISHU_TESTER)
                server.usage_mode = "missing"
                second = await app.get_session_agent(first.session_id, caller).resume(
                    first.session_id, "追问ABC", caller
                )
                self.assertEqual((await app.wait(second.id, caller)).reply, "合成报告")
                for run in (first, second):
                    events = [e async for e in app.events(run.id, caller)]
                    self.assertEqual(
                        [e.text for e in events if e.kind == "DELTA"],
                        (["处理中"] if engine == "codex" else []) + ["合成", "报告"],
                    )
                    self.assertEqual(events[-1].kind, "COMPLETED")
                    records = app.history_query.usage(login(app, WEB_TESTER), run.id)
                    if engine == "claude":
                        (response,) = records
                        self.assertEqual((response.run_id, response.model), (run.id, config.model))
                        self.assertEqual(response.evidence, ResponseEvidence.PROVIDER_RESPONSE)
                        self.assertEqual(response.source_record_id, TURN_RECORD_ID)
                        self.assertEqual(
                            response.usage,
                            ModelUsage(UsageSource.PROVIDER, UsageGranularity.TURN, 1, 2)
                            if run == first
                            else None,
                        )
                    else:
                        self.assertEqual(records, ())
                path = "/service/responses" if engine == "codex" else "/service/v1/messages"
                self.assertEqual(
                    [(p.split("?")[0], m) for p, m, _ in server.requests],
                    [(path, config.model)] * 2,
                )
                for _, _, body in server.requests:
                    # Codex 可声明内置提问接口，不能向模型暴露本机操作工具。
                    names = {t.get("name") for t in json.loads(body).get("tools", [])}
                    self.assertLessEqual(names, {"message_user"} if engine == "codex" else set())
                    self.assertIn("汇总报告", body)
                    self.assertIn("首轮标记XYZ", body)
                self.assertIn("追问ABC", server.requests[1][2])

    async def test_claude_reports_turn_evidence(self) -> None:
        server = Loopback(self, "claude")
        config = server.config
        runtime = SDKRuntime("claude", {config.endpoint: config.credential_ref})
        self.addCleanup(runtime.close)
        workdir = self.enterContext(TemporaryDirectory())
        request = replace(report_request(), provider=config, workdir=Path(workdir))

        async def emit(event: object) -> None:
            pass

        result = await runtime.execute(request, emit)
        self.assertEqual(len(result.model_calls), 1)
        call = result.model_calls[0]
        self.assertEqual(call.model, config.model)
        self.assertEqual(call.granularity, UsageGranularity.TURN)
        self.assertEqual(call.evidence, ResponseEvidence.PROVIDER_RESPONSE)
        self.assertIsNotNone(call.usage)
        assert call.usage is not None
        self.assertEqual(call.usage.input_tokens, 1)
        self.assertEqual(call.usage.output_tokens, 2)
        self.assertIsNone(call.usage.call_count)

    async def test_claude_distinguishes_missing_and_zero_usage(self) -> None:
        for mode, expected in (("missing", None), ("zero", 0)):
            with self.subTest(mode=mode):
                server = Loopback(self, "claude")
                server.usage_mode = mode
                runtime = SDKRuntime(
                    "claude", {server.config.endpoint: server.config.credential_ref}
                )
                self.addCleanup(runtime.close)
                workdir = self.enterContext(TemporaryDirectory())
                request = replace(report_request(), provider=server.config, workdir=Path(workdir))

                async def emit(event: object) -> None:
                    pass

                result = await runtime.execute(request, emit)
                usage = result.model_calls[0].usage
                if expected is None:
                    self.assertIsNone(usage)
                else:
                    self.assertIsNotNone(usage)
                    assert usage is not None
                    self.assertEqual(
                        (usage.input_tokens, usage.output_tokens), (expected, expected)
                    )
