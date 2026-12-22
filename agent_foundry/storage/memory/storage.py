from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from threading import Lock
from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditedStorage,
    AuditEvent,
    AuditReason,
    AuditResult,
)
from agent_foundry.framework.authorization import (
    AgentAction,
    AgentGrant,
    CallContext,
    GrantKey,
    PrincipalKind,
)
from agent_foundry.framework.interfaces.agents import (
    Agent,
    AgentStore,
    BotBinding,
    Draft,
    DraftConflict,
)
from agent_foundry.framework.interfaces.grants import GrantStore
from agent_foundry.framework.interfaces.resources import ProviderRevision, ResourceStore
from agent_foundry.framework.interfaces.storage import AuditStore, Transaction
from agent_foundry.framework.interfaces.submission import (
    CapacityExceeded,
    Message,
    RecoveryMapping,
    Run,
    RunEvent,
    RunStore,
    Session,
    SessionConflict,
    SessionCursor,
    SessionStore,
    SubmissionDenied,
)
from agent_foundry.framework.interfaces.usage import UsageRecord

from .channels import ChannelRecords, MemoryChannels

type _Grants = dict[GrantKey, AgentGrant]
type _History = dict[str, tuple[ProviderRevision, ...]]


@dataclass(frozen=True, slots=True)
class _Definition:
    agent: Agent
    drafts: tuple[Draft, ...] = ()


@dataclass(frozen=True, slots=True)
class _Transition:
    before: Run
    after: Run
    at: datetime


@dataclass(frozen=True, slots=True)
class _Release:
    session: Session
    reply: Message | None
    mapping: RecoveryMapping | None


@dataclass(frozen=True, slots=True)
class _Records:
    sessions: tuple[Session, ...] = ()
    runs: tuple[Run, ...] = ()
    messages: tuple[Message, ...] = ()
    events: dict[str, tuple[RunEvent, ...]] = field(default_factory=dict)
    mappings: tuple[RecoveryMapping, ...] = ()
    session_index: dict[str, int] = field(default_factory=dict)
    run_index: dict[str, int] = field(default_factory=dict)
    activity: dict[tuple[PrincipalKind, str, str], tuple[str, ...]] = field(default_factory=dict)
    messages_by_session: dict[str, tuple[Message, ...]] = field(default_factory=dict)

    def with_messages(self, messages: tuple[Message, ...]) -> "_Records":
        if not messages:
            return self
        index = self.messages_by_session.copy()
        for message in messages:
            key = message.session_id
            index[key] = (*index.get(key, ()), message)
        return replace(self, messages=self.messages + messages, messages_by_session=index)

    def active_count(self) -> int:
        active = {s.active_run_id for s in self.sessions}
        return sum(run.run_id in active for run in self.runs)

    def append(self, event: RunEvent) -> "_Records":
        previous = self.events.get(event.run_id, ())
        if event.sequence != len(previous) + 1:
            raise RuntimeError("执行事件序号冲突")
        if event.kind == "DELTA" and (
            not previous or previous[-1].kind not in ("RUNNING", "DELTA")
        ):
            raise RuntimeError("执行未运行")
        return replace(self, events=self.events | {event.run_id: (*previous, event)})

    def advance(self, change: _Transition) -> "_Records":
        before, after = change.before, change.after
        if before not in self.runs:
            raise RuntimeError("执行状态已变化")
        session = next(s for s in self.sessions if s.session_id == before.session_id)
        if session.active_run_id != before.run_id:
            raise RuntimeError("执行未占用会话")
        sequence = len(self.events[after.run_id]) + 1
        event = RunEvent(after.run_id, sequence, change.at, after.status)
        runs = tuple(after if run == before else run for run in self.runs)
        return replace(self.append(event), runs=runs)

    def consume(self, mapping: RecoveryMapping) -> "_Records":
        if mapping not in self.mappings:
            raise SessionConflict("原生历史已变化")
        return replace(self, mappings=tuple(m for m in self.mappings if m != mapping))

    def release(self, change: _Release) -> "_Records":
        if change.session not in self.sessions:
            raise RuntimeError("会话占用已变化")
        sessions = tuple(
            replace(s, active_run_id=None) if s == change.session else s for s in self.sessions
        )
        mappings = self.mappings if change.mapping is None else (*self.mappings, change.mapping)
        released = replace(self, sessions=sessions, mappings=mappings)
        if change.reply is None:
            return released
        if any(m.message_id == change.reply.message_id for m in self.messages):
            raise ValueError("消息 ID 重复")
        return released.with_messages((change.reply,))

    def claim(self, mapping: RecoveryMapping, run_id: str) -> "_Records":
        session = next((s for s in self.sessions if s.session_id == mapping.session_id), None)
        if session is None or session.active_run_id is not None or mapping not in self.mappings:
            raise SessionConflict("会话已被占用或原生历史已变化")
        claimed = replace(session, active_run_id=run_id)
        return replace(self, sessions=tuple(claimed if s == session else s for s in self.sessions))

    def merge(self, delta: "_Records") -> "_Records":
        session_index = {s.session_id: i for i, s in enumerate(delta.sessions, len(self.sessions))}
        run_index = {r.run_id: i for i, r in enumerate(delta.runs, len(self.runs))}
        if self.session_index.keys() & session_index.keys():
            raise ValueError("会话 ID 重复")
        if self.run_index.keys() & run_index.keys():
            raise ValueError("执行 ID 重复")
        if {m.message_id for m in self.messages} & {m.message_id for m in delta.messages}:
            raise ValueError("消息 ID 重复")
        sessions = self.sessions + delta.sessions
        positions = self.session_index | session_index
        activity = self.activity.copy()
        for run in delta.runs:
            session = sessions[positions[run.session_id]]
            owner = (session.principal_kind, session.principal_id, session.scope)
            activity[owner] = (*activity.get(owner, ()), session.session_id)
        return replace(
            self,
            activity=activity,
            session_index=positions,
            run_index=self.run_index | run_index,
            sessions=sessions,
            runs=self.runs + delta.runs,
            events=self.events | delta.events,
        ).with_messages(delta.messages)


