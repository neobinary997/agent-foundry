import asyncio
from collections.abc import Callable
from dataclasses import dataclass, replace

from agent_foundry.applications.debug import DebugRejected, DebugResult, DebugService
from agent_foundry.applications.direct_chat import ChatDebug, ChatHistoryUnavailable
from agent_foundry.channels.adapters import ChannelConnection, ChannelEvent
from agent_foundry.channels.identity import (
    DenialReason,
    IdentityRejected,
    IdentitySource,
    resolve_call_context,
)
from agent_foundry.framework.authorization import CallContext

from .receiver import FeishuEventDeduplicator
from .sender import FeishuSendError, failure_notice


@dataclass(frozen=True, slots=True)
class FeishuChat:
    source: IdentitySource[object]
    chats: ChatDebug
    debug: DebugService
    events: FeishuEventDeduplicator
    deny: Callable[[str, str, DenialReason, str, CallContext | None], None]
    delivered: Callable[[CallContext, str, DebugResult | None, bool], None]

    def receive(
        self, event: ChannelEvent, connection: ChannelConnection, active: Callable[[], bool]
    ) -> None:
        identity = event.identity

        def reject(actor: CallContext, reason: DenialReason) -> None:
            self.deny(identity.channel, actor.request_id, reason, identity.application_id, actor)

        try:
            actor = resolve_call_context(self.source, identity)
        except IdentityRejected as error:
            self.deny(
                identity.channel, error.request_id, "unauthenticated", identity.application_id, None
            )
            return
        if not active():
            reject(actor, "permission_denied")
            return
        if not self.events.claim(identity.application_id, event.message.event_id):
            return
        try:
            # 每个 SDK 连接有独立的同步读取线程，顺序处理本实例的消息。
            try:
                result = asyncio.run(self._run(actor, event))
                session_id = result.session_id
            except ChatHistoryUnavailable as error:
                reject(actor, "history_unavailable")
                result = None
                session_id = error.session_id
            recipient = replace(
                resolve_call_context(self.source, identity), request_id=actor.request_id
            )
            if (
                recipient != actor
                or not self.chats.can_deliver(recipient, event.chat, session_id)
                or not active()
            ):
                raise DebugRejected(actor.request_id, "access_denied")
        except IdentityRejected:
            reject(actor, "unauthenticated")
            return
        except DebugRejected as error:
            reject(
                actor, "invalid_input" if error.reason == "invalid_input" else "permission_denied"
            )
            return
        reply: str | None
        if result is None:
            reply = f"原会话历史不可用，请使用 /new 新建会话。参考编号：{actor.request_id}"
        else:
            reply = result.reply if result.status == "COMPLETED" else None
        try:
            connection.send_final(event, reply or failure_notice(actor))
        except FeishuSendError:
            self.delivered(actor, event.chat.bot_id, result, False)
        else:
            if result is not None:
                self.delivered(actor, event.chat.bot_id, result, True)

    async def _run(self, actor: CallContext, event: ChannelEvent) -> DebugResult:
        parts = event.message.text.split(maxsplit=2)
        if parts and parts[0] == "/new":
            message = event.message.text.split(maxsplit=1)
            if len(message) != 2:
                raise DebugRejected(actor.request_id, "invalid_input")
            submission = await self.chats.start(actor, event.chat, message[1])
        elif parts and parts[0] == "/continue":
            if len(parts) != 3:
                raise DebugRejected(actor.request_id, "invalid_input")
            submission = await self.chats.resume(actor, event.chat, parts[2], session_id=parts[1])
        else:
            submission = await self.chats.submit(actor, event.chat, event.message.text)
        return await self.debug.wait(actor, submission.run_id)
