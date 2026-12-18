package dev.opspilot;

import com.zaxxer.hikari.HikariDataSource;
import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RestController;

import java.io.IOException;
import java.net.URI;
import java.net.http.*;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.*;
import java.time.Duration;
import java.util.Map;
import java.util.UUID;
import java.util.concurrent.TimeUnit;

@SpringBootApplication
@org.springframework.scheduling.annotation.EnableScheduling
@RestController
public class Orders {
    @Value("${lab.control:/control/current}")
    private Path control;
    @Value("${lab.inventory:http://inventory:8080/}")
    private String inventoryUrl;
    private static final String ORDER_SQL = "SELECT status, pg_sleep(?) FROM orders WHERE id = ?";
    static final SqlShape SHAPE = SqlShape.of(ORDER_SQL);
    private final SqlMetrics sqlMetrics;
    private final HttpClient client = HttpClient.newHttpClient();
    private final HikariDataSource pool;
    private final MeterRegistry metrics;
    private final Events events;
    private final long slowMs;

    public Orders(HikariDataSource pool, MeterRegistry metrics, Events events, SqlMetrics sqlMetrics,
                  @Value("${lab.slow-ms:500}") long slowMs) {
        this.pool = pool;
        this.metrics = metrics;
        this.events = events;
        this.slowMs = slowMs;
        this.sqlMetrics = sqlMetrics;
    }

    public static void main(String[] args) {
        SpringApplication.run(Orders.class, args);
    }

    private String scenario() throws IOException {
        if (Files.notExists(control)) return "normal";
        String[] fields = Files.readString(control).strip().split(" ");
        return System.currentTimeMillis() < Long.parseLong(fields[1]) ? fields[0] : "normal";
    }

    @GetMapping("/orders/1")
    ResponseEntity<?> order() {
        String id = UUID.randomUUID().toString();
        long start = System.nanoTime();
        int status = 500;
        try {
            String fault = scenario();
            inventory(id, fault.equals("downstream"));
            try (Connection connection = acquire(id)) {
                String state = query(connection, id, fault.equals("sql"));
                if (fault.equals("hold")) Thread.sleep(900);
                status = 200;
                return ResponseEntity.ok().header("X-Request-Id", id).body(Map.of("id", 1, "status", state));
            }
        } catch (SQLException | IOException | InterruptedException e) {
            if (e instanceof InterruptedException) Thread.currentThread().interrupt();
            status = e instanceof HttpTimeoutException ? 504 : 503;
            events.write(id, "exception", "ERROR", Map.of("type", e.getClass().getSimpleName(),
                    "summary", "order lookup failed"));
            return ResponseEntity.status(status).header("X-Request-Id", id).build();
        } finally {
            events.write(id, "request", status == 200 ? "INFO" : "ERROR",
                    Map.of("route", "/orders/1", "status", status, "ms", elapsed(start)));
        }
    }

    private void inventory(String id, boolean delayed) throws IOException, InterruptedException {
        var request = HttpRequest.newBuilder(URI.create(inventoryUrl + (delayed ? "delayed" : "")))
                .timeout(Duration.ofMillis(400)).header("X-Request-Id", id).build();
        long start = System.nanoTime();
        String outcome = "error";
        try {
            int status = client.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
            outcome = Integer.toString(status);
            if (status != 204) throw new IOException("inventory unavailable");
        } catch (HttpTimeoutException e) {
            outcome = "timeout";
            throw e;
        } finally {
            record("orders.downstream", start, "status", outcome);
            events.write(id, "downstream", outcome.equals("204") ? "INFO" : "WARN",
                    Map.of("target", "inventory", "ms", elapsed(start), "status", outcome));
        }
    }

    private Connection acquire(String id) throws SQLException {
        long start = System.nanoTime();
        try {
            return pool.getConnection();
        } catch (SQLException e) {
            events.write(id, "pool", "WARN", Map.of("ms", elapsed(start),
                    "waiting", pool.getHikariPoolMXBean().getThreadsAwaitingConnection(),
                    "timeout", e instanceof SQLTransientConnectionException));
            throw e;
        } finally {
            record("orders.acquire", start, "pool", "orders");
        }
    }

    private String query(Connection connection, String id, boolean slow) throws SQLException {
        try (var statement = connection.prepareStatement(ORDER_SQL)) {
            statement.setDouble(1, slow ? 0.7 : 0);
            statement.setInt(2, 1);
            long start = System.nanoTime();
            try (var rows = statement.executeQuery()) {
                if (!rows.next()) throw new SQLException("missing fixture");
                return rows.getString(1);
            } finally {
                long nanos = System.nanoTime() - start;
                sqlMetrics.record(SHAPE, nanos);
                var fields = SHAPE.slowEvent(TimeUnit.NANOSECONDS.toMillis(nanos), slowMs);
                if (!fields.isEmpty()) events.write(id, "slow_sql", "WARN", fields);
            }
        }
    }

    private long elapsed(long start) {
        return TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - start);
    }

    private void record(String name, long start, String key, String value) {
        Timer.builder(name).tag(key, value).publishPercentileHistogram().register(metrics)
                .record(System.nanoTime() - start, TimeUnit.NANOSECONDS);
    }
}
