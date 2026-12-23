package com.agentfoundry.auth;

import com.agentfoundry.persistence.entity.SysUserEntity;
import com.agentfoundry.persistence.mapper.SysUserMapper;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

import java.util.function.Function;

@Service
public class InitialAdminInitializer {

    static final String USERNAME_ENV = "AGENTFOUNDRY_INITIAL_ADMIN_USERNAME";
    static final String PASSWORD_ENV = "AGENTFOUNDRY_INITIAL_ADMIN_PASSWORD";

    private final SysUserMapper users;
    private final PasswordCodec passwords;

    public InitialAdminInitializer(SysUserMapper users, PasswordCodec passwords) {
        this.users = users;
        this.passwords = passwords;
    }

    @Transactional(isolation = Isolation.REPEATABLE_READ)
    public void initialize(Function<String, String> environment) {
        if (users.findFirstIdForUpdate() != null) {
            return;
        }
        String username;
        try {
            username = UsernamePolicy.normalize(environment.apply(USERNAME_ENV));
        } catch (IllegalArgumentException e) {
            throw new IllegalStateException("请配置有效的 " + USERNAME_ENV);
        }
        String hash;
        try {
            hash = passwords.encode(environment.apply(PASSWORD_ENV));
        } catch (IllegalArgumentException e) {
            throw new IllegalStateException("请配置有效的 " + PASSWORD_ENV);
        }
        SysUserEntity user = new SysUserEntity();
        user.setUsername(username);
        user.setDisplayName(username);
        user.setPasswordHash(hash);
        user.setRole("SUPER_ADMIN");
        user.setEnabled(true);
        user.setMustChangePassword(true);
        if (users.insert(user) != 1) {
            throw new IllegalStateException("初始化管理员失败");
        }
    }
}
