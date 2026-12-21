"""Application API for authorized, in-memory sessions on one asyncio loop."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace
from uuid import uuid4

from .authorization import CallContext, Tools
from .factory import AgentFactory, AgentInstance
from .isolation import Isolation
from .provider import ModelProvider
from .runs import AgentRun, MemoryRunStore, RunEvent, RunStatus, RunStore
from .runtime import AgentTimeout, Event, ProtocolError, Request, Runtime, UnsupportedCapability


@dataclass
class _Session:
    owner: CallContext
    agent_id: str
    version: str
    runtime: str
    provider: ModelProvider | None
    tools: Tools
    native_id: str | None = field(default=None, repr=False)


@dataclass(frozen=True)
class Agent:
    _framework: "AgentFramework"
    _instance: AgentInstance = field(repr=False)

    async def execute(self, message: str, context: CallContext) -> AgentRun:
        """Return the initial record before starting the Runtime."""
        return self._framework._submit(self._instance, message, context)


class AgentFramework:
    def __init__(self, factory: AgentFactory, store: RunStore | None = None) -> None:
        self._factory = factory
        self._store = store if store is not None else MemoryRunStore()
        self._sessions: dict[str, _Session] = {}
        self._changed: dict[str, asyncio.Event] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    def list_agents(self, context: CallContext) -> tuple[str, ...]:
        return self._factory.list_agents(context)

    def get_agent(self, agent_id: str, context: CallContext) -> Agent:
        return Agent(self, self._factory.get_agent(agent_id, context))

    def _submit(self, instance: AgentInstance, message: str, context: CallContext) -> AgentRun:
        prepared = instance.prepare(context)
        if not message.strip():
            raise ValueError("消息不能为空")
        definition = instance.definition
        session_id = str(uuid4())
        runtime = replace(prepared.runtime, isolation=Isolation(prepared.access, session_id))
        session = _Session(
            context,
            definition.id,
            definition.version,
            definition.runtime,
            runtime.provider,
            prepared.access.tools,
        )
        request = Request(definition.instructions + "\n\n" + message)
        run = self._store.create(session_id, message)
        self._sessions[session_id] = session
        self._changed[run.id] = asyncio.Event()
        task = asyncio.create_task(self._drive(run, runtime, request))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return run

    async def _drive(self, run: AgentRun, runtime: Runtime, request: Request) -> None:
        changed = self._changed[run.id]

        def emit(event: Event) -> None:
            self._store.observe(run.id, event)
            changed.set()

        self._store.start(run.id)
        changed.set()
        session = self._sessions[run.session_id]
        try:
            self._check(run.session_id, session.owner)
            if not runtime.capabilities.stream:
                raise UnsupportedCapability("需要流式执行能力")
            result = await runtime.stream(request, emit)
            if not result.text.strip():
                raise ProtocolError("空结果")
            if self._store.finish(run.id, RunStatus.COMPLETED, result=result):
                session.native_id = result.native_session_id
        except asyncio.CancelledError:
            self._store.finish(run.id, RunStatus.CANCELLED)
            raise
        except (AgentTimeout, TimeoutError):
            self._store.finish(run.id, RunStatus.TIMEOUT, error="执行超时")
        except UnsupportedCapability:
            self._store.finish(run.id, RunStatus.FAILED, error="引擎不支持所需能力")
        except PermissionError:
            self._store.finish(run.id, RunStatus.FAILED, error="授权失效")
        except Exception:
            # Adapter failures may include upstream payloads or credentials.
            self._store.finish(run.id, RunStatus.FAILED, error="执行失败")
        finally:
            changed.set()

    def _check(self, session_id: str, context: CallContext) -> None:
        session = self._sessions.get(session_id)
        if session and session.owner == context:
            try:
                current = self._factory.authorization.authorize(context, session.agent_id).tools
            except PermissionError:
                raise PermissionError("无权访问执行记录") from None
            if all(
                names <= current.get(service, frozenset())
                for service, names in session.tools.items()
            ):
                return
        raise PermissionError("无权访问执行记录")

    def get_run(self, run_id: str, context: CallContext) -> AgentRun:
        try:
            run = self._store.get(run_id)
        except KeyError:
            raise PermissionError("无权访问执行记录") from None
        self._check(run.session_id, context)
        return run

    async def events(self, run_id: str, context: CallContext) -> AsyncIterator[RunEvent]:
        cursor = 0
        while True:
            run = self.get_run(run_id, context)
            if cursor < len(run.events):
                for event in run.events[cursor:]:
                    self._check(run.session_id, context)
                    cursor = event.sequence
                    yield event
            elif run.status.terminal:
                return
            else:
                # Never clear another subscriber's notification across a yield.
                changed = self._changed[run_id]
                changed.clear()
                await changed.wait()

    async def wait(self, run_id: str, context: CallContext) -> AgentRun:
        async for _ in self.events(run_id, context):
            pass
        return self.get_run(run_id, context)
