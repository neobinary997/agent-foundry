"""独立开发环境手动运行。使用合成输入，按供应商规则计费。"""

import asyncio
import os
import unittest
from importlib.metadata import version
from uuid import uuid4

from agent_foundry.bootstrap import StorageBackend, start
from agent_foundry.framework.authorization import AgentAction
from agent_foundry.framework.interfaces.resources import ProviderConfig
from tests.contracts.audit_contract import context


class DeepSeekLive(unittest.IsolatedAsyncioTestCase):
    async def test_codex(self) -> None:
        await self.check_engine("codex", "openai-codex", "responses", "https://api.deepseek.com")

    async def test_claude(self) -> None:
        await self.check_engine(
            "claude", "claude-agent-sdk", "anthropic_messages", "https://api.deepseek.com/anthropic"
        )

    async def check_engine(self, engine: str, package: str, protocol: str, endpoint: str) -> None:
        if "DEEPSEEK_API_KEY" not in os.environ:
            raise RuntimeError("DEEPSEEK_API_KEY 未注入")
        config = ProviderConfig(protocol, "deepseek-flash", endpoint, "env:DEEPSEEK_API_KEY")
        app = start(
            StorageBackend.MEMORY,
            retain_messages=True,
            retain_native_history=True,
            provider_credentials={endpoint: config.credential_ref},
        )
        self.addCleanup(app.close)
        user = context("debug")
        draft = app.create_agent("合成报告", context("agent.create"))
        app.grants.grant(
            context("grant.manage"),
            draft.agent_id,
            user.principal_kind,
            user.principal_id,
            frozenset({AgentAction.EDIT, AgentAction.DEBUG}),
        )
        app.resources.save_provider(context("resource.manage"), "model", "开发联调", config)
        draft = app.save_draft(
            draft,
            {
                "instructions": "按用户要求只输出答案，不加解释。",
                "engine": engine,
                "resources": (("model", 1),),
            },
            user,
        )
        code = uuid4().hex[:8].upper()
        first = await app.get_draft_agent(draft, user).execute(
            f"本次报告代号为 {code}。一组 12 件，二组 8 件。请只输出合计数字。", user
        )
        one = await asyncio.wait_for(app.wait(first.id, user), 90)
        print(f"{engine} {version(package)} {one.model} {one.run_id} {one.status}", flush=True)
        self.assertEqual((one.status, one.model), ("COMPLETED", config.model))
        self.assertTrue(one.reply and one.reply.strip() == "20", "首轮合计不符")
        caller = context("debug")
        second = await app.get_session_agent(first.session_id, caller).resume(
            first.session_id, "上一轮报告的代号是什么？只输出代号。", caller
        )
        two = await asyncio.wait_for(app.wait(second.id, caller), 90)
        print(f"{engine} {version(package)} {two.model} {two.run_id} {two.status}", flush=True)
        self.assertEqual(
            (two.status, two.model, two.session_id), ("COMPLETED", config.model, one.session_id)
        )
        self.assertTrue(two.reply and two.reply.strip() == code, "追问未还原首轮随机代号")


if __name__ == "__main__":
    unittest.main()
