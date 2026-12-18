package dev.opspilot;

import com.fasterxml.jackson.databind.ObjectMapper;
import jakarta.annotation.PreDestroy;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.net.URI;
import java.net.http.*;
import java.time.Duration;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;

@Component
class Events {
    private static final Logger LOG = LoggerFactory.getLogger(Events.class);
    private final Map<String, String> labels;
    @org.springframework.beans.factory.annotation.Value("${lab.loki:http://loki:3100}")
    private String loki;
    private final ObjectMapper mapper;
    private final HttpClient client = HttpClient.newHttpClient();
    private final ThreadPoolExecutor sender = new ThreadPoolExecutor(1, 1, 0, TimeUnit.SECONDS,
            new ArrayBlockingQueue<>(4096), (task, executor) -> LOG.warn("Log queue full"));

    Events(ObjectMapper mapper, @org.springframework.beans.factory.annotation.Value("${lab.node:orders-1}") String node) {
        this.labels = Map.of("service", "orders", "instance", node);
        this.mapper = mapper;
    }

    void write(String id, String event, String level, Map<String, Object> fields) {
        Instant time = Instant.now();
        sender.execute(() -> {
            var line = new HashMap<String, Object>(fields);
            line.putAll(labels);
            line.put("timestamp", time.toString());
            line.put("level", level);
            line.put("request_id", id);
            line.put("event", event);
            try {
                if (loki.isEmpty()) {
                    System.out.println(mapper.writeValueAsString(line));
                    return;
                }
                String nanos = Long.toString(time.getEpochSecond() * 1_000_000_000L + time.getNano());
                var stream = Map.of("stream", labels, "values", List.of(List.of(nanos, mapper.writeValueAsString(line))));
                var body = mapper.writeValueAsBytes(Map.of("streams", List.of(stream)));
                var request = HttpRequest.newBuilder(URI.create(loki + "/loki/api/v1/push"))
                        .timeout(Duration.ofSeconds(2)).header("Content-Type", "application/json")
                        .POST(HttpRequest.BodyPublishers.ofByteArray(body)).build();
                int status = client.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
                if (status != 204) LOG.warn("Loki returned {}", status);
            } catch (IOException e) {
                LOG.warn("Log delivery failed", e);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                LOG.warn("Log delivery interrupted");
            }
        });
    }

    @PreDestroy
    void close() {
        sender.shutdown();
    }
}
