package com.agentfoundry.mcp;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

@Mapper
interface McpServerMapper {

    List<McpServerAdminService.Summary> findSummaries(
            @Param("keyword") String keyword,
            @Param("transportType") String transportType,
            @Param("enabled") Boolean enabled
    );

    List<McpServerAdminService.ListItem> findCompact(
            @Param("keyword") String keyword,
            @Param("transportType") String transportType,
            @Param("enabled") Boolean enabled
    );

    List<McpServerEntity> findAll(
            @Param("keyword") String keyword,
            @Param("transportType") String transportType,
            @Param("enabled") Boolean enabled
    );

    List<Long> lockForBinding(@Param("ids") List<Long> ids);

    McpServerEntity findById(@Param("id") Long id);

    McpServerEntity findByName(@Param("name") String name);

    List<McpServerSummary> findSummariesByIds(@Param("ids") List<Long> ids);

    List<McpServerEntity> findByIds(@Param("ids") List<Long> ids);

    int insert(McpServerEntity entity);

    int update(McpServerEntity entity);

    int updateEnabled(@Param("id") Long id, @Param("enabled") boolean enabled);

    int updateSyncResult(
            @Param("id") Long id,
            @Param("cachedToolsJson") String cachedToolsJson,
            @Param("lastSyncedAt") LocalDateTime lastSyncedAt,
            @Param("syncStatus") String syncStatus,
            @Param("lastError") String lastError
    );

    int deleteById(@Param("id") Long id);
}
