"""Application API for authorized sessions on one asyncio loop."""

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field, replace

from .authorization import CallContext
from .factory import AgentFactory, AgentInstance
from .runs import AgentRun, MemoryRunStore, RunEvent, RunStatus, RunStore, StorageError
from .runtime import AgentTimeout, Event, ProtocolError, Request, Runtime, UnsupportedCapability
from .scheduler import Scheduler
from .sessions import Session, SessionStore


@dataclass(frozen=True)
class Agent:
    _framework: "AgentFramework"
    _instance: AgentInstance = field(repr=False)

    async def execute(self, message: str, context: CallContext) -> AgentRun:
        """Return the initial record before starting the Runtime."""
        return self._framework._submit(self._instance, message, context)

    async def resume(self, session_id: str, message: str, context: CallContext) -> AgentRun:
        """Submit a follow-up using the original Agent version and platform session."""
        session = self._framework._authorized_session(
            session_id, context, self._instance.definition.id
        )
        return self._framework._submit(self._instance, message, context, session)


class AgentFramework:
    def __init__(
        self,
        factory: AgentFactory,
        store: RunStore | None = None,
        *,
        sessions: SessionStore | None = None,
        max_concurrency: int = 4,
        max_queue: int = 64,
        queue_timeout: float = 30,
    ) -> None:
        self._factory = factory
        if store is not None and sessions is not None:
            raise ValueError("自定义执行存储必须使用配套会话存储")
        self._store = store if store is not None else MemoryRunStore(sessions=sessions)
        self._sessions = self._store.sessions
        self._changed: dict[str, asyncio.Event] = {}
        self._unavailable: set[str] = set()
        self._scheduler = Scheduler(
            max_concurrency, max_queue, queue_timeout, self._expire, self._sessions.release
        )

    def list_agents(self, context: CallContext) -> tuple[str, ...]:
        return self._factory.list_agents(context)

    def get_agent(self, agent_id: str, context: CallContext) -> Agent:
        return Agent(self, self._factory.get_agent(agent_id, context))

    async def cancel(self, run_id: str, context: CallContext) -> AgentRun:
        run = self.get_run(run_id, context)
        if run.status.terminal:
            return run
        self._stop(run_id, RunStatus.CANCELLED)
        return self.get_run(run_id, context)

    def _expire(self, run_id: str) -> None:
        self._stop(run_id, RunStatus.TIMEOUT, "执行超时")

    def _stop(self, run_id: str, status: RunStatus, error: str | None = None) -> None:
        if self._finish_error(run_id, status, error):
            self._scheduler.cancel(run_id)
            self._changed[run_id].set()

    def _finish_error(self, run_id: str, status: RunStatus, error: str | None = None) -> bool:
        try:
            return self._store.finish(run_id, status, error=error)
        except StorageError:
            # Wake waiters even if the disk cannot record a terminal event.
            self._unavailable.add(run_id)
            return True

    def _submit(
        self,
        instance: AgentInstance,
        message: str,
        context: CallContext,
        previous: Session | None = None,
    ) -> AgentRun:
        if previous is not None:
            if not previous.persist:
                raise ValueError("恢复会话需要开启 persist")
            instance = self._factory.get_agent(previous.agent_id, context, version=previous.version)
        prepared = instance.prepare(context, session=previous)
        if not message.strip():
            raise ValueError("消息不能为空")
        definition = instance.definition
        session_id = prepared.session_id
        runtime = prepared.runtime
        session = Session.bind(session_id, context, definition, runtime)
        request = Request.for_agent(definition.instructions, message)
        self._scheduler.check_capacity()
        native_id = None
        with self._sessions.reserve(session, new=previous is None):
            if previous is not None:
                if session != previous:
                    raise ValueError("原会话配置已变化，无法恢复")
                if not runtime.capabilities.resume:
                    raise UnsupportedCapability("当前 Runtime 不支持恢复会话")
                native_id = self._sessions.native_id(session_id)
                if not native_id or not native_id.strip():
                    raise ValueError("缺少原生会话映射")
            run = self._store.create(session_id, message)
        self._changed[run.id] = asyncio.Event()
        self._scheduler.submit(
            run, runtime.timeout, lambda: self._drive(run, runtime, request, session, native_id)
        )
        return run

    async def _drive(
        self,
        run: AgentRun,
        runtime: Runtime,
        request: Request,
        session: Session,
        native_id: str | None,
    ) -> None:
        changed = self._changed[run.id]

        def emit(event: Event) -> None:
            self._store.observe(run.id, event)
            changed.set()

        try:
            self._store.start(run.id)
            changed.set()
            self._authorized_session(run.session_id, session.owner)
            if not runtime.capabilities.stream:
                raise UnsupportedCapability("需要流式执行能力")
            runtime = replace(runtime, managed_timeout=True)
            if self._scheduler.expired(run.id):
                raise AgentTimeout("执行超时")
            if native_id is None:
                result = await runtime.stream(request, emit)
            else:
                result = await runtime.resume(native_id, request, emit)
            # Ready tasks may run before an overdue timer in the same event-loop tick.
            if self._scheduler.expired(run.id):
                raise AgentTimeout("执行超时")
            if not result.text.strip():
                raise ProtocolError("空结果")
            self._store.finish(run.id, RunStatus.COMPLETED, result=result)
        except asyncio.CancelledError:
            self._finish_error(run.id, RunStatus.CANCELLED)
            raise
        except StorageError:
            pending = self._store.get(run.id).status == RunStatus.PENDING
            self._finish_error(
                run.id, RunStatus.CANCELLED if pending else RunStatus.FAILED, "执行记录存储失败"
            )
        except Exception as error:
            # Adapter failures may include upstream payloads or credentials.
            if isinstance(error, (AgentTimeout, TimeoutError)) or self._scheduler.expired(run.id):
                self._finish_error(run.id, RunStatus.TIMEOUT, "执行超时")
            elif isinstance(error, UnsupportedCapability):
                self._finish_error(run.id, RunStatus.FAILED, "引擎不支持所需能力")
            elif isinstance(error, PermissionError):
                self._finish_error(run.id, RunStatus.FAILED, "授权失效")
            else:
                self._finish_error(run.id, RunStatus.FAILED, "执行失败")
        finally:
            changed.set()

    def _authorized_session(
        self, session_id: str, context: CallContext, agent_id: str | None = None
    ) -> Session:
        session = self._sessions.get(session_id)
        if session and session.owner == context and agent_id in (None, session.agent_id):
            try:
                current = self._factory.authorization.authorize(context, session.agent_id).tools
            except PermissionError:
                raise PermissionError("无权访问执行记录") from None
            if all(
                names <= current.get(service, frozenset())
                for service, names in session.tools.items()
            ):
                return session
        raise PermissionError("无权访问执行记录")

    def get_run(self, run_id: str, context: CallContext) -> AgentRun:
        try:
            run = self._store.get(run_id)
        except KeyError:
            raise PermissionError("无权访问执行记录") from None
        self._authorized_session(run.session_id, context)
        if run_id in self._unavailable:
            raise StorageError("执行记录存储失败，请检查存储并重启恢复")
        return run

    async def events(self, run_id: str, context: CallContext) -> AsyncIterator[RunEvent]:
        cursor = 0
        while True:
            run = self.get_run(run_id, context)
            if cursor < len(run.events):
                for event in run.events[cursor:]:
                    self._authorized_session(run.session_id, context)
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
