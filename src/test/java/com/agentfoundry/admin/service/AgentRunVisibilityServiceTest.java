package com.agentfoundry.admin.service;

import com.agentfoundry.common.exception.BizException;
import com.agentfoundry.persistence.entity.AgentRunEntity;
import com.agentfoundry.persistence.mapper.AgentRunMapper;
import com.agentfoundry.persistence.mapper.ChatMessageMapper;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class AgentRunVisibilityServiceTest {
    private final AgentRunMapper runs = mock(AgentRunMapper.class);
    private final ChatMessageMapper messages = mock(ChatMessageMapper.class);
    private final AgentRunAdminService service = new AgentRunAdminService(runs, messages, new ObjectMapper());

    @Test
    void listAndCountUseTheSameUserAndFilters() {
        when(runs.countAll(7L, 3L, null, "COMPLETED", "PLAYGROUND")).thenReturn(1L);
        when(runs.findAll(7L, 3L, null, "COMPLETED", "PLAYGROUND", 20, 20)).thenReturn(List.of());

        var page = service.list(7L, 3L, null, " completed ", " playground ", 2, 20);

        assertEquals(1L, page.total());
        verify(runs).countAll(7L, 3L, null, "COMPLETED", "PLAYGROUND");
        verify(runs).findAll(7L, 3L, null, "COMPLETED", "PLAYGROUND", 20, 20);
    }

    @Test
    void invisibleRunDoesNotReadMessages() {
        assertThrows(BizException.class, () -> service.getDetail(10L, 7L));
        verify(runs).findVisibleById(10L, 7L);
        verifyNoInteractions(messages);
    }

    @Test
    void detailReadsMessagesForTheVisibleRunAndItsSession() {
        AgentRunEntity run = new AgentRunEntity();
        run.setId(10L);
        run.setSessionId(12L);
        when(runs.findVisibleById(10L, 7L)).thenReturn(run);
        when(messages.findByRunId(10L, 12L)).thenReturn(List.of());

        assertTrue(service.getDetail(10L, 7L).messages().isEmpty());
        verify(messages).findByRunId(10L, 12L);
    }
}
