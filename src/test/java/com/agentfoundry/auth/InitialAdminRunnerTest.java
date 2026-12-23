package com.agentfoundry.auth;

import org.junit.jupiter.api.Test;
import org.springframework.core.env.MapPropertySource;
import org.springframework.core.env.StandardEnvironment;

import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;
import static org.mockito.Mockito.mock;

class InitialAdminRunnerTest {

    @Test
    void readsRawValuesWithoutResolvingPlaceholders() {
        StandardEnvironment environment = new StandardEnvironment();
        environment.getPropertySources().addFirst(new MapPropertySource("test", Map.of(
                InitialAdminInitializer.PASSWORD_ENV, "example ${missing} password")));
        InitialAdminRunner runner = new InitialAdminRunner(mock(InitialAdminInitializer.class), environment);
        assertThat(runner.rawProperty(InitialAdminInitializer.PASSWORD_ENV))
                .isEqualTo("example ${missing} password");
    }
}
