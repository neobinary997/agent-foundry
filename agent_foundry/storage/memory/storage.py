from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from threading import Lock

from agent_foundry.framework.audit import AuditedStorage, AuditEvent
from agent_foundry.framework.authorization import AgentAction, AgentGrant, GrantKey
from agent_foundry.framework.interfaces.agents import Agent, AgentStore, Draft, DraftConflict
from agent_foundry.framework.interfaces.grants import GrantStore
from agent_foundry.framework.interfaces.resources import ProviderRevision, ResourceStore
from agent_foundry.framework.interfaces.storage import AuditStore, Transaction
from agent_foundry.framework.interfaces.submission import (
    CapacityExceeded,
    Message,
    Run,
    RunEvent,
    RunStore,
    Session,
    SessionStore,
    SubmissionDenied,
)

type _Grants = dict[GrantKey, AgentGrant]
type _History = dict[str, tuple[ProviderRevision, ...]]


@dataclass(frozen=True, slots=True)
class _Definition:
    agent: Agent
    drafts: tuple[Draft, ...] = ()


@dataclass(frozen=True, slots=True)
class _Records:
    sessions: tuple[Session, ...] = ()
    runs: tuple[Run, ...] = ()
    messages: tuple[Message, ...] = ()
    events: tuple[RunEvent, ...] = ()

    def merge(self, delta: "_Records") -> "_Records":
        if {s.session_id for s in self.sessions} & {s.session_id for s in delta.sessions}:
            raise ValueError("会话 ID 重复")
        if {r.run_id for r in self.runs} & {r.run_id for r in delta.runs}:
            raise ValueError("执行 ID 重复")
        if {m.message_id for m in self.messages} & {m.message_id for m in delta.messages}:
            raise ValueError("消息 ID 重复")
        return _Records(
            self.sessions + delta.sessions,
            self.runs + delta.runs,
            self.messages + delta.messages,
            self.events + delta.events,
        )


