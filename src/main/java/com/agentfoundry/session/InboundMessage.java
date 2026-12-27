package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;

import java.util.UUID;

public sealed interface InboundMessage permits InboundMessage.ChannelInbound, InboundMessage.PlaygroundInbound {

    Long agentId();

    String content();

    ChatType chatType();

    SessionSourceType sourceType();

    String senderName();

    record ChannelInbound(
            Long channelId,
            Long agentId,
            ChatType chatType,
            String externalChatId,
            String senderId,
            String senderName,
            String content,
            Long inboundMessageId
    ) implements InboundMessage {
        @Override
        public SessionSourceType sourceType() {
            return SessionSourceType.CHANNEL;
        }
    }

    record PlaygroundInbound(
            String sessionKey,
            Long agentId,
            Long ownerUserId,
            String senderName,
            String content
    ) implements InboundMessage {
        @Override
        public ChatType chatType() {
            return ChatType.PLAYGROUND;
        }

        @Override
        public SessionSourceType sourceType() {
            return SessionSourceType.PLAYGROUND;
        }
    }

    static String newPlaygroundKey(long agentId) {
        return "PLAYGROUND:" + agentId + ":" + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
    }

    static String channelSessionKey(Long channelId, Long agentId, ChatType chatType,
                                    String senderId, String chatId) {
        String target = switch (chatType) {
            case DM -> senderId;
            case GROUP -> chatId;
            case null, default -> throw new BizException(ErrorCode.BAD_REQUEST, "渠道会话类型无效");
        };
        if (channelId == null || agentId == null || target == null || target.isBlank()) {
            throw new BizException(ErrorCode.BAD_REQUEST, "渠道会话标识不完整");
        }
        return channelId + ":" + agentId + ":" + chatType.name() + ":" + target;
    }
}