class _Transaction:
    def __init__(
        self,
        snapshot: _History,
        definitions: dict[str, _Definition],
        grants: _Grants,
        records: _Records,
        bindings: dict[tuple[str, str], BotBinding],
        channels: ChannelRecords,
        usage: tuple[UsageRecord, ...],
    ) -> None:
        self._usage = usage
        self._usage_updates: tuple[UsageRecord, ...] = ()
        self.channels = MemoryChannels(self, channels)
        self._bindings = bindings
        self._binding_updates: dict[tuple[str, str], BotBinding] = {}
        self._records = records
        self._delta = _Records()
        self._claims: dict[str, RecoveryMapping] = {}
        self._changes: list[_Transition | RunEvent] = []
        self._consumed: dict[str, RecoveryMapping] = {}
        self._releases: dict[str, _Release] = {}
        self._capacity: int | None = None
        self._actors: dict[str, CallContext] = {}
        self._grants = grants
        self._grant_updates: _Grants = {}
        self._grant_reads: set[GrantKey] = set()
        self._event_read = False
        self._snapshot = snapshot
        self._updates: _History = {}
        self._definitions = definitions
        self._agent_updates: dict[str, _Definition] = {}
        self._events: dict[str, AuditEvent] = {}
        self._closed = False

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("事务已结束")

    def list_usage(self, run_id: str) -> tuple[UsageRecord, ...]:
        self._check_open()
        return tuple(r for r in self._usage + self._usage_updates if r.run_id == run_id)

    def append_usage(self, record: UsageRecord) -> None:
        self._check_open()
        if self.get_run(record.run_id) is None:
            raise LookupError("执行不存在")
        if record.should_append_to(self.list_usage(record.run_id)):
            if any(r.usage_id == record.usage_id for r in self._usage + self._usage_updates):
                raise ValueError("用量 ID 重复")
            self._usage_updates += (record,)

    @property
    def sessions(self) -> SessionStore:
        return self

    @property
    def runs(self) -> RunStore:
        return self

    def get_session(self, session_id: str) -> Session | None:
        self._check_open()
        index = self._records.session_index.get(session_id)
        if index is not None:
            return self._records.sessions[index]
        return next((s for s in self._delta.sessions if s.session_id == session_id), None)

    def claim_session(self, mapping: RecoveryMapping, run_id: str) -> None:
        self._check_open()
        if run_id in self._claims or any(r.run_id == run_id for r in self.list_runs()):
            raise ValueError("执行 ID 重复")
        self._records = self._records.claim(mapping, run_id)
        self._claims[run_id] = mapping

    def consume_mapping(self, session_id: str, run_id: str) -> None:
        run = self._expect_run(run_id, "RUNNING")
        mapping = self.get_recovery_mapping(session_id)
        if (
            run.session_id != session_id
            or mapping is None
            or not any(
                isinstance(change, _Transition) and change.after == run for change in self._changes
            )
        ):
            raise ValueError("须随本轮启动使用原生映射")
        self._records = self._records.consume(mapping)
        self._consumed[run_id] = mapping

    def get_recovery_mapping(self, session_id: str) -> RecoveryMapping | None:
        self._check_open()
        return next((m for m in self._records.mappings if m.session_id == session_id), None)

    def recent_sessions(
        self, kind: PrincipalKind, principal_id: str, scope: str, cursor: SessionCursor | None
    ) -> Iterator[tuple[Session, SessionCursor]]:
        self._check_open()
        activity = self._records.activity.get((kind, principal_id, scope), ())
        snapshot = len(activity) if cursor is None else min(cursor.snapshot, len(activity))
        seen: set[str] = set()
        for position in range(snapshot, 0, -1):
            session_id = activity[position - 1]
            if session_id in seen:
                continue
            seen.add(session_id)
            if cursor is None or position < cursor.before:
                session = self._records.sessions[self._records.session_index[session_id]]
                yield session, SessionCursor(snapshot, position)

    def list_sessions(self) -> tuple[Session, ...]:
        self._check_open()
        return self._records.sessions + self._delta.sessions

    def message_page(self, session_id: str, after_sequence: int, limit: int) -> tuple[Message, ...]:
        self._check_open()
        messages = self._records.messages_by_session.get(
            session_id, ()
        ) + self._delta.messages_by_session.get(session_id, ())
        return messages[after_sequence : after_sequence + limit]

    def list_messages(self) -> tuple[Message, ...]:
        self._check_open()
        return self._records.messages + self._delta.messages

    def recoverable_runs(self) -> tuple[Run, ...]:
        # 内存实例没有前一执行者遗留的会话。
        self._check_open()
        return ()

    def list_runs(self) -> tuple[Run, ...]:
        self._check_open()
        return self._records.runs + self._delta.runs

    def list_events(self) -> tuple[RunEvent, ...]:
        self._check_open()
        return tuple(
            event
            for records in (self._records, self._delta)
            for events in records.events.values()
            for event in events
        )

    def get_run(self, run_id: str) -> Run | None:
        self._check_open()
        index = self._records.run_index.get(run_id)
        if index is not None:
            return self._records.runs[index]
        return next((r for r in self._delta.runs if r.run_id == run_id), None)

    def _run_events(self, run_id: str) -> tuple[RunEvent, ...]:
        self._check_open()
        self._event_read = True
        return self._records.events.get(run_id) or self._delta.events.get(run_id, ())

    def event_page(self, run_id: str, after_sequence: int, limit: int) -> tuple[RunEvent, ...]:
        return self._run_events(run_id)[after_sequence : after_sequence + limit]

    def get_event(self, run_id: str, sequence: int) -> RunEvent | None:
        events = self._run_events(run_id)
        return events[sequence - 1] if 0 < sequence <= len(events) else None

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
        if self._records.active_count() + len(self._delta.runs) >= capacity:
            raise CapacityExceeded("排队容量已满")

    def insert_run(self, run: Run, capacity: int, actor: CallContext) -> None:
        if type(run) is not Run or run.status != "PENDING":
            raise ValueError("只能提交 PENDING 执行")
        self.check_capacity(capacity)
        self._capacity = capacity if self._capacity is None else min(self._capacity, capacity)
        if any(r.run_id == run.run_id for r in self.list_runs()):
            raise ValueError("执行 ID 重复")
        if not any(
            s.session_id == run.session_id and s.active_run_id == run.run_id
            for s in self.list_sessions()
        ):
            raise ValueError("未占用会话")
        self._actors[run.run_id] = actor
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
            or message.role != "user"
            or message.sequence
            != 1 + len(self._records.messages_by_session.get(message.session_id, ()))
            or any(m.session_id == message.session_id for m in self._delta.messages)
        ):
            raise ValueError("用户消息序号无效")
        self._delta = self._delta.with_messages((message,))

    def append_event(self, event: RunEvent) -> None:
        self._check_open()
        if not any(run.run_id == event.run_id for run in self._delta.runs):
            raise LookupError("执行不存在")
        if (
            type(event.sequence) is not int
            or event.sequence != 1
            or event.run_id in self._delta.events
        ):
            raise ValueError("首事件序号无效")
        self._delta = self._delta.append(event)

    def _expect_run(self, run_id: str, *expected: str) -> Run:
        self._check_open()
        for run in self._records.runs:
            if run.run_id == run_id:
                if run.status not in expected:
                    raise RuntimeError("执行状态已变化")
                return run
        raise LookupError("执行不存在")

    def _stage(self, change: _Transition) -> None:
        self._records = self._records.advance(change)
        self._changes.append(change)

    def start_run(self, run_id: str, at: datetime) -> None:
        run = self._expect_run(run_id, "PENDING")
        self._stage(_Transition(run, replace(run, started_at=at), at))

    def append_fragment(self, run_id: str, at: datetime, text: str | None) -> None:
        self._expect_run(run_id, "RUNNING")
        event = RunEvent(run_id, len(self._records.events[run_id]) + 1, at, "DELTA", text)
        self._records = self._records.append(event)
        self._changes.append(event)

    def finish_run(
        self,
        run_id: str,
        at: datetime,
        *,
        error_code: AuditReason | None = None,
        model: str | None = None,
    ) -> None:
        if error_code is not None and not isinstance(error_code, AuditReason):
            raise ValueError("无效的执行错误类别")
        if error_code == AuditReason.CANCELLED:
            run = self._expect_run(run_id, "PENDING", "RUNNING")
        else:
            expected = "PENDING" if error_code == AuditReason.QUEUE_TIMEOUT else "RUNNING"
            run = self._expect_run(run_id, expected)
        self._stage(
            _Transition(
                run, replace(run, ended_at=at, error_code=error_code, model=model or run.model), at
            )
        )

    def release_session(
        self,
        session_id: str,
        run_id: str,
        *,
        reply: str | None,
        mapping: RecoveryMapping | None,
    ) -> None:
        self._check_open()
        run = next(
            (
                c.after
                for c in self._changes
                if isinstance(c, _Transition)
                and c.after.run_id == run_id
                and c.after.ended_at is not None
            ),
            None,
        )
        if run is None:
            run = self._expect_run(run_id, "CANCELLED", "TIMEOUT")
            if not run.defers_session_release:
                raise ValueError("执行未进入清理阶段")
        if run.ended_at is None or run.session_id != session_id:
            raise ValueError("释放会话须与本轮终态一起提交")
        session = next(s for s in self._records.sessions if s.session_id == session_id)
        if session.active_run_id != run_id:
            raise RuntimeError("执行未占用会话")
        if run.error_code is not None and (reply is not None or mapping is not None):
            raise ValueError("失败执行只能记录错误类别")
        if mapping is not None and (
            mapping.session_id != run.session_id
            or mapping.engine != run.engine
            or not mapping.native_session_id
            or not mapping.history_ref
        ):
            raise ValueError("原生历史与执行不匹配")
        message = None
        if reply is not None:
            sequence = 1 + len(self._records.messages_by_session.get(session_id, ()))
            message = Message(
                uuid4().hex, session_id, run_id, sequence, reply, run.ended_at, "assistant"
            )
        release = _Release(session, message, mapping)
        self._records = self._records.release(release)
        self._releases[run_id] = release

    def merge_submissions(self, current: _Records, grants: _Grants) -> _Records:
        for change in self._changes:
            if isinstance(change, RunEvent):
                current = current.append(change)
                continue
            current = current.advance(change)
            if change.after.status == "RUNNING":
                mapping = self._consumed.get(change.after.run_id)
                if mapping is not None:
                    current = current.consume(mapping)
                elif any(m.session_id == change.after.session_id for m in current.mappings):
                    raise ValueError("启动追问时须使用原生映射")
            if (
                change.after.ended_at is not None
                and not change.after.defers_session_release
                and change.after.run_id not in self._releases
            ):
                raise ValueError("执行终态须与会话释放一起提交")
        for release in self._releases.values():
            current = current.release(release)
        if not self._delta.sessions and not self._claims:
            return current
        for run_id, mapping in self._claims.items():
            current = current.claim(mapping, run_id)
        if self._capacity is None or len(self._delta.runs) != len(self._delta.sessions) + len(
            self._claims
        ):
            raise ValueError("会话须关联执行")
        if len(self._delta.events) != len(self._delta.runs):
            raise ValueError("执行须关联首事件")
        active = current.active_count()
        if active + len(self._delta.runs) > self._capacity:
            raise CapacityExceeded("排队容量已满")
        for run in self._delta.runs:
            session = self.get_session(run.session_id)
            if session is None or session.active_run_id != run.run_id:
                raise ValueError("执行未占用会话")
            # 管理员追问时，提交权限来自实际操作者，会话仍归原员工。
            actor = self._actors[run.run_id]
            if not session.allows_actor(actor):
                raise SubmissionDenied("无权访问会话")
            if AgentAction.DEBUG.covers_all_agents(actor):
                continue
            key = GrantKey(actor.principal_kind, actor.principal_id, actor.scope, session.agent_id)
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
        grant = self.get_grant_record(key)
        now = at if at is not None else datetime.now(UTC)
        if grant is None or not grant.active_at(now):
            return None
        # 列表会探测多个 Agent。只复核实际取得的授权，已过滤的失效授权不阻断其他会话。
        self._grant_reads.add(key)
        return grant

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

    def get_bot_binding(self, scope: str, bot_id: str) -> BotBinding | None:
        self._check_open()
        key = (scope, bot_id)
        return self._binding_updates.get(key, self._bindings.get(key))

    def save_bot_binding(self, scope: str, bot_id: str, binding: BotBinding) -> None:
        if self.get_draft(binding.agent_id, binding.version) is None:
            raise ValueError("草稿修订不存在")
        self._binding_updates[scope, bot_id] = binding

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

    def list_draft_versions(self, agent_id: str) -> tuple[int, ...]:
        definition = self._definition(agent_id)
        return tuple(sorted(draft.version for draft in definition.drafts)) if definition else ()

    def get_draft(self, agent_id: str, version: int) -> Draft | None:
        definition = self._definition(agent_id)
        if definition is None or not 1 <= version <= len(definition.drafts):
            return None
        return definition.drafts[version - 1]

    def _versions(self, resource_id: str) -> tuple[ProviderRevision, ...]:
        self._check_open()
        return self._updates.get(resource_id, self._snapshot.get(resource_id, ()))

    def list_providers(self, scope: str) -> tuple[ProviderRevision, ...]:
        self._check_open()
        providers = self._snapshot | self._updates
        return tuple(
            version
            for key in sorted(providers)
            for version in providers[key]
            if version.scope == scope
        )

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
        self._usage: tuple[UsageRecord, ...] = ()
        self._providers: _History = {}
        self._grants: _Grants = {}
        self._definitions: dict[str, _Definition] = {}
        self._bindings: dict[tuple[str, str], BotBinding] = {}
        self._channels = ChannelRecords()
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
            self._bindings = {}
            self._channels = ChannelRecords()
            self._records = _Records()
            self._usage = ()
            self._events.clear()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("内存存储已关闭")

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            self._check_open()
            tx = _Transaction(
                self._providers,
                self._definitions,
                self._grants,
                self._records,
                self._bindings,
                self._channels,
                self._usage,
            )
        try:
            yield tx
            with self._lock:
                self._check_open()
                if not self._events.keys().isdisjoint(tx._events):
                    raise ValueError("审计 ID 重复")
                # 先核对所有写入对象的快照，避免覆盖并发提交的修订。
                for binding_key in tx._binding_updates:
                    if self._bindings.get(binding_key) is not tx._bindings.get(binding_key):
                        raise RuntimeError("机器人绑定已被并发修改")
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
                if tx._event_read or any(
                    event.action
                    in (
                        AuditAction.RUN_CANCEL,
                        AuditAction.RUN_GET,
                        AuditAction.RUN_WAIT,
                        AuditAction.SESSION_GET,
                        AuditAction.SESSION_MESSAGES,
                        AuditAction.SESSION_RUNS,
                        AuditAction.RUN_LOOKUP,
                        AuditAction.SESSION_LIST,
                    )
                    and event.result == AuditResult.SUCCESS
                    for event in tx._events.values()
                ):
                    for grant_key in tx._grant_reads:
                        current = grants.get(grant_key)
                        if (
                            current is None
                            or current is not tx._grants.get(grant_key)
                            or not current.active_at(datetime.now(UTC))
                        ):
                            raise SubmissionDenied("调试授权已失效")
                usage = self._usage
                for record in tx._usage_updates:
                    if record.should_append_to(
                        tuple(r for r in usage if r.run_id == record.run_id)
                    ):
                        if any(r.usage_id == record.usage_id for r in usage):
                            raise ValueError("用量 ID 重复")
                        usage += (record,)
                channels = tx.channels.merge(self._channels)
                self._records = tx.merge_submissions(self._records, grants)
                self._usage = usage
                self._channels = channels
                self._events.update(tx._events)
                self._grants = grants
                self._definitions = definitions
                self._providers = providers
                if tx._binding_updates:
                    self._bindings = self._bindings | tx._binding_updates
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
