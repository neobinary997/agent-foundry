from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from threading import Lock

from agent_foundry.framework.audit import AuditedStorage, AuditEvent
from agent_foundry.framework.authorization import AgentGrant, GrantKey
from agent_foundry.framework.interfaces.agents import Agent, AgentStore, Draft, DraftConflict
from agent_foundry.framework.interfaces.grants import GrantStore
from agent_foundry.framework.interfaces.resources import ProviderRevision, ResourceStore
from agent_foundry.framework.interfaces.storage import AuditStore, Transaction

type _Grants = dict[GrantKey, AgentGrant]
type _History = dict[str, tuple[ProviderRevision, ...]]


@dataclass(frozen=True, slots=True)
class _Definition:
    agent: Agent
    drafts: tuple[Draft, ...] = ()


class _Transaction:
    def __init__(
        self, snapshot: _History, definitions: dict[str, _Definition], grants: _Grants
    ) -> None:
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
            self._events.clear()

    def _check_open(self) -> None:
        if self._closed:
            raise RuntimeError("内存存储已关闭")

    @contextmanager
    def transaction(self) -> Iterator[Transaction]:
        with self._lock:
            self._check_open()
            tx = _Transaction(self._providers, self._definitions, self._grants)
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
