package com.agentfoundry.session;

import com.agentfoundry.common.exception.BizException;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class AgentRunVisibilityServiceTest {
    private final AgentRunMapper runs = mock(AgentRunMapper.class);
    private final ChatMessageMapper messages = mock(ChatMessageMapper.class);
    private final ChannelExistenceLookup channels = () -> List.of(1L);
    private final AgentRunAdminService service = new AgentRunAdminService(
            runs, messages, null, null, channels, new ObjectMapper());

    @Test
    void listAndCountUseTheSameUserAndFilters() {
        when(runs.countAll(7L, 3L, null, "COMPLETED", "PLAYGROUND", List.of(1L))).thenReturn(1L);
        when(runs.findAll(7L, 3L, null, "COMPLETED", "PLAYGROUND", List.of(1L), 21, 20L, null)).thenReturn(List.of());

        var page = service.list(7L, 3L, null, " completed ", " playground ", 2, 20);

        assertEquals(1L, page.total());
        verify(runs).countAll(7L, 3L, null, "COMPLETED", "PLAYGROUND", List.of(1L));
        verify(runs).findAll(7L, 3L, null, "COMPLETED", "PLAYGROUND", List.of(1L), 21, 20L, null);
    }

    @Test
    void invisibleRunDoesNotReadMessages() {
        assertThrows(BizException.class, () -> service.getDetail(10L, 7L));
        verify(runs).findVisibleById(10L, 7L, List.of(1L));
        verifyNoInteractions(messages);
    }

    @Test
    void detailReadsMessagesForTheVisibleRunAndItsSession() {
        AgentRunEntity run = new AgentRunEntity();
        run.setId(10L);
        run.setSessionId(12L);
        when(runs.findVisibleById(10L, 7L, List.of(1L))).thenReturn(run);
        when(messages.findByRunId(10L, 12L)).thenReturn(List.of());

        assertTrue(service.getDetail(10L, 7L).messages().isEmpty());
        verify(messages).findByRunId(10L, 12L);
    }
}
