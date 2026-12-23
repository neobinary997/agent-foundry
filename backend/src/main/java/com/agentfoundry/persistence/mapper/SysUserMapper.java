package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.SysUserEntity;
import org.apache.ibatis.annotations.Param;

public interface SysUserMapper {

    SysUserEntity findByUsername(@Param("username") String username);

    SysUserEntity findById(@Param("id") Long id);

    Long findFirstIdForUpdate();

    int insert(SysUserEntity entity);
}
