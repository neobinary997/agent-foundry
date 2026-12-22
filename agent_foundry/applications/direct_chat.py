from collections.abc import Callable
from dataclasses import dataclass

from agent_foundry.framework.authorization import CallContext, PrincipalKind
from agent_foundry.framework.authorization.grants import valid_identifier
from agent_foundry.framework.interfaces.agents import BotBinding

from .debug import DebugRejected, DebugService, DebugSubmission


@dataclass(frozen=True, slots=True)
class DirectChat:
    """由已认证的渠道提供，机器人标识取自可信应用配置。"""

    channel: str
    bot_id: str
    chat_id: str

    def __post_init__(self) -> None:
        if not (
            valid_identifier(self.channel)
            and valid_identifier(self.bot_id)
            and CallContext.valid_identity_field(self.chat_id)
        ):
            raise ValueError("单聊标识无效")


@dataclass(frozen=True, slots=True)
class _Route:
    principal_kind: PrincipalKind
    principal_id: str
    scope: str
    chat: DirectChat

    @classmethod
    def for_caller(cls, context: CallContext, chat: DirectChat) -> "_Route":
        return cls(context.principal_kind, context.principal_id, context.scope, chat)


class ChatDebug:
    """进程内只记单聊与平台会话 ID 的关联，续聊不重新解析机器人当前修订。"""

    def __init__(
        self,
        debug: DebugService,
        resolve: Callable[[CallContext, str], BotBinding],
        deny: Callable[[CallContext, str], None],
    ) -> None:
        self._debug = debug
        self._resolve = resolve
        self._deny = deny
        self._sessions: dict[_Route, list[str]] = {}

    async def start(self, context: CallContext, chat: DirectChat, message: str) -> DebugSubmission:
        try:
            binding = self._resolve(context, chat.bot_id)
        except PermissionError:
            raise DebugRejected(context.request_id, "access_denied") from None
        except LookupError:
            raise DebugRejected(context.request_id, "bot_unavailable") from None
        run = await self._debug.submit(
            context, binding.agent_id, binding.version, message, require_reply=True
        )
        self._sessions.setdefault(_Route.for_caller(context, chat), []).append(run.session_id)
        return run

    async def resume(
        self,
        context: CallContext,
        chat: DirectChat,
        message: str,
        *,
        session_id: str | None = None,
    ) -> DebugSubmission:
        """默认继续最近新建的会话；显式追问旧会话不改变默认目标。"""
        sessions = self._sessions.get(_Route.for_caller(context, chat))
        if not sessions or (session_id is not None and session_id not in sessions):
            self._deny(context, chat.channel)
            raise DebugRejected(context.request_id, "session_unavailable")
        target = sessions[-1] if session_id is None else session_id
        return await self._debug.resume(context, target, message, require_reply=True)
