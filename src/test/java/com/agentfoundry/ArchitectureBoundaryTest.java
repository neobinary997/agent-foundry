package com.agentfoundry;

import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayDeque;
import java.util.ArrayList;
import java.util.Deque;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;

class ArchitectureBoundaryTest {

    private static final Path MAIN_ROOT = Path.of("src/main/java/com/agentfoundry");
    private static final Path MAPPER_XML_ROOT = Path.of("src/main/resources/mapper");
    private static final Pattern IMPORT_PATTERN = Pattern.compile("^import\\s+(?:static\\s+)?(com\\.agentfoundry\\.[^;\\s]+);");
    private static final Pattern NAMESPACE_PATTERN = Pattern.compile("namespace=\"(com\\.agentfoundry\\.[^\"]+)\"");
    private static final Pattern CTE_PATTERN = Pattern.compile("\\bWITH\\s+([a-z_][a-z0-9_]*)\\s+AS\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern MAPPER_ANNOTATION = Pattern.compile("(?m)^@Mapper\\b");
    private static final Pattern FOR_UPDATE_CLAUSE = Pattern.compile(
            "\\bFOR\\s+UPDATE(?:\\s+OF\\s+[a-z_][a-z0-9_]*)?(?:\\s+SKIP\\s+LOCKED)?",
            Pattern.CASE_INSENSITIVE
    );
    private static final Pattern DO_UPDATE_CLAUSE = Pattern.compile("\\bDO\\s+UPDATE\\s+SET\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern SQL_TABLE_PATTERN = Pattern.compile(
            "\\b(?:FROM|JOIN|INTO|UPDATE)\\s+([a-z_][a-z0-9_]*)",
            Pattern.CASE_INSENSITIVE
    );

    private static final Map<String, Set<String>> ALLOWED_MODULE_DEPS = Map.ofEntries(
            Map.entry("(root)", Set.of()),
            Map.entry("common", Set.of()),
            Map.entry("config", Set.of()),
            Map.entry("health", Set.of()),
            Map.entry("gateway", Set.of("common")),
            Map.entry("auth", Set.of("common", "config")),
            Map.entry("operation", Set.of("auth", "common")),
            Map.entry("llm", Set.of("auth", "common", "gateway", "operation")),
            Map.entry("mcp", Set.of("auth", "common", "config", "gateway", "operation")),
            Map.entry("knowledge", Set.of("common", "gateway", "llm")),
            Map.entry("agent", Set.of("common", "knowledge", "llm", "mcp")),
            Map.entry("runtime", Set.of("common", "gateway", "knowledge", "mcp")),
            Map.entry("session", Set.of("agent", "auth", "common", "gateway", "llm", "mcp", "runtime")),
            Map.entry("playground", Set.of("auth", "common", "runtime", "session")),
            Map.entry("channel", Set.of("agent", "common", "runtime", "session")),
            Map.entry("channel.feishu", Set.of("channel"))
    );

    private static final Map<String, Set<String>> CONTEXT_OWNED_TABLES = Map.of(
            "auth", Set.of("sys_user", "sys_login_log"),
            "llm", Set.of("llm_provider", "llm_model"),
            "mcp", Set.of("mcp_server"),
            "knowledge", Set.of("knowledge_base", "knowledge_document", "knowledge_chunk", "knowledge_embedding", "knowledge_index_job"),
            "agent", Set.of("agent", "agent_mcp_binding", "agent_knowledge_binding"),
            "session", Set.of("chat_session", "chat_message", "agent_run"),
            "channel", Set.of("channel", "channel_inbound_message")
    );

    @Test
    void legacyAdminAndPersistencePackagesAreRemoved() {
        assertThat(MAIN_ROOT.resolve("admin")).doesNotExist();
        assertThat(MAIN_ROOT.resolve("persistence")).doesNotExist();
    }

    @Test
    void moduleDependencyGraphIsAcyclicAndRespectsAllowedMatrix() throws IOException {
        Map<String, Set<String>> graph = new LinkedHashMap<>();
        List<String> disallowed = new ArrayList<>();

        for (Path file : javaFiles(MAIN_ROOT)) {
            String sourceMod = moduleOfFile(file);
            graph.computeIfAbsent(sourceMod, ignored -> new LinkedHashSet<>());
            Set<String> allowed = ALLOWED_MODULE_DEPS.get(sourceMod);
            if (allowed == null) {
                disallowed.add("Unregistered module: " + sourceMod + " (" + relative(file) + ")");
                continue;
            }
            for (String imported : projectImports(file)) {
                String targetMod = moduleOfImport(imported);
                if (targetMod.equals(sourceMod)) {
                    continue;
                }
                graph.get(sourceMod).add(targetMod);
                if (!allowed.contains(targetMod)) {
                    disallowed.add(relative(file) + " [" + sourceMod + "] -> " + imported + " [" + targetMod + "]");
                }
            }
        }

        assertThat(disallowed)
                .as("All cross-module imports must follow the vertical bounded-context dependency matrix")
                .isEmpty();

        List<String> cycles = findCycles(graph);
        assertThat(cycles)
                .as("Module dependency graph must be a strict DAG without cycles")
                .isEmpty();
    }

    @Test
    void feishuAdapterOnlyDependsOnChannelCoreContracts() throws IOException {
        Set<String> disallowedChannelInternals = Set.of(
                "com.agentfoundry.channel.ChannelAdminController",
                "com.agentfoundry.channel.ChannelAdminService",
                "com.agentfoundry.channel.ChannelEntity",
                "com.agentfoundry.channel.ChannelInboxEntity",
                "com.agentfoundry.channel.ChannelMapper",
                "com.agentfoundry.channel.ChannelInboxMapper",
                "com.agentfoundry.channel.ChannelView",
                "com.agentfoundry.channel.InboxView",
                "com.agentfoundry.channel.SaveChannelRequest",
                "com.agentfoundry.channel.ToggleChannelRequest"
        );
        List<String> violations = new ArrayList<>();
        for (Path file : javaFiles(MAIN_ROOT.resolve("channel/feishu"))) {
            for (String imported : projectImports(file)) {
                boolean allowed = imported.startsWith("com.agentfoundry.channel.")
                        && !imported.startsWith("com.agentfoundry.channel.feishu.")
                        && !disallowedChannelInternals.contains(imported);
                if (!allowed) {
                    violations.add(relative(file) + " -> " + imported);
                }
            }
        }
        assertThat(violations)
                .as("channel.feishu must only depend on channel core contracts")
                .isEmpty();
    }

    @Test
    void channelAndPlaygroundRespectSessionAndRuntimeContracts() throws IOException {
        List<String> violations = new ArrayList<>();
        for (String layer : List.of("channel", "playground")) {
            for (Path file : javaFiles(MAIN_ROOT.resolve(layer))) {
                for (String imported : projectImports(file)) {
                    if (imported.equals("com.agentfoundry.session.DefaultSessionDispatcher")
                            || imported.equals("com.agentfoundry.session.DefaultPlaygroundSessionStore")
                            || imported.equals("com.agentfoundry.session.AgentRunAdminService")
                            || imported.equals("com.agentfoundry.session.AgentRunAdminController")
                            || imported.equals("com.agentfoundry.runtime.NativeAgentExecutor")
                            || imported.equals("com.agentfoundry.runtime.AgentExecutor")
                            || imported.equals("com.agentfoundry.runtime.AgentExecutorRegistry")
                            || (layer.equals("channel") && imported.equals("com.agentfoundry.session.PlaygroundRunCanceller"))) {
                        violations.add(relative(file) + " -> " + imported);
                    }
                }
            }
        }
        assertThat(violations)
                .as("channel and playground must interact via session/runtime contracts only")
                .isEmpty();
    }

    @Test
    void allMyBatisMappersArePackagePrivateAndResideInOwningContexts() throws IOException {
        List<String> violations = new ArrayList<>();
        int mapperCount = 0;

        for (Path file : javaFiles(MAIN_ROOT)) {
            String content = Files.readString(file);
            boolean isMyBatisMapper = MAPPER_ANNOTATION.matcher(content).find()
                    || (file.getFileName().toString().endsWith("Mapper.java")
                    && !file.getFileName().toString().equals("FeishuMessageMapper.java"));
            if (!isMyBatisMapper) {
                continue;
            }
            mapperCount++;
            String module = moduleOfFile(file);
            if (!CONTEXT_OWNED_TABLES.containsKey(module)) {
                violations.add("Mapper in non-data-owning module " + module + ": " + relative(file));
            }
            if (!MAPPER_ANNOTATION.matcher(content).find()) {
                violations.add("Missing @Mapper annotation: " + relative(file));
            }
            if (Pattern.compile("(?m)^public\\s+interface\\s+").matcher(content).find()) {
                violations.add("MyBatis mapper must be package-private: " + relative(file));
            }
        }

        assertThat(mapperCount).as("Expected all 16 vertical context mappers").isEqualTo(16);
        assertThat(violations)
                .as("All MyBatis mappers must be package-private, annotated with @Mapper, and in data-owning contexts")
                .isEmpty();
    }

    @Test
    void runtimeNeverDependsOnCryptoOrMyBatis() throws IOException {
        List<String> violations = new ArrayList<>();
        for (Path file : javaFiles(MAIN_ROOT.resolve("runtime"))) {
            for (String line : Files.readAllLines(file)) {
                String trimmed = line.trim();
                if (trimmed.startsWith("import ")
                        && (trimmed.contains("com.agentfoundry.common.crypto.")
                        || trimmed.contains("org.apache.ibatis.")
                        || trimmed.contains("org.mybatis."))) {
                    violations.add(relative(file) + " -> " + trimmed);
                }
            }
        }
        assertThat(violations)
                .as("runtime must stay decoupled from persistence/MyBatis and credential decryption")
                .isEmpty();
    }

    @Test
    void mapperXmlsOnlyAccessTablesOwnedByTheirContext() throws IOException {
        List<String> violations = new ArrayList<>();
        List<Path> xmlFiles;
        try (Stream<Path> stream = Files.walk(MAPPER_XML_ROOT)) {
            xmlFiles = stream.filter(p -> p.toString().endsWith(".xml")).sorted().toList();
        }
        assertThat(xmlFiles).hasSize(16);

        for (Path xmlFile : xmlFiles) {
            String raw = Files.readString(xmlFile);
            Matcher nsMatcher = NAMESPACE_PATTERN.matcher(raw);
            if (!nsMatcher.find()) {
                violations.add(xmlFile.getFileName() + ": missing mapper namespace");
                continue;
            }
            String namespace = nsMatcher.group(1);
            String module = moduleOfImport(namespace);
            Set<String> ownedTables = CONTEXT_OWNED_TABLES.get(module);
            if (ownedTables == null) {
                violations.add(xmlFile.getFileName() + ": mapper namespace in non-data-owning module " + module);
                continue;
            }

            // Strip XML comments, replace tags with ';' statement boundaries, and strip FOR UPDATE / DO UPDATE SET clauses
            String sql = raw.replaceAll("(?s)<!--.*?-->", " ")
                    .replaceAll("(?s)<[^>]+>", " ; ");
            sql = FOR_UPDATE_CLAUSE.matcher(sql).replaceAll(" ");
            sql = DO_UPDATE_CLAUSE.matcher(sql).replaceAll(" ");

            Set<String> cteNames = new HashSet<>();
            Matcher cteMatcher = CTE_PATTERN.matcher(sql);
            while (cteMatcher.find()) {
                cteNames.add(cteMatcher.group(1).toLowerCase(Locale.ROOT));
            }

            Matcher tableMatcher = SQL_TABLE_PATTERN.matcher(sql);
            while (tableMatcher.find()) {
                String table = tableMatcher.group(1).toLowerCase(Locale.ROOT);
                if (cteNames.contains(table) || table.equals("set")) {
                    continue;
                }
                if (!ownedTables.contains(table)) {
                    violations.add(xmlFile.getFileName() + " [" + module + "] references foreign table: " + table);
                }
            }
        }

        assertThat(violations)
                .as("Every Mapper XML must only query/mutate tables owned by its bounded context")
                .isEmpty();
    }

    private static List<String> findCycles(Map<String, Set<String>> graph) {
        List<String> cycles = new ArrayList<>();
        Map<String, Integer> state = new HashMap<>(); // 0=unvisited, 1=visiting, 2=visited
        Deque<String> path = new ArrayDeque<>();
        for (String node : graph.keySet()) {
            if (state.getOrDefault(node, 0) == 0) {
                dfs(node, graph, state, path, cycles);
            }
        }
        return cycles;
    }

    private static void dfs(
            String u,
            Map<String, Set<String>> graph,
            Map<String, Integer> state,
            Deque<String> path,
            List<String> cycles
    ) {
        state.put(u, 1);
        path.addLast(u);
        for (String v : graph.getOrDefault(u, Set.of())) {
            int st = state.getOrDefault(v, 0);
            if (st == 1) {
                List<String> cycle = new ArrayList<>();
                boolean recording = false;
                for (String p : path) {
                    if (p.equals(v)) recording = true;
                    if (recording) cycle.add(p);
                }
                cycle.add(v);
                cycles.add(String.join(" -> ", cycle));
            } else if (st == 0) {
                dfs(v, graph, state, path, cycles);
            }
        }
        path.removeLast();
        state.put(u, 2);
    }

    private static String moduleOfFile(Path file) {
        Path rel = MAIN_ROOT.relativize(file);
        if (rel.getNameCount() == 1) {
            return "(root)";
        }
        String first = rel.getName(0).toString();
        if (first.equals("channel") && rel.getNameCount() > 2 && rel.getName(1).toString().equals("feishu")) {
            return "channel.feishu";
        }
        return first;
    }

    private static String moduleOfImport(String imported) {
        String rest = imported.substring("com.agentfoundry.".length());
        String[] parts = rest.split("\\.");
        if (parts.length == 1) {
            return "(root)";
        }
        if (parts[0].equals("channel") && parts.length > 2 && parts[1].equals("feishu")) {
            return "channel.feishu";
        }
        return parts[0];
    }

    private static List<Path> javaFiles(Path dir) throws IOException {
        try (Stream<Path> stream = Files.walk(dir)) {
            return stream.filter(p -> p.toString().endsWith(".java")).sorted().toList();
        }
    }

    private static List<String> projectImports(Path file) throws IOException {
        List<String> imports = new ArrayList<>();
        for (String line : Files.readAllLines(file)) {
            Matcher matcher = IMPORT_PATTERN.matcher(line.trim());
            if (matcher.find()) {
                imports.add(matcher.group(1));
            }
        }
        return imports;
    }

    private static String relative(Path file) {
        return MAIN_ROOT.relativize(file).toString();
    }
}
