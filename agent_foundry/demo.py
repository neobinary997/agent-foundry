"""Fixed local sample with no SDK, external tools, or credential access."""

from pathlib import Path

from agent_foundry.authorization import Authorization, CallContext, ToolPolicy
from agent_foundry.bootstrap import build_framework
from agent_foundry.framework import AgentFramework
from agent_foundry.runtime import (
    Capabilities,
    Event,
    EventHandler,
    ProtocolError,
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
        if self.isolation is None or request.message is None:
            raise ProtocolError("本地示例需要通过业务入口执行")
        transforms = {"uppercase": str.upper, "lowercase": str.lower}
        transform = transforms.get(self.isolation.access.agent_id)
        if transform is None:
            raise ProtocolError("未知的本地示例")
        return Result(transform(request.message))

    async def stream(self, request: Request, emit: EventHandler) -> Result:
        result = await self.execute(request)
        emit(Event("message", result.text))
        return result


def offline_application() -> tuple[AgentFramework, CallContext]:
    root = Path(__file__).resolve().parent.parent / "examples" / "config" / "offline"
    owner = CallContext("user", "local-demo", "offline")
    policy = ToolPolicy({}, {}, {})
    agents = ("uppercase", "lowercase")
    authorization = Authorization(
        lambda context, agent: policy if context == owner and agent in agents else None
    )
    runtimes = RuntimeRegistry()
    runtimes.register("local", LocalRuntime)
    return (
        build_framework(
            root / "resources.toml",
            (root / agent / "agent.toml" for agent in agents),
            authorization,
            runtimes=runtimes,
        ),
        owner,
    )
