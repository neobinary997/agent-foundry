"""完全离线的业务调用示例。"""

import asyncio
from pathlib import Path
from tempfile import TemporaryDirectory

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runtime import (
    Capabilities,
    Event,
    EventHandler,
    Request,
    Result,
    Runtime,
    RuntimeRegistry,
    WireProtocol,
)


class LocalRuntime(Runtime):
    protocols = frozenset({WireProtocol.OPENAI_RESPONSES})

    @property
    def capabilities(self) -> Capabilities:
        return Capabilities(stream=True)

    async def execute(self, request: Request) -> Result:
        return Result(request.prompt.splitlines()[-1].upper())

    async def stream(self, request: Request, emit: EventHandler) -> Result:
        emit(Event("started"))
        emit(Event("message", "正在转换"))
        result = await self.execute(request)
        emit(Event("completed", result.text))
        return result


async def main() -> None:
    owner = CallContext("user", "alice", "demo")
    engines = RuntimeRegistry()
    engines.register("local", LocalRuntime)
    with TemporaryDirectory() as folder:
        root = Path(folder)
        definition = root / "agent.toml"
        resources = root / "resources.toml"
        (root / "instructions.md").write_text("把输入转换为大写。")
        definition.write_text("""
id = "uppercase"
version = "1"
current = true
instructions = "instructions.md"
runtime = "local"
provider = "demo"
""")
        resources.write_text("""
[providers.demo]
protocol = "responses"
model = "offline"
base_url = "https://example.invalid"
""")
        authorization = Authorization(
            lambda ctx, name: (
                ToolPolicy({}, {}, {}) if (ctx, name) == (owner, "uppercase") else None
            )
        )
        factory = AgentFactory(
            AgentRegistry.load([definition]),
            ResourceCatalog.load(resources),
            engines,
            authorization,
        )
        framework = AgentFramework(factory)
        agent = framework.get_agent("uppercase", owner)
        run = await agent.execute("hello", owner)
        async for event in framework.events(run.id, owner):
            print(event.sequence, event.kind, event.text)
        print((await framework.wait(run.id, owner)).status)


if __name__ == "__main__":
    asyncio.run(main())
