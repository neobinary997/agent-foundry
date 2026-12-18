package dev.opspilot;

import com.fasterxml.jackson.databind.ObjectMapper;

import java.io.IOException;
import java.nio.file.*;
import java.util.*;

final class SqlRanking {
    record Batch(long epoch, int limit, long period, Set<String> nodes, Map<String, Long> totals) {}

    private final String node;
    private final Set<String> nodes;
    private final int limit;
    private final long period;
    private final Path directory;
    private final ObjectMapper json = new ObjectMapper();

    SqlRanking(String node, Set<String> nodes, int limit, long period, String directory) {
        if (limit < 1 || period < 1 || !nodes.contains(node)
                || nodes.stream().anyMatch(n -> !n.matches("[A-Za-z0-9_-]+")))
            throw new IllegalArgumentException("Invalid SQL ranking configuration");
        this.node = node;
        this.nodes = nodes;
        this.limit = limit;
        this.period = period;
        this.directory = directory.isBlank() ? null : Path.of(directory);
        if (nodes.size() > 1 && (this.directory == null || !Files.isDirectory(this.directory)))
            throw new IllegalArgumentException("Multi-instance SQL ranking requires a shared directory");
    }

    private Path file(String member, long epoch) {
        // Two slots allow a late reader to finish the previous completed epoch.
        return directory.resolve("orders-" + member + "-" + (epoch % 2) + ".json");
    }

    void publish(long epoch, Map<String, Long> totals) throws IOException {
        Path tmp = directory.resolve("orders-" + node + ".tmp");
        json.writeValue(tmp.toFile(), new Batch(epoch, limit, period, nodes, totals));
        Files.move(tmp, file(node, epoch), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING);
    }

    Set<String> rank(long epoch, Map<String, Long> local) throws IOException {
        if (nodes.size() == 1) return select(local);
        boolean warmup = !Files.exists(file(node, epoch - 1));
        publish(epoch, local);
        if (warmup) return Set.of();
        // Allow one interval for all instances to publish before switching.
        var totals = new HashMap<String, Long>();
        for (var member : nodes) {
            var batch = json.readValue(file(member, epoch - 1).toFile(), Batch.class);
            if (batch.epoch != epoch - 1 || batch.limit != limit || batch.period != period
                    || !nodes.equals(batch.nodes))
                throw new IOException("Inconsistent SQL ranking epoch or settings for " + member);
            batch.totals.forEach((k,v) -> totals.merge(k, v, Long::sum));
        }
        return select(totals);
    }

    private Set<String> select(Map<String, Long> totals) {
        var selected = new HashSet<String>();
        totals.entrySet().stream().filter(e -> !e.getKey().equals("other"))
                .sorted(Map.Entry.<String,Long>comparingByValue().reversed().thenComparing(Map.Entry::getKey))
                .limit(limit).forEach(e -> selected.add(e.getKey()));
        return selected;
    }
}
