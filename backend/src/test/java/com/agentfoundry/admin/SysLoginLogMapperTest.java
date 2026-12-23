package com.agentfoundry.admin;

import com.agentfoundry.persistence.mapper.SysLoginLogMapper;
import org.apache.ibatis.builder.xml.XMLMapperBuilder;
import org.apache.ibatis.io.Resources;
import org.apache.ibatis.session.Configuration;
import org.junit.jupiter.api.Test;

import java.io.InputStream;
import java.time.LocalDateTime;
import java.util.HashMap;

import static org.assertj.core.api.Assertions.assertThat;

class SysLoginLogMapperTest {
    @Test
    void mapperUsesBoundIntersectionAndHalfOpenUtcRange() throws Exception {
        String resource = "mapper/SysLoginLogMapper.xml";
        Configuration configuration = new Configuration();
        try (InputStream input = Resources.getResourceAsStream(resource)) {
            new XMLMapperBuilder(input, configuration, resource, configuration.getSqlFragments()).parse();
        }
        var args = new HashMap<String, Object>();
        args.put("userId", 1L);
        args.put("username", "alice");
        args.put("result", "FAILURE");
        args.put("from", LocalDateTime.parse("2026-12-01T00:00:00"));
        args.put("to", LocalDateTime.parse("2026-12-02T00:00:00"));
        args.put("limit", 20);
        args.put("offset", 0L);
        String prefix = SysLoginLogMapper.class.getName() + ".";
        for (String statement : new String[]{"count", "findPage"}) {
            var bound = configuration.getMappedStatement(prefix + statement).getBoundSql(args);
            String sql = bound.getSql().replaceAll("\\s+", " ");
            assertThat(sql).contains("user_id = ?", "username = ?", "result = ?", "created_at >= ?", "created_at < ?")
                    .doesNotContain("alice", "FAILURE");
        }
        String pageSql = configuration.getMappedStatement(prefix + "findPage").getBoundSql(args)
                .getSql().replaceAll("\\s+", " ");
        assertThat(pageSql).contains("ORDER BY created_at DESC, id DESC", "LIMIT ? OFFSET ?");
        args.replaceAll((key, value) -> null);
        String unfiltered = configuration.getMappedStatement(prefix + "count").getBoundSql(args).getSql();
        assertThat(unfiltered).doesNotContain("WHERE");
        assertThat(configuration.hasStatement(prefix + "insert")).isTrue();
    }
}
