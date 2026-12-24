package com.agentfoundry.config;

import org.flywaydb.core.Flyway;
import org.springframework.boot.flyway.autoconfigure.FlywayMigrationStrategy;
import org.springframework.core.io.ClassPathResource;
import org.springframework.jdbc.datasource.init.ResourceDatabasePopulator;
import org.springframework.jdbc.datasource.init.ScriptException;
import org.springframework.stereotype.Component;

import javax.sql.DataSource;

/** Eagerly check before migration, including on normal starts without migration. */
@Component
public class VectorPrerequisite implements FlywayMigrationStrategy {
    public VectorPrerequisite(DataSource dataSource) {
        try {
            new ResourceDatabasePopulator(new ClassPathResource("db/check-vector.sql")).execute(dataSource);
        } catch (ScriptException ex) {
            throw new IllegalStateException("无法使用 pgvector，请检查数据库连接、vector 扩展、USAGE 权限及 search_path", ex);
        }
    }

    @Override
    public void migrate(Flyway flyway) {
        flyway.migrate();
    }
}
