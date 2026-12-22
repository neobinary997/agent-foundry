from agent_foundry.framework.audit import (
    AuditAction,
    AuditDecision,
    AuditEvent,
    AuditReason,
    AuditResult,
    append_audit,
    record_audit,
)
from agent_foundry.framework.authorization import AgentAction, CallContext
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.authorization.service import has_agent_action
from agent_foundry.framework.interfaces.agents import BotBinding, Draft
from agent_foundry.framework.interfaces.storage import Storage, Transaction

from .registry import AgentRegistry, DraftConfigurationError


class BotBindings:
    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    @staticmethod
    def _in_scope(tx: Transaction, scope: str, draft: Draft) -> bool:
        return all(tx.resources.get_provider(scope, *ref) is not None for ref in draft.resources)

    def options(self, context: CallContext) -> tuple[tuple[str, str, tuple[int, ...]], ...]:
        if "bot.manage" not in context.permissions:
            self._reject_resolution(context, "bot_bindings", AuditReason.PERMISSION_DENIED)
            raise PermissionError("缺少 bot.manage 权限")
        with self._storage.transaction() as tx:
            options: list[tuple[str, str, tuple[int, ...]]] = []
            for agent in tx.agents.list_agents():
                if not agent.enabled:
                    continue
                versions = []
                for version in tx.agents.list_draft_versions(agent.agent_id):
                    draft = tx.agents.get_draft(agent.agent_id, version)
                    if draft is not None and self._in_scope(tx, context.scope, draft):
                        versions.append(version)
                if versions:
                    options.append((agent.agent_id, agent.name, tuple(versions)))
            return tuple(options)

    def bind(
        self,
        context: CallContext,
        bot_id: str,
        agent_id: str,
        version: int,
        *,
        require_instance: bool = False,
    ) -> None:
        allowed = "bot.manage" in context.permissions
        valid = (
            valid_identifier(bot_id)
            and valid_identifier(agent_id)
            and type(version) is int
            and 1 <= version < 2**63
        )
        target = f"{bot_id}:{agent_id}:{version}" if valid else "bot_bindings"
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                AuditAction.BOT_BIND,
                target,
                decision=AuditDecision.ALLOW if allowed else AuditDecision.DENY,
                reason_code=None if allowed else AuditReason.PERMISSION_DENIED,
            ),
        )
        if not allowed:
            raise PermissionError("缺少 bot.manage 权限")
        try:
            if not valid:
                raise DraftConfigurationError(AuditReason.INVALID_CONFIG, "机器人或草稿修订无效")
            with self._storage.transaction() as tx:
                if require_instance and tx.channels.get_instance(context.scope, bot_id) is None:
                    raise LookupError("渠道实例不存在")
                draft = AgentRegistry(tx.agents).resolve_draft(agent_id, version)
                if not self._in_scope(tx, context.scope, draft):
                    raise LookupError("草稿绑定的资源不属于当前范围")
                tx.agents.save_bot_binding(context.scope, bot_id, BotBinding(agent_id, version))
                append_audit(
                    tx,
                    AuditEvent(context, AuditAction.BOT_BIND, target, result=AuditResult.SUCCESS),
                )
        except Exception as error:
            reason = AuditReason.STORAGE_FAILURE
            if isinstance(error, DraftConfigurationError):
                reason = error.reason
            elif isinstance(error, LookupError):
                reason = AuditReason.NOT_FOUND
            record_audit(
                self._storage.transaction,
                AuditEvent(
                    context,
                    AuditAction.BOT_BIND,
                    target,
                    result=AuditResult.FAILURE,
                    reason_code=reason,
                ),
            )
            raise

    def resolve(self, context: CallContext, bot_id: str) -> BotBinding:
        """仅返回调试目标，实际提交仍由调试入口重新鉴权。"""
        manager = "bot.manage" in context.permissions
        if not valid_identifier(bot_id):
            self._reject_resolution(context, "bot_bindings", AuditReason.INVALID_INPUT)
            raise ValueError("机器人标识无效")
        with self._storage.transaction() as tx:
            binding = tx.agents.get_bot_binding(context.scope, bot_id)
            if binding is not None and (
                manager or has_agent_action(tx.grants, context, binding.agent_id, AgentAction.DEBUG)
            ):
                return binding

        # 无调试权的员工不能通过拒绝原因探测机器人是否已绑定。
        if manager:
            self._reject_resolution(context, bot_id, AuditReason.NOT_FOUND)
            raise LookupError("开发机器人未绑定")
        self._reject_resolution(context, bot_id, AuditReason.PERMISSION_DENIED)
        raise PermissionError("缺少开发机器人调试权限")

    def _reject_resolution(self, context: CallContext, target: str, reason: AuditReason) -> None:
        denied = reason == AuditReason.PERMISSION_DENIED
        record_audit(
            self._storage.transaction,
            AuditEvent(
                context,
                AuditAction.BOT_RESOLVE,
                target,
                decision=AuditDecision.DENY if denied else None,
                result=None if denied else AuditResult.FAILURE,
                reason_code=reason,
            ),
        )
