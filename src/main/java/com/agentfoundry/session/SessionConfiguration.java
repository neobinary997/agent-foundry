package com.agentfoundry.session;

import com.agentfoundry.common.concurrent.InMemoryKeyedSerialExecutor;
import com.agentfoundry.common.concurrent.KeyedSerialExecutor;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.context.annotation.Import;

@Configuration
@Import({DefaultSessionDispatcher.class, SessionContextLoader.class})
public class SessionConfiguration {

    @Bean(destroyMethod = "close")
    KeyedSerialExecutor sessionSerialExecutor() {
        return new InMemoryKeyedSerialExecutor("session-actor");
    }
}
