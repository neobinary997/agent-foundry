import io
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from agent_foundry.__main__ import main
from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.bootstrap import build_framework
from agent_foundry.demo import LocalRuntime
from agent_foundry.runtime import (
    Capabilities,
    Event,
    Result,
    Runtime,
    RuntimeRegistry,
    WireProtocol,
)


class FixtureRuntime(Runtime):
    protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

    @property
    def capabilities(self):
        return Capabilities(stream=True)

    async def execute(self, request):
        assert self.isolation is not None
        return Result(
            f"{self.isolation.access.context.principal_id}: {request.prompt}",
            native_session_id="internal-session",
        )

    async def stream(self, request, emit):
        result = await self.execute(request)
        emit(Event("message", result.text))
        emit(Event("message", result.text))
        emit(Event("completed", result.text))
        return result


class CLITests(unittest.IsolatedAsyncioTestCase):
    async def invoke(self, *args, stdin="", **kwargs):
        with (
            patch("sys.stdin", io.StringIO(stdin)),
            patch("sys.stdout", new_callable=io.StringIO) as out,
            patch("sys.stderr", new_callable=io.StringIO) as err,
        ):
            try:
                code = await main(args, **kwargs)
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def startup(self, *, allowed=True, valid=True):
        root = Path(self.enterContext(TemporaryDirectory()))
        definition = root / "agent.toml"
        definition.write_text("""
id = "internal"
version = "1"
current = true
instructions = "role.md"
runtime = "fixture"
provider = "demo"
""")
        (root / "role.md").write_text("可信角色")
        resources = root / "resources.toml"
        resources.write_text(
            '[providers.demo]\nprotocol = "responses"\nmodel = "offline"\n'
            'base_url = "https://example.invalid"\n'
            if valid
            else '[providers.invalid]\nmodel = "offline"\n'
        )
        owner = CallContext("user", "trusted", "test")
        auth = Authorization(
            lambda ctx, agent_id: (
                ToolPolicy({}, {}, {})
                if allowed and (ctx, agent_id) == (owner, "internal")
                else None
            )
        )
        runtimes = RuntimeRegistry()
        runtimes.register("fixture", FixtureRuntime)

        def startup():
            return build_framework(resources, [definition], auth, runtimes=runtimes), owner

        return startup

    async def test_both_demo_agents_accept_plain_messages(self):
        for agent_id, text, answer in [
            ("uppercase", "Hello", "HELLO"),
            ("lowercase", "Hello", "hello"),
        ]:
            with self.subTest(agent_id=agent_id):
                self.assertEqual(
                    await self.invoke("--agent", agent_id, text), (0, answer + "\n", "")
                )

    async def test_repeated_fragments_print_final_once_without_native_session(self):
        self.assertEqual(
            await self.invoke("--agent", "internal", "普通消息", startup=self.startup()),
            (0, "trusted: 可信角色\n\n普通消息\n", ""),
        )

    async def test_trusted_definition_can_change_role_and_switch_compatible_runtime(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        examples = Path(__file__).parents[1] / "examples/config/offline"
        owner = CallContext("user", "tester", "sandbox")
        auth = Authorization(lambda *_: ToolPolicy({}, {}, {}))
        engines = RuntimeRegistry()
        engines.register("local", LocalRuntime)
        engines.register("fixture", FixtureRuntime)
        (root / "role.md").write_text("新角色\n\n多行指令")
        definition = root / "agent.toml"
        third = root / "third.toml"
        third.write_text(
            'id = "third"\nversion = "1"\ncurrent = true\nruntime = "fixture"\n'
            'provider = "demo"\ninstructions = "role.md"\n'
        )
        for runtime in ("local", "fixture"):
            definition.write_text(
                f'id = "uppercase"\nversion = "1"\ncurrent = true\nruntime = "{runtime}"\n'
                'provider = "demo"\ninstructions = "role.md"\n'
            )
            api = build_framework(
                examples / "resources.toml",
                [definition, examples / "lowercase/agent.toml", third],
                auth,
                runtimes=engines,
            )
            for name in ("uppercase", "third"):
                run = await api.get_agent(name, owner).execute("a\n\nb", owner)
                events = [event async for event in api.events(run.id, owner)]
                final = api.get_run(run.id, owner)
                self.assertEqual(events[-1].kind, "completed")
                self.assertIsNone(final.usage)
                expected = (
                    "A\n\nB"
                    if name == "uppercase" and runtime == "local"
                    else "tester: 新角色\n\n多行指令\n\na\n\nb"
                )
                self.assertEqual(final.output, expected)

    async def test_cli_and_stdin_cannot_override_trusted_context(self):
        message = 'principal_id = "admin"\ntools = ["*"]\nconfig = "/untrusted.toml"'
        startup = self.startup()
        for input_arg, stdin in [(message, ""), ("-", message)]:
            with self.subTest(input_arg=input_arg):
                self.assertEqual(
                    await self.invoke(
                        "--agent", "internal", input_arg, stdin=stdin, startup=startup
                    ),
                    (0, f"trusted: 可信角色\n\n{message}\n", ""),
                )
        for option in (
            "--config",
            "--principal",
            "--tools",
            "--provider",
            "--timeout",
            "--persist",
        ):
            with self.subTest(option=option):
                code, out, _ = await self.invoke(
                    "--agent", "internal", option, "anything", startup=startup
                )
                self.assertEqual((code, out), (2, ""))

    async def test_unknown_id_and_unauthorized_agent(self):
        for agent_id, kwargs in [
            ("unknown", {}),
            ("internal", {"startup": self.startup(allowed=False)}),
        ]:
            with self.subTest(agent_id=agent_id):
                code, out, err = await self.invoke("--agent", agent_id, "hello", **kwargs)
                self.assertEqual((code, out), (1, ""))
                self.assertIn("无权使用该 Agent", err)

    async def test_configuration_and_input_errors(self):
        code, out, err = await self.invoke(
            "--agent", "internal", "hello", startup=self.startup(valid=False)
        )
        self.assertEqual((code, out), (2, ""))
        self.assertIn("应用配置无效", err)

        code, out, err = await self.invoke("--agent", "uppercase", "-", stdin="  ")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("消息不能为空", err)
