package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;

import java.util.UUID;

public record InboundMessage(
        String sessionKey,
        SessionSourceType sourceType,
        ChatType chatType,
        Long channelId,
        Long agentId,
        String externalChatId,
        String externalUserId,
        String senderId,
        String senderName,
        String content,
        Long inboundMessageId,
        String sessionTitle,
        Long ownerUserId
) {
    public static String newPlaygroundKey(long agentId) {
        return "PLAYGROUND:" + agentId + ":" + UUID.randomUUID().toString().replace("-", "").substring(0, 16);
    }

    public static String channelSessionKey(Long channelId, Long agentId, ChatType chatType,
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
