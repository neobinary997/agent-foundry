import json
import unittest
from dataclasses import replace

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.interfaces.resources import ProviderConfig
from tests.contracts.audit_contract import context
from tests.contracts.submission_contract import configure
from tests.contracts.test_sdk import Loopback


class SDKTests(unittest.IsolatedAsyncioTestCase):
    async def test_untrusted_service_cannot_use_host_credentials(self) -> None:
        app = start(StorageBackend.MEMORY, retain_messages=True)
        self.addCleanup(app.close)
        user = context("debug")
        for engine, protocol in (("codex", "responses"), ("claude", "anthropic_messages")):
            with self.subTest(engine=engine):
                config = ProviderConfig(
                    protocol, "deepseek-flash", "https://invalid.test", "env:UNTRUSTED"
                )
                app.resources.save_provider(context("resource.manage"), engine, engine, config)
                draft = app.save_draft(
                    configure(app), {"engine": engine, "resources": ((engine, 1),)}, user
                )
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
                    provider_credentials={config.endpoint: config.credential_ref},
                )
                self.addCleanup(app.close)
                user = context("debug")
                app.resources.save_provider(context("resource.manage"), engine, engine, config)
                draft = app.save_draft(
                    configure(app), {"engine": engine, "resources": ((engine, 1),)}, user
                )
                first = await app.get_draft_agent(draft, user).execute("首轮标记XYZ", user)
                self.assertEqual((await app.wait(first.id, user)).reply, "合成报告")
                app.resources.save_provider(
                    context("resource.manage"), engine, engine, replace(config, model="other-model")
                )
                caller = context("debug")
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
