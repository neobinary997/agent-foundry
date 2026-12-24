package com.agentfoundry.admin;

import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.apache.ibatis.builder.xml.XMLMapperBuilder;
import org.apache.ibatis.io.Resources;
import org.apache.ibatis.session.Configuration;
import org.junit.jupiter.api.Test;

import java.util.Map;

import static org.assertj.core.api.Assertions.assertThat;

class UserAdminMapperTest {

    @Test
    void bindsFiltersAndLocksAvailableAdministrators() throws Exception {
        String resource = "mapper/SysUserMapper.xml";
        var configuration = new Configuration();
        try (var input = Resources.getResourceAsStream(resource)) {
            new XMLMapperBuilder(input, configuration, resource, configuration.getSqlFragments()).parse();
        }
        String namespace = SysUserMapper.class.getName() + ".";
        var params = Map.of("keyword", "sample%", "role", "ADMIN", "enabled", true, "offset", 20L, "limit", 20);
        for (String id : new String[]{"countUsers", "listUsers"}) {
            var sql = configuration.getMappedStatement(namespace + id).getBoundSql(params).getSql();
            assertThat(sql).contains("POSITION(LOWER(?) IN LOWER(username))", "role = ?", "enabled = ?")
                    .doesNotContain("sample%", "ADMIN", "password_hash", "${");
        }
        assertThat(configuration.getMappedStatement(namespace + "lockEnabledSuperAdmins")
                .getBoundSql(null).getSql()).contains("FOR UPDATE", "enabled = TRUE");
        for (String id : new String[]{"updateProfile", "updateEnabled"}) {
            assertThat(configuration.getMappedStatement(namespace + id).getBoundSql(new SysUserEntity()).getSql())
                    .contains("WHERE id = ?").doesNotContain("${");
        }
    }
}
