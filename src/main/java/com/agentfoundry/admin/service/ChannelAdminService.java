package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.ChannelView;
import com.agentfoundry.admin.dto.InboxView;
import com.agentfoundry.admin.dto.PageResult;
import com.agentfoundry.admin.dto.SaveChannelRequest;
import com.agentfoundry.channel.ChannelChanged;
import com.agentfoundry.channel.ChannelCredentials;
import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.common.exception.ErrorCode;
import com.agentfoundry.persistence.entity.ChannelEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.ChannelMapper;
import com.agentfoundry.persistence.mapper.ChannelInboxMapper;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Set;

@Service
public class ChannelAdminService {
    private static final Set<String> INBOX_STATUSES = Set.of("PENDING_AGENT", "QUEUED", "PROCESSING",
            "COMPLETED", "FAILED", "EXPIRED", "IGNORED");
    private final ChannelMapper channels;
    private final ChannelInboxMapper inbox;
    private final AgentMapper agents;
    private final CryptoService crypto;
    private final ObjectMapper json;
    private final ApplicationEventPublisher events;

    public ChannelAdminService(ChannelMapper channels, AgentMapper agents, CryptoService crypto,
                               ObjectMapper json, ApplicationEventPublisher events, ChannelInboxMapper inbox) {
        this.inbox = inbox;
        this.channels = channels;
        this.agents = agents;
        this.crypto = crypto;
        this.json = json;
        this.events = events;
    }

    public List<ChannelView> list(String keyword, Boolean enabled) {
        return channels.findAll(trimToNull(keyword), enabled).stream().map(ChannelView::from).toList();
    }

    public ChannelView getById(Long id) {
        return ChannelView.from(requireChannel(id));
    }

    public PageResult<InboxView> listInbox(long channelId, String status, int page, int pageSize) {
        requireChannel(channelId);
        String filter = status == null || status.isBlank() ? null : status.trim();
        if (filter != null && !INBOX_STATUSES.contains(filter)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "收件箱状态无效");
        }
        if (page < 1 || pageSize < 1 || pageSize > 100) {
            throw new BizException(ErrorCode.BAD_REQUEST, "分页参数无效");
        }
        List<InboxView> items = inbox.list(channelId, filter, pageSize, (long) (page - 1) * pageSize).stream()
                .map(InboxView::from)
                .toList();
        return new PageResult<>(items, inbox.count(channelId, filter), page, pageSize);
    }

    @Transactional
    public ChannelView create(SaveChannelRequest request) {
        validate(request, null);
        ChannelCredentials credentials = new ChannelCredentials(trimToNull(request.appId()), trimToNull(request.appSecret()));
        boolean enabled = Boolean.TRUE.equals(request.enabled());
        validateCredentials(credentials, enabled);
        ChannelEntity channel = new ChannelEntity();
        channel.setName(request.name().trim());
        channel.setType("FEISHU");
        channel.setAgentId(request.agentId());
        channel.setEnabled(enabled);
        channel.setRuntimeStatus("STOPPED");
        channel.setConfigEncrypted(crypto.encrypt(json.writeValueAsString(credentials)));
        channel.setConfigSummary(summary(credentials.appId()));
        channels.insert(channel);
        publish(channel.getId(), false, request.pendingAction());
        return getById(channel.getId());
    }

    @Transactional
    public ChannelView update(Long id, SaveChannelRequest request) {
        ChannelEntity channel = requireChannel(id);
        validate(request, id);
        ChannelCredentials old = readCredentials(channel);
        String appId = trimToNull(request.appId());
        String appSecret = trimToNull(request.appSecret());
        ChannelCredentials credentials = new ChannelCredentials(appId == null ? old.appId() : appId,
                appSecret == null ? old.appSecret() : appSecret);
        boolean enabled = request.enabled() == null ? Boolean.TRUE.equals(channel.getEnabled()) : request.enabled();
        validateCredentials(credentials, enabled);
        boolean changed = !java.util.Objects.equals(old, credentials);
        channel.setName(request.name().trim());
        channel.setAgentId(request.agentId());
        channel.setEnabled(enabled);
        if (changed) {
            channel.setConfigEncrypted(crypto.encrypt(json.writeValueAsString(credentials)));
            channel.setConfigSummary(summary(credentials.appId()));
        }
        channels.update(channel);
        publish(id, changed, request.pendingAction());
        return getById(id);
    }

    @Transactional
    public ChannelView toggleEnabled(Long id, boolean enabled, SaveChannelRequest.PendingAction action) {
        ChannelEntity channel = requireChannel(id);
        if (enabled) {
            validateCredentials(readCredentials(channel), true);
        }
        channels.updateEnabled(id, enabled);
        publish(id, false, action);
        return getById(id);
    }

    @Transactional
    public ChannelView restart(Long id) {
        ChannelEntity channel = requireChannel(id);
        if (!Boolean.TRUE.equals(channel.getEnabled())) {
            throw new BizException(ErrorCode.CONFLICT, "请先启用渠道");
        }
        validateCredentials(readCredentials(channel), true);
        publish(id, true, null);
        return getById(id);
    }

    @Transactional
    public void delete(Long id) {
        ChannelEntity channel = requireChannel(id);
        if (Boolean.TRUE.equals(channel.getEnabled()) || channels.countUnprocessed(id) > 0) {
            throw new BizException(ErrorCode.CONFLICT, "请先停用渠道并处理未完成消息");
        }
        channels.deleteById(id);
        publish(id, false, null);
    }

    private void validate(SaveChannelRequest request, Long id) {
        if (!"FEISHU".equals(request.type())) {
            throw new BizException(ErrorCode.BAD_REQUEST, "仅支持 FEISHU 渠道");
        }
        ChannelEntity duplicate = channels.findByName(request.name().trim());
        if (duplicate != null && !duplicate.getId().equals(id)) {
            throw new BizException(ErrorCode.CONFLICT, "渠道名称已存在");
        }
        if (request.agentId() != null && agents.findById(request.agentId()) == null) {
            throw new BizException(ErrorCode.BAD_REQUEST, "绑定的 Agent 不存在");
        }
    }

    private ChannelCredentials readCredentials(ChannelEntity channel) {
        return json.readValue(crypto.decrypt(channel.getConfigEncrypted()), ChannelCredentials.class);
    }

    private void validateCredentials(ChannelCredentials credentials, boolean enabled) {
        if (enabled && (trimToNull(credentials.appId()) == null || trimToNull(credentials.appSecret()) == null)) {
            throw new BizException(ErrorCode.BAD_REQUEST, "启用渠道前请填写 App ID 和 App Secret");
        }
    }

    private ChannelEntity requireChannel(Long id) {
        ChannelEntity channel = channels.findById(id);
        if (channel == null) {
            throw new BizException(ErrorCode.NOT_FOUND, "渠道不存在");
        }
        return channel;
    }

    private void publish(Long id, boolean restart, SaveChannelRequest.PendingAction action) {
        if (action == SaveChannelRequest.PendingAction.IGNORE) {
            // 与绑定操作一起提交，避免重连成功后先补跑再忽略。
            inbox.expire(id);
            inbox.ignorePending(id);
        }
        events.publishEvent(new ChannelChanged(id, restart));
    }

    private String summary(String appId) {
        if (appId == null) {
            return null;
        }
        return appId.length() > 8 ? appId.substring(0, 4) + "****" + appId.substring(appId.length() - 4) : "****";
    }

    private String trimToNull(String value) {
        return value == null || value.isBlank() ? null : value.trim();
    }
}
