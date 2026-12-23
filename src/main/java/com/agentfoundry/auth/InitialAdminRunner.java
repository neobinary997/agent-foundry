package com.agentfoundry.auth;

import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;
import org.springframework.core.env.ConfigurableEnvironment;
import org.springframework.core.env.PropertySource;

@Component
public class InitialAdminRunner implements ApplicationRunner {

    private final InitialAdminInitializer initializer;
    private final ConfigurableEnvironment environment;

    public InitialAdminRunner(InitialAdminInitializer initializer, ConfigurableEnvironment environment) {
        this.initializer = initializer;
        this.environment = environment;
    }

    @Override
    public void run(ApplicationArguments args) {
        initializer.initialize(this::rawProperty);
    }

    String rawProperty(String name) {
        for (PropertySource<?> source : environment.getPropertySources()) {
            // 直接取原值，避免密码中的占位符被 Spring 展开。
            if ("configurationProperties".equals(source.getName())) {
                continue;
            }
            Object value = source.getProperty(name);
            if (value != null) {
                return value.toString();
            }
        }
        return null;
    }
}
