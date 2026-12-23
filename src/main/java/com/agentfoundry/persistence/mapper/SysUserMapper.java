package com.agentfoundry.persistence.mapper;

import com.agentfoundry.persistence.entity.SysUserEntity;
import org.apache.ibatis.annotations.Param;

import java.util.List;

public interface SysUserMapper {

    SysUserEntity findByUsername(@Param("username") String username);

    SysUserEntity findById(@Param("id") Long id);

    SysUserEntity findByUsernameForUpdate(@Param("username") String username);

    SysUserEntity findByIdForUpdate(@Param("id") Long id);

    int updateLoginState(SysUserEntity entity);

    int updatePassword(SysUserEntity entity);

    Long findFirstIdForUpdate();

    long countUsers(@Param("keyword") String keyword, @Param("role") String role, @Param("enabled") Boolean enabled);

    List<SysUserEntity> listUsers(@Param("keyword") String keyword, @Param("role") String role,
                                  @Param("enabled") Boolean enabled, @Param("offset") long offset,
                                  @Param("limit") int limit);

    List<SysUserEntity> lockEnabledSuperAdmins();

    int updateProfile(SysUserEntity entity);

    int updateEnabled(SysUserEntity entity);

    int insert(SysUserEntity entity);
}
