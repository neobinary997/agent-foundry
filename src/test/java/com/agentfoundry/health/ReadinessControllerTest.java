package com.agentfoundry.health;

import com.agentfoundry.common.exception.GlobalExceptionHandler;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.boot.availability.ApplicationAvailability;
import org.springframework.boot.availability.ReadinessState;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.ResultActions;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.SQLException;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;

import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.head;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import static org.springframework.test.web.servlet.setup.MockMvcBuilders.standaloneSetup;

class ReadinessControllerTest {

    private static final String PATH = "/api/health/ready";

    private final ApplicationAvailability availability = mock(ApplicationAvailability.class);
    private final DataSource dataSource = mock(DataSource.class);
    private final Connection connection = mock(Connection.class);
    private MockMvc mvc;

    @BeforeEach
    void setUp() {
        mvc = standaloneSetup(new ReadinessController(availability, dataSource)).build();
    }

    @Test
    void readyWhenAcceptingTrafficAndConnectionIsValid() throws Exception {
        availableConnection();
        when(connection.isValid(1)).thenReturn(true);

        assertResponse(mvc.perform(get(PATH)), 200, "READY");
        verify(connection).isValid(1);
        verify(connection).close();
    }

    @Test
    void refusesTrafficWithoutOpeningConnection() throws Exception {
        when(availability.getReadinessState()).thenReturn(ReadinessState.REFUSING_TRAFFIC);

        assertResponse(mvc.perform(get(PATH)), 503, "NOT_READY");
        verifyNoInteractions(dataSource, connection);
    }

    @Test
    void invalidConnectionIsNotReadyAndIsClosed() throws Exception {
        availableConnection();
        when(connection.isValid(1)).thenReturn(false);

        assertResponse(mvc.perform(get(PATH)), 503, "NOT_READY");
        verify(connection).close();
    }

    @Test
    void connectionFailureDoesNotExposeDetails() throws Exception {
        acceptingTraffic();
        when(dataSource.getConnection()).thenThrow(new SQLException("database detail"));

        assertResponse(mvc.perform(get(PATH)), 503, "NOT_READY");
    }

    @Test
    void validationFailureClosesConnection() throws Exception {
        availableConnection();
        when(connection.isValid(1)).thenThrow(new SQLException("validation detail"));

        assertResponse(mvc.perform(get(PATH)), 503, "NOT_READY");
        verify(connection).close();
    }

    @Test
    void slowAcquisitionReturns503WithinClientBudgetAndDoesNotQueueMoreChecks() throws Exception {
        acceptingTraffic();
        CountDownLatch release = new CountDownLatch(1);
        when(dataSource.getConnection()).thenAnswer(invocation -> {
            release.await(5, TimeUnit.SECONDS);
            return connection;
        });
        when(connection.isValid(1)).thenReturn(true);

        try {
            long start = System.nanoTime();
            assertResponse(mvc.perform(get(PATH)), 503, "NOT_READY");
            assertTrue(System.nanoTime() - start < TimeUnit.SECONDS.toNanos(2));
            assertResponse(mvc.perform(get(PATH)), 503, "NOT_READY");
            verify(dataSource, times(1)).getConnection();
        } finally {
            release.countDown();
        }
        verify(connection, timeout(1000)).close();
    }

    @Test
    void rejectsOtherMethodsBeforeCheckingReadiness() throws Exception {
        MockMvc app = standaloneSetup(new ReadinessController(availability, dataSource))
                .setControllerAdvice(new GlobalExceptionHandler()).build();
        app.perform(post(PATH)).andExpect(status().isMethodNotAllowed()).andExpect(header().string("Allow", "GET"));
        app.perform(head(PATH)).andExpect(status().isMethodNotAllowed());
        verifyNoInteractions(availability, dataSource);
    }

    @Test
    void onlyExactPathMatches() throws Exception {
        mvc.perform(get("/api/health/")).andExpect(status().isNotFound());
        mvc.perform(get("/api/health/live")).andExpect(status().isNotFound());
        mvc.perform(get(PATH + "/")).andExpect(status().isNotFound());
        verifyNoInteractions(availability, dataSource);
    }

    private void acceptingTraffic() {
        when(availability.getReadinessState()).thenReturn(ReadinessState.ACCEPTING_TRAFFIC);
    }

    private void availableConnection() throws SQLException {
        acceptingTraffic();
        when(dataSource.getConnection()).thenReturn(connection);
    }

    private void assertResponse(ResultActions result, int statusCode, String body) throws Exception {
        result.andExpect(status().is(statusCode))
                .andExpect(content().contentTypeCompatibleWith(MediaType.TEXT_PLAIN))
                .andExpect(content().string(body))
                .andExpect(header().string("Cache-Control", "no-store"));
    }
}
