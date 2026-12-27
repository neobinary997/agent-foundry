package com.agentfoundry.admin.service;

import com.agentfoundry.admin.dto.SaveChannelRequest;
import com.agentfoundry.channel.ChannelChanged;
import com.agentfoundry.common.crypto.CryptoService;
import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.persistence.entity.ChannelEntity;
import com.agentfoundry.persistence.entity.ChannelInboxEntity;
import com.agentfoundry.persistence.mapper.AgentMapper;
import com.agentfoundry.persistence.mapper.ChannelMapper;
import com.agentfoundry.persistence.mapper.ChannelInboxMapper;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.context.ApplicationEventPublisher;
import tools.jackson.databind.ObjectMapper;

import java.util.Base64;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

class ChannelAdminServiceTest {
    private final ChannelMapper channels = mock(ChannelMapper.class);
    private final ChannelInboxMapper inbox = mock(ChannelInboxMapper.class);
    private final AgentMapper agents = mock(AgentMapper.class);
    private final ApplicationEventPublisher events = mock(ApplicationEventPublisher.class);
    private final CryptoService crypto = new CryptoService(Base64.getEncoder().encodeToString(new byte[32]));
    private final ObjectMapper json = new ObjectMapper();
    private ChannelAdminService service;

    @BeforeEach
    void setUp() {
        service = new ChannelAdminService(channels, agents, crypto, json, events, inbox);
    }

    @Test
    void createsDisabledChannelWithEncryptedCredentials() {
        when(channels.findById(1L)).thenAnswer(invocation -> saved[0]);
        when(channels.insert(any())).thenAnswer(invocation -> {
            ChannelEntity entity = invocation.getArgument(0);
            entity.setId(1L);
            saved[0] = entity;
            return 1;
        });
        var view = service.create(new SaveChannelRequest("测试", "FEISHU", null, "cli_example", "test-secret",
                null, SaveChannelRequest.PendingAction.REPLAY));
        assertFalse(view.enabled());
        assertFalse(saved[0].getConfigEncrypted().contains("test-secret"));
        assertTrue(crypto.decrypt(saved[0].getConfigEncrypted()).contains("test-secret"));
        assertFalse(view.configSummary().contains("cli_example"));
        verify(events).publishEvent(new ChannelChanged(1L, false));
    }

    private final ChannelEntity[] saved = new ChannelEntity[1];

    @Test
    void updatingWithBlankSecretPreservesCredentials() {
        ChannelEntity entity = new ChannelEntity();
        entity.setId(1L);
        entity.setName("测试");
        entity.setEnabled(false);
        String ciphertext = crypto.encrypt("{\"appId\":\"cli_example\",\"appSecret\":\"test-secret\"}");
        entity.setConfigEncrypted(ciphertext);
        when(channels.findById(1L)).thenReturn(entity);
        when(channels.findByName("测试")).thenReturn(entity);
        service.update(1L, new SaveChannelRequest("测试", "FEISHU", null, "", " ", false,
                SaveChannelRequest.PendingAction.IGNORE));
        assertEquals(ciphertext, entity.getConfigEncrypted());
        verify(inbox).ignorePending(1L);
        verify(events).publishEvent(new ChannelChanged(1L, false));
    }

    @Test
    void refusesDeletingChannelWithUnprocessedMessages() {
        ChannelEntity entity = new ChannelEntity();
        entity.setEnabled(false);
        when(channels.findById(1L)).thenReturn(entity);
        when(channels.countUnprocessed(1L)).thenReturn(1L);
        assertThrows(BizException.class, () -> service.delete(1L));
        verify(channels, never()).deleteById(anyLong());
    }

    @Test
    void refusesEnablingWithoutCredentials() {
        ChannelEntity entity = new ChannelEntity();
        entity.setConfigEncrypted(crypto.encrypt("{\"appId\":null,\"appSecret\":null}"));
        when(channels.findById(1L)).thenReturn(entity);
        assertThrows(BizException.class, () -> service.toggleEnabled(1L, true, null));
        verify(channels, never()).updateEnabled(anyLong(), anyBoolean());
    }

    @Test
    void listsInboxWithValidationAndEntityMapping() {
        ChannelEntity entity = new ChannelEntity();
        entity.setId(1L);
        when(channels.findById(1L)).thenReturn(entity);
        var row = new ChannelInboxEntity(10L, 1L, "m1", "1:DM:u", "1:3:DM:u", "DM", "c1", "u", "甲",
                "hello", "COMPLETED", 3L, 99L, "流式卡片", null, null);
        when(inbox.list(1L, "COMPLETED", 20, 0L)).thenReturn(java.util.List.of(row));
        when(inbox.count(1L, "COMPLETED")).thenReturn(1L);

        var page = service.listInbox(1L, " COMPLETED ", 1, 20);
        assertEquals(1L, page.total());
        assertEquals(1, page.items().size());
        assertEquals("m1", page.items().getFirst().externalMessageId());
        assertEquals("1:3:DM:u", page.items().getFirst().executionSessionKey());

        assertThrows(BizException.class, () -> service.listInbox(1L, "INVALID", 1, 20));
        assertThrows(BizException.class, () -> service.listInbox(1L, null, 0, 20));
        assertThrows(BizException.class, () -> service.listInbox(1L, null, 1, 101));
    }
}