class _Transaction:
    def __init__(
        self,
        snapshot: _History,
        definitions: dict[str, _Definition],
        grants: _Grants,
        records: _Records,
    ) -> None:
        self._records = records
        self._delta = _Records()
        self._capacity: int | None = None
        self._grants = grants
        self._grant_updates: _Grants = {}
        self._grant_reads: set[GrantKey] = set()
        self._snapshot = snapshot
        self._updates: _History = {}
        self._definitions = definitions
        self._agent_updates: dict[str, _Definition] = {}
        self._events: dict[str, AuditEvent] = {}
        self._closed = False

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("事务已结束")

    @property
    def sessions(self) -> SessionStore:
        return self

    @property
    def runs(self) -> RunStore:
        return self

    def list_sessions(self) -> tuple[Session, ...]:
        self._check_open()
        return self._records.sessions + self._delta.sessions

    def list_messages(self) -> tuple[Message, ...]:
        self._check_open()
        return self._records.messages + self._delta.messages

    def list_runs(self) -> tuple[Run, ...]:
        self._check_open()
        return self._records.runs + self._delta.runs

    def list_events(self) -> tuple[RunEvent, ...]:
        self._check_open()
        return self._records.events + self._delta.events

    def insert_session(self, session: Session) -> None:
        if any(s.session_id == session.session_id for s in self.list_sessions()):
            raise ValueError("会话 ID 重复")
        if type(session.version) is not int or session.version < 1:
            raise ValueError("草稿修订无效")
        if self.get_draft(session.agent_id, session.version) is None:
            raise LookupError("草稿修订不存在")
        self._delta = replace(self._delta, sessions=(*self._delta.sessions, session))

    def check_capacity(self, capacity: int) -> None:
        if type(capacity) is not int or capacity < 1:
            raise ValueError("排队容量须为正整数")
        if len(self.list_runs()) >= capacity:
            raise CapacityExceeded("排队容量已满")

    def insert_run(self, run: Run, capacity: int) -> None:
        self.check_capacity(capacity)
        self._capacity = capacity if self._capacity is None else min(self._capacity, capacity)
        if any(r.run_id == run.run_id for r in self.list_runs()):
            raise ValueError("执行 ID 重复")
        if not any(
            s.session_id == run.session_id and s.active_run_id == run.run_id
            for s in self._delta.sessions
        ):
            raise ValueError("未占用会话")
        self._delta = replace(self._delta, runs=(*self._delta.runs, run))

    def append_message(self, message: Message) -> None:
        if any(m.message_id == message.message_id for m in self.list_messages()):
            raise ValueError("消息 ID 重复")
        if not any(
            r.run_id == message.run_id and r.session_id == message.session_id
            for r in self._delta.runs
        ):
            raise ValueError("执行与消息不属于同一会话")
        if (
            type(message.sequence) is not int
            or message.sequence != 1
            or any(m.session_id == message.session_id for m in self._delta.messages)
        ):
            raise ValueError("首问消息序号无效")
        self._delta = replace(self._delta, messages=(*self._delta.messages, message))

    def append_event(self, event: RunEvent) -> None:
        self._check_open()
        if not any(run.run_id == event.run_id for run in self._delta.runs):
            raise LookupError("执行不存在")
        if (
            type(event.sequence) is not int
            or event.sequence != 1
            or any(e.run_id == event.run_id for e in self._delta.events)
        ):
            raise ValueError("首事件序号无效")
        self._delta = replace(self._delta, events=(*self._delta.events, event))

    def merge_submissions(self, current: _Records, grants: _Grants) -> _Records:
        if not self._delta.sessions:
            return current
        if self._capacity is None or len(self._delta.runs) != len(self._delta.sessions):
            raise ValueError("会话须关联执行")
        if len(self._delta.events) != len(self._delta.runs):
            raise ValueError("执行须关联首事件")
        if len(current.runs) + len(self._delta.runs) > self._capacity:
            raise CapacityExceeded("排队容量已满")
        for session in self._delta.sessions:
            key = GrantKey(
                session.principal_kind,
                session.principal_id,
                session.scope,
                session.agent_id,
            )
            grant = grants.get(key)
            if (
                grant is None
                or grant is not self._grants.get(key)
                or not grant.active_at(datetime.now(UTC))
                or AgentAction.DEBUG not in grant.actions
            ):
                raise SubmissionDenied("调试授权已失效")
        return current.merge(self._delta)

    @property
    def agents(self) -> AgentStore:
        return self

    @property
    def grants(self) -> GrantStore:
        return self

    def get_grant(self, key: GrantKey, *, at: datetime | None = None) -> AgentGrant | None:
        self._grant_reads.add(key)
        grant = self.get_grant_record(key)
        now = at if at is not None else datetime.now(UTC)
        return grant if grant is not None and grant.active_at(now) else None

    def get_grant_record(self, key: GrantKey) -> AgentGrant | None:
        self._check_open()
        return self._grant_updates.get(key, self._grants.get(key))

    def save_grant(self, grant: AgentGrant) -> None:
        if self._definition(grant.key.agent_id) is None:
            raise LookupError("Agent 不存在")
        previous = self.get_grant_record(grant.key)
        if previous is not None and previous.grant_id != grant.grant_id:
            raise ValueError("同一授权不能更换 ID")
        self._grant_updates[grant.key] = grant

    @property
    def audit(self) -> AuditStore:
        return self

    @property
    def resources(self) -> ResourceStore:
        return self

    def append(self, event: AuditEvent) -> None:
        self._check_open()
        if event.audit_id in self._events:
            raise ValueError("审计 ID 重复")
        if event.grant_id is not None and not any(
            grant.grant_id == event.grant_id
            and grant.key.scope == event.scope
            and grant.key.agent_id == event.target_id
            and grant.actions == event.granted_actions
            and grant.expires_at == event.grant_expires_at
            and grant.revoked == event.grant_revoked
            for grant in (self._grants | self._grant_updates).values()
        ):
            raise ValueError("授权审计与当前授权不匹配")
        self._events[event.audit_id] = event

    def _definition(self, agent_id: str) -> _Definition | None:
        self._check_open()
        return self._agent_updates.get(agent_id, self._definitions.get(agent_id))

    def insert_agent(self, agent: Agent) -> None:
        if agent.active_plan_id is not None or agent.current_release_seq is not None:
            raise ValueError("创建 Agent 时不能引用方案或发布")
        if self._definition(agent.agent_id) is not None:
            raise ValueError("Agent ID 重复")
        self._agent_updates[agent.agent_id] = _Definition(agent)

    def append_draft(self, draft: Draft) -> None:
        definition = self._definition(draft.agent_id)
        if definition is None:
            raise ValueError("Agent 不存在")
        if draft.version != len(definition.drafts) + 1:
            raise ValueError("草稿修订不连续")
        draft.validate_resources()
        for resource_id, revision in draft.resources:
            versions = self._versions(resource_id)
            if revision > len(versions):
                raise ValueError("资源修订不存在")
        self._agent_updates[draft.agent_id] = replace(
            definition, drafts=(*definition.drafts, draft)
        )

    def get_agent(self, agent_id: str) -> Agent | None:
        definition = self._definition(agent_id)
        return definition.agent if definition is not None else None

    def list_agents(self) -> tuple[Agent, ...]:
        self._check_open()
        definitions = self._definitions | self._agent_updates
        return tuple(definition.agent for definition in definitions.values())

    def get_draft(self, agent_id: str, version: int) -> Draft | None:
        definition = self._definition(agent_id)
        if definition is None or not 1 <= version <= len(definition.drafts):
            return None
        return definition.drafts[version - 1]

    def _versions(self, resource_id: str) -> tuple[ProviderRevision, ...]:
        self._check_open()
        return self._updates.get(resource_id, self._snapshot.get(resource_id, ()))

    def get_provider(self, scope: str, resource_id: str, revision: int) -> ProviderRevision | None:
        versions = self._versions(resource_id)
        if 1 <= revision <= len(versions) and versions[0].scope == scope:
            return versions[revision - 1]
        return None

    def latest_provider(self, scope: str, resource_id: str) -> ProviderRevision | None:
        versions = self._versions(resource_id)
        return versions[-1] if versions and versions[0].scope == scope else None

    def append_provider(self, provider: ProviderRevision) -> None:
        versions = self._versions(provider.resource_id)
        if versions and versions[0].scope != provider.scope:
            raise PermissionError("资源不属于当前范围")
        if provider.revision != len(versions) + 1:
            raise ValueError("资源修订不连续")
        self._updates[provider.resource_id] = (*versions, provider)


