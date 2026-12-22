from dataclasses import dataclass, replace
from uuid import uuid4

from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    record_audit,
)
from agent_foundry.framework.authorization import AgentAction, CallContext, GrantKey
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.authorization.service import has_agent_action
from agent_foundry.framework.interfaces.agents import Agent, Draft, DraftChanges, DraftConflict
from agent_foundry.framework.interfaces.storage import Storage, Transaction


class AgentCreationDenied(PermissionError):
    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        super().__init__("缺少 agent.create 权限")


class _EditDenied(PermissionError):
    pass


class _InvalidChanges(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ModelChoice:
    resource_id: str
    revision: int
    name: str
    protocol: str
    model: str
    enabled: bool


@dataclass(frozen=True, slots=True)
class DraftOverview:
    name: str
    versions: tuple[int, ...]
    draft: Draft
    models: tuple[ModelChoice, ...]


class AgentService:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    @staticmethod
    def _versions(tx: Transaction, context: CallContext, agent_id: str) -> tuple[int, ...]:
        versions = []
        for version in tx.agents.list_draft_versions(agent_id):
            draft = tx.agents.get_draft(agent_id, version)
            if draft and all(
                tx.resources.get_provider(context.scope, *ref) is not None
                for ref in draft.resources
            ):
                versions.append(version)
        return tuple(versions)

    def _authorize_read(self, context: CallContext, agent_id: str | None = None) -> None:
        if agent_id is None:
            allowed = AgentAction.EDIT.covers_all_agents(context)
        else:
            with self._storage.transaction() as tx:
                allowed = has_agent_action(tx.grants, context, agent_id, AgentAction.EDIT)
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                AuditAction.DRAFT_READ,
                agent_id or "drafts",
                decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
            ),
        )
        if not allowed:
            raise PermissionError("缺少草稿编辑权限")

    def list_drafts(self, context: CallContext) -> tuple[tuple[str, str, tuple[int, ...]], ...]:
        self._authorize_read(context)
        with self._storage.transaction() as tx:
            return tuple(
                (agent.agent_id, agent.name, versions)
                for agent in tx.agents.list_agents()
                if agent.enabled and (versions := self._versions(tx, context, agent.agent_id))
            )

    def list_debuggable(self, context: CallContext) -> tuple[tuple[str, str, tuple[int, ...]], ...]:
        # 只列出本人能调试的版本，不能通过此入口读取指令和模型配置。
        record_audit(
            self._storage.transaction,
            AuditEvent(context, AuditAction.DRAFT_READ, "debuggable", decision=AuditDecision.ALLOW),
        )
        with self._storage.transaction() as tx:
            return tuple(
                (agent.agent_id, agent.name, versions)
                for agent in tx.agents.list_agents()
                if agent.enabled
                and has_agent_action(tx.grants, context, agent.agent_id, AgentAction.DEBUG)
                and (versions := self._versions(tx, context, agent.agent_id))
            )

    def read_draft(self, context: CallContext, agent_id: str, version: int) -> DraftOverview:
        self._authorize_read(context, agent_id)
        with self._storage.transaction() as tx:
            agent = tx.agents.get_agent(agent_id)
            draft = tx.agents.get_draft(agent_id, version)
            versions = self._versions(tx, context, agent_id)
            if not agent or not agent.enabled or not draft or version not in versions:
                raise LookupError("草稿版本不可用")
            # 编辑者只获得绑定所需的模型信息，不暴露服务地址和凭据引用。
            models = tuple(
                ModelChoice(
                    p.resource_id, p.revision, p.name, p.config.protocol, p.config.model, p.enabled
                )
                for p in tx.resources.list_providers(context.scope)
            )
            return DraftOverview(agent.name, versions, draft, models)

    def create_agent(self, name: str, context: CallContext) -> Draft:
        if AuditAction.AGENT_CREATE not in context.permissions:
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    action=AuditAction.AGENT_CREATE,
                    target_id="agents",
                    decision=AuditDecision.DENY,
                    reason_code=AuditReason.PERMISSION_DENIED,
                ),
            )
            raise AgentCreationDenied(context.request_id)

        if not isinstance(name, str) or not name.strip():
            self._record_failure(context, "agents", AuditReason.INVALID_CONFIG)
            raise ValueError("Agent 名称不能为空")

        agent = Agent(agent_id=uuid4().hex, name=name)
        draft = Draft(agent_id=agent.agent_id, version=1)
        try:
            with self._storage.transaction() as tx:
                tx.agents.insert_agent(agent)
                tx.agents.append_draft(draft)
                tx.audit.append(
                    AuditEvent(
                        context,
                        AuditAction.AGENT_CREATE,
                        agent.agent_id,
                        result=AuditResult.SUCCESS,
                    )
                )
        except Exception:
            self._record_failure(context, agent.agent_id, AuditReason.STORAGE_FAILURE)
            raise
        return draft

    def _record_failure(
        self,
        context: CallContext,
        target_id: str,
        reason: AuditReason,
        action: AuditAction = AuditAction.AGENT_CREATE,
    ) -> None:
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                action,
                target_id,
                result=AuditResult.FAILURE,
                reason_code=reason,
            ),
        )

    def save_draft(self, draft: Draft, changes: DraftChanges, context: CallContext) -> Draft:
        target = "drafts"
        try:
            if not isinstance(draft, Draft) or not valid_identifier(draft.agent_id):
                raise _InvalidChanges("草稿标识无效")
            target = draft.agent_id
            if type(draft.version) is not int or draft.version < 1:
                raise _InvalidChanges("草稿修订无效")
            key = GrantKey(context.principal_kind, context.principal_id, context.scope, target)
            with self._storage.transaction() as tx:
                allowed = has_agent_action(tx.grants, context, target, AgentAction.EDIT)
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.DRAFT_SAVE,
                    target,
                    decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                    reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
                ),
            )
            if allowed:
                return self._append_revision(draft.version, changes, key, context)
        except Exception as error:
            reason = AuditReason.STORAGE_FAILURE
            if isinstance(error, DraftConflict):
                reason = AuditReason.CONFLICT
            elif isinstance(error, _EditDenied):
                reason = AuditReason.PERMISSION_DENIED
            elif isinstance(error, _InvalidChanges):
                reason = AuditReason.INVALID_CONFIG
            elif isinstance(error, LookupError):
                reason = AuditReason.NOT_FOUND
            self._record_failure(context, target, reason, AuditAction.DRAFT_SAVE)
            raise
        raise PermissionError("缺少 agent.edit 授权")

    def _append_revision(
        self, version: int, changes: DraftChanges, key: GrantKey, context: CallContext
    ) -> Draft:
        if not isinstance(changes, dict):
            raise _InvalidChanges("草稿变更字段无效")
        patch = changes.copy()
        if not patch or set(patch) - {
            "instructions",
            "engine",
            "resources",
            "application_revision",
        }:
            raise _InvalidChanges("草稿变更字段无效")
        for field in ("instructions", "engine", "application_revision"):
            value = patch.get(field)
            if value is None:
                continue
            if not isinstance(value, str):
                raise _InvalidChanges("草稿变更类型无效")
            try:
                value.encode("utf-8")
            except UnicodeEncodeError as error:
                raise _InvalidChanges("草稿变更包含无效字符") from error
        with self._storage.transaction() as tx:
            # 决定审计独立提交，写入前仍需核对当前授权。
            if not has_agent_action(tx.grants, context, key.agent_id, AgentAction.EDIT):
                raise _EditDenied("缺少 agent.edit 授权")
            stored = tx.agents.get_draft(key.agent_id, version)
            if stored is None:
                raise LookupError("草稿不存在")
            if tx.agents.get_draft(key.agent_id, version + 1) is not None:
                raise DraftConflict("草稿已被并发修改")
            updated = replace(
                stored,
                version=stored.version + 1,
                instructions=patch.get("instructions", stored.instructions),
                engine=patch.get("engine", stored.engine),
                resources=patch.get("resources", stored.resources),
                application_revision=patch.get("application_revision", stored.application_revision),
            )
            try:
                updated.validate_resources()
            except ValueError as error:
                raise _InvalidChanges("资源绑定无效") from error
            for resource_id, revision in updated.resources:
                if tx.resources.get_provider(context.scope, resource_id, revision) is None:
                    raise LookupError("资源修订不存在或不属于当前范围")
            tx.agents.append_draft(updated)
            tx.audit.append(
                AuditEvent(
                    context, AuditAction.DRAFT_SAVE, key.agent_id, result=AuditResult.SUCCESS
                )
            )
        return updated
