"""Resolve reusable definitions separately from per-request permissions."""

from collections.abc import Callable
from dataclasses import dataclass, replace
from uuid import uuid4

from .authorization import Access, Authorization, CallContext
from .definitions import AgentDefinition, AgentRegistry
from .isolation import Isolation
from .mcp import Server
from .resources import ResourceCatalog
from .runtime import Runtime, RuntimeRegistry
from .sessions import Session
from .skills import Skill


@dataclass(frozen=True)
class PreparedRun:
    runtime: Runtime
    access: Access
    session_id: str


@dataclass(frozen=True)
class AgentInstance:
    definition: AgentDefinition
    _runtime: Runtime
    _servers: tuple[Server, ...]
    _skills: tuple[Skill, ...]
    _authorization: Authorization

    def prepare(self, context: CallContext, *, session: Session | None = None) -> PreparedRun:
        access = self._authorization.authorize(
            context, self.definition.id, ceiling=self.definition.tools
        )
        if session is not None:
            access = access.restrict(session.tools)
        tools = access.tools
        servers = tuple(
            replace(server, tools=tuple(sorted(tools[server.name])))
            for server in self._servers
            if server.name in tools
        )
        session_id = session.id if session is not None else str(uuid4())
        runtime = replace(
            self._runtime,
            servers=servers,
            skills=self._skills,
            isolation=Isolation(access, session_id),
        )
        return PreparedRun(runtime, access, session_id)


@dataclass(frozen=True)
class AgentFactory:
    agents: AgentRegistry
    resources: ResourceCatalog
    runtimes: RuntimeRegistry
    authorization: Authorization

    def list_agents(self, context: CallContext) -> tuple[str, ...]:
        available = []
        for agent_id in self.agents.ids:
            try:
                self.authorization.authorize(context, agent_id)
            except PermissionError:
                continue
            available.append(agent_id)
        return tuple(available)

    def get_agent(
        self, agent_id: str, context: CallContext, *, version: str | None = None
    ) -> AgentInstance:
        self.authorization.authorize(context, agent_id)
        definition = self.agents.get(agent_id, version)
        label = f"{definition.id}@{definition.version}"

        def resolve[T](field: str, lookup: Callable[[str], T], name: str) -> T:
            try:
                return lookup(name)
            except ValueError as exc:
                raise ValueError(f"{label} {field} {exc}") from exc

        adapter = resolve("runtime", self.runtimes.get, definition.runtime)
        provider = resolve("provider", self.resources.provider, definition.provider)
        if provider.protocol not in adapter.protocols:
            raise ValueError(f"{label} provider 协议与 Runtime 不兼容")
        skills = tuple(resolve("skills", self.resources.skill, name) for name in definition.skills)
        servers = []
        for name, requested in definition.tools.items():
            server = resolve(f"tools.{name}", self.resources.server, name)
            if not requested.issubset(server.tools):
                raise ValueError(f"{label} tools.{name} 超出服务许可范围")
            if requested:
                servers.append(server)
        runtime = adapter(provider=provider, timeout=definition.timeout, persist=definition.persist)
        capabilities = runtime.capabilities
        if servers and not capabilities.mcp:
            raise ValueError(f"{label} tools 需要 Runtime 支持 MCP")
        if skills and not capabilities.skills:
            raise ValueError(f"{label} skills 需要 Runtime 支持 Skills")
        if definition.persist and not capabilities.resume:
            raise ValueError(f"{label} persist 需要 Runtime 支持恢复会话")
        if not capabilities.stream:
            raise ValueError(f"{label} runtime 需要支持流式执行")
        return AgentInstance(definition, runtime, tuple(servers), skills, self.authorization)