class MemoryStorage(AuditedStorage):
    def __init__(self) -> None:
        self._events: dict[str, AuditEvent] = {}
        self._records = _Records()
        self._providers: _History = {}
        self._grants: _Grants = {}
        self._definitions: dict[str, _Definition] = {}
        self._lock = Lock()
        self._closed = False

    @property
    def persistent_audit(self) -> bool:
        return False

    def close(self) -> None:
        with self._lock:
            self._closed = True
            self._providers = {}
            self._grants = {}
            self._definitions = {}
            self._records = _Records()
            self._events.clear()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("内存存储已关闭")

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            self._check_open()
            tx = _Transaction(self._providers, self._definitions, self._grants, self._records)
        try:
            yield tx
            with self._lock:
                self._check_open()
                if not self._events.keys().isdisjoint(tx._events):
                    raise ValueError("审计 ID 重复")
                # 先核对所有写入对象的快照，避免覆盖并发提交的修订。
                for key in tx._updates:
                    if self._providers.get(key) is not tx._snapshot.get(key):
                        raise RuntimeError("资源已被并发修改")
                for key in tx._agent_updates:
                    if self._definitions.get(key) is not tx._definitions.get(key):
                        raise DraftConflict("Agent 已被并发修改")
                if tx._agent_updates:
                    for grant_key in tx._grant_reads:
                        if self._grants.get(grant_key) is not tx._grants.get(grant_key):
                            raise DraftConflict("授权已被并发修改")
                for grant_key in tx._grant_updates:
                    if self._grants.get(grant_key) is not tx._grants.get(grant_key):
                        raise RuntimeError("授权已被并发修改")
                definitions = self._definitions
                providers = self._providers
                if tx._agent_updates:
                    definitions = definitions | tx._agent_updates
                if tx._updates:
                    providers = providers | tx._updates
                grants = self._grants
                if tx._grant_updates:
                    grants = grants | tx._grant_updates
                    if len({grant.grant_id for grant in grants.values()}) != len(grants):
                        raise ValueError("授权 ID 重复")
                self._records = tx.merge_submissions(self._records, grants)
                self._events.update(tx._events)
                self._grants = grants
                self._definitions = definitions
                self._providers = providers
        finally:
            tx._closed = True

    def _read_audit(
        self, scope: str, request_id: str | None, exclude_audit_id: str
    ) -> tuple[AuditEvent, ...]:
        with self._lock:
            self._check_open()
            return tuple(
                event
                for event in self._events.values()
                if event.scope == scope
                and event.audit_id != exclude_audit_id
                and (request_id is None or event.request_id == request_id)
            )
