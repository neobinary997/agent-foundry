package dev.opspilot;

import io.micrometer.core.instrument.MeterRegistry;
import io.micrometer.core.instrument.Timer;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.util.*;
import java.util.concurrent.TimeUnit;

@Component
class SqlMetrics {
    private final MeterRegistry metrics;
    private final SqlRanking ranking;
    private final long period;
    private final Map<String, Timer> timers = new HashMap<>();
    private final Map<String, Long> totals = new HashMap<>();
    private Set<String> selected = Set.of(Orders.SHAPE.fingerprint());

    SqlMetrics(MeterRegistry metrics, @Value("${lab.node:orders-1}") String node,
               @Value("${lab.sql.nodes:orders-1}") Set<String> members,
               @Value("${lab.sql.top:100}") int limit,
               @Value("${lab.sql.refresh-ms:60000}") long period,
               @Value("${lab.sql.rank-dir:}") String directory) {
        this.metrics = metrics;
        this.ranking = new SqlRanking(node, members, limit, period, directory);
        this.period = period;
    }

    synchronized void record(SqlShape shape, long nanos) {
        String key = shape.fingerprint();
        totals.merge(key, nanos, Long::sum);
        timers.computeIfAbsent(selected.contains(key) ? key : "other",
                k -> Timer.builder("orders.sql").tag("fingerprint", k)
                        .publishPercentileHistogram().register(metrics)).record(nanos, TimeUnit.NANOSECONDS);
    }

    @Scheduled(fixedRateString = "${lab.sql.refresh-ms:60000}", initialDelayString = "${lab.sql.refresh-ms:60000}")
    void refresh() throws IOException {
        Map<String, Long> batch;
        synchronized (this) {
            batch = Map.copyOf(totals);
            totals.clear();
        }
        var next = ranking.rank(System.currentTimeMillis() / period, batch);
        if (next.isEmpty()) return;
        synchronized (this) {
            selected = next;
            timers.entrySet().removeIf(entry -> {
                if (entry.getKey().equals("other") || selected.contains(entry.getKey())) return false;
                metrics.remove(entry.getValue());
                return true;
            });
        }
    }
}
