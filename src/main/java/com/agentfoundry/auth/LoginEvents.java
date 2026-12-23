package com.agentfoundry.auth;

import com.agentfoundry.common.api.RequestIdHolder;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.ApplicationEventPublisher;
import org.springframework.stereotype.Component;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;

import java.time.Clock;

@Component
class LoginEvents {
    private static final Logger log = LoggerFactory.getLogger(LoginEvents.class);
    private final ApplicationEventPublisher publisher;
    private final Clock clock;

    LoginEvents(ApplicationEventPublisher publisher, Clock clock) {
        this.publisher = publisher;
        this.clock = clock;
    }

    void success(CurrentUser user, String sourceIp, String type) {
        publish(new LoginEvent(user.id(), user.username(), sourceIp, type, "SUCCESS", null, clock.instant()));
    }

    LoginAttempt failure(LoginAttempt attempt, String sourceIp) {
        var event = new LoginEvent(attempt.userId(), attempt.username(), sourceIp, "LOGIN",
                attempt.retryAfterSeconds() > 0 ? "LOCKED" : "FAILURE", attempt.reasonCode(), clock.instant());
        // 先登记已判定的失败，等账号事务释放行锁后再通知日志监听器，回滚也不漏记。
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCompletion(int status) {
                    publish(event);
                }
            });
        } else {
            publish(event);
        }
        return attempt;
    }

    private void publish(LoginEvent event) {
        try {
            publisher.publishEvent(event);
        } catch (RuntimeException ex) {
            log.warn("认证事件发布失败 requestId={} type={} error={}",
                    RequestIdHolder.current(), event.eventType(), ex.getClass().getSimpleName());
        }
    }
}
