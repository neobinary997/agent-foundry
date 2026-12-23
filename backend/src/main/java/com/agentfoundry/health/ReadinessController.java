package com.agentfoundry.health;

import org.springframework.boot.availability.ApplicationAvailability;
import org.springframework.boot.availability.ReadinessState;
import org.springframework.http.CacheControl;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import javax.sql.DataSource;
import java.sql.Connection;
import java.sql.SQLException;

@RestController
public class ReadinessController {
    private final ApplicationAvailability availability;
    private final DataSource dataSource;

    public ReadinessController(ApplicationAvailability availability, DataSource dataSource) {
        this.availability = availability;
        this.dataSource = dataSource;
    }

    @RequestMapping("/api/health/ready")
    public ResponseEntity<String> ready(HttpMethod method) {
        // 显式拒绝 HEAD 等请求，避免全局异常处理把方法不匹配转成 500。
        if (!HttpMethod.GET.equals(method)) {
            return ResponseEntity.status(HttpStatus.METHOD_NOT_ALLOWED).allow(HttpMethod.GET).build();
        }
        boolean ready = availability.getReadinessState() == ReadinessState.ACCEPTING_TRAFFIC
                && databaseReady();
        return ResponseEntity.status(ready ? HttpStatus.OK : HttpStatus.SERVICE_UNAVAILABLE)
                .contentType(MediaType.TEXT_PLAIN)
                .cacheControl(CacheControl.noStore())
                .body(ready ? "READY" : "NOT_READY");
    }

    private boolean databaseReady() {
        try (Connection connection = dataSource.getConnection()) {
            return connection.isValid(1);
        } catch (SQLException unavailable) {
            return false;
        }
    }
}
