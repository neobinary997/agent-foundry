package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.SysLoginLogEntity;
import org.apache.ibatis.annotations.Param;

import java.time.LocalDateTime;
import java.util.List;

public interface SysLoginLogMapper {
    int insert(SysLoginLogEntity log);

    long count(@Param("userId") Long userId, @Param("username") String username,
               @Param("result") String result, @Param("from") LocalDateTime from, @Param("to") LocalDateTime to);

    List<SysLoginLogEntity> findPage(@Param("userId") Long userId, @Param("username") String username,
                                     @Param("result") String result, @Param("from") LocalDateTime from,
                                     @Param("to") LocalDateTime to, @Param("limit") int limit,
                                     @Param("offset") long offset);
}
