from dataclasses import replace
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
from agent_foundry.framework.interfaces.storage import Storage


class AgentCreationDenied(PermissionError):
    def __init__(self, request_id: str) -> None:
        self.request_id = request_id
        super().__init__("缺少 agent.create 权限")


class _EditDenied(PermissionError):
    pass


class _InvalidChanges(ValueError):
    pass


class AgentService:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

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
