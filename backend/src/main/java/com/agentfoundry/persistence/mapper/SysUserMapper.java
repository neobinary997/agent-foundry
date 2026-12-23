package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.SysUserEntity;
import org.apache.ibatis.annotations.Param;

public interface SysUserMapper {

    SysUserEntity findByUsername(@Param("username") String username);

    SysUserEntity findById(@Param("id") Long id);

    SysUserEntity findByUsernameForUpdate(@Param("username") String username);

    SysUserEntity findByIdForUpdate(@Param("id") Long id);

    int updateLoginState(SysUserEntity entity);

    int updatePassword(SysUserEntity entity);

    Long findFirstIdForUpdate();

    int insert(SysUserEntity entity);
}
