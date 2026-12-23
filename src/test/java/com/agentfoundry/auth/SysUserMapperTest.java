package com.agentfoundry.auth;

import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.apache.ibatis.builder.xml.XMLMapperBuilder;
import org.apache.ibatis.io.Resources;
import org.apache.ibatis.session.Configuration;
import org.junit.jupiter.api.Test;

import java.io.InputStream;

import static org.assertj.core.api.Assertions.assertThat;

class SysUserMapperTest {

    @Test
    void mapperParsesAndBindsValues() throws Exception {
        String resource = "mapper/SysUserMapper.xml";
        Configuration configuration = new Configuration();
        try (InputStream input = Resources.getResourceAsStream(resource)) {
            new XMLMapperBuilder(input, configuration, resource, configuration.getSqlFragments()).parse();
        }
        String namespace = SysUserMapper.class.getName() + ".";
        for (String statement : new String[]{"findByUsernameForUpdate", "findByIdForUpdate"}) {
            String sql = configuration.getMappedStatement(namespace + statement)
                    .getBoundSql(java.util.Map.of("username", "example", "id", 1L)).getSql();
            assertThat(sql).contains("FOR UPDATE").contains("?").doesNotContain("example");
        }
        for (String statement : new String[]{"updateLoginState", "updatePassword"}) {
            String sql = configuration.getMappedStatement(namespace + statement)
                    .getBoundSql(new com.agentfoundry.persistence.entity.SysUserEntity()).getSql();
            assertThat(sql).contains("WHERE id = ?").doesNotContain("${");
        }
        assertThat(configuration.hasStatement(namespace + "findById")).isTrue();
        assertThat(configuration.hasStatement(namespace + "findFirstIdForUpdate")).isTrue();
        assertThat(configuration.getMappedStatement(namespace + "findByUsername")
                .getBoundSql(java.util.Map.of("username", "example")).getSql())
                .contains("username = ?").doesNotContain("example");
        assertThat(configuration.getMappedStatement(namespace + "insert").getBoundSql(
                new com.agentfoundry.persistence.entity.SysUserEntity()).getParameterMappings()).hasSize(6);
    }
}
