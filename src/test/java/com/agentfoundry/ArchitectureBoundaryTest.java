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
    private static final Pattern JAVA_LITERALS_AND_COMMENTS = Pattern.compile(
            "(?s)/\\*.*?\\*/|//[^\\r\\n]*|\"\"\".*?\"\"\"|\"(?:\\\\.|[^\"\\\\])*\"|'(?:\\\\.|[^'\\\\])*'");
    private static final Pattern PROJECT_REFERENCE = Pattern.compile(
            "\\bcom\\.agentfoundry\\.(?:[\\w$]+\\.)*[\\w$*]+");
    private static final Pattern EXTERNAL_REFERENCE = Pattern.compile(
            "(?:\\bimport\\s+(?:static\\s+)?|\\b(?=(?:java|javax|jakarta|org|com|tools\\.jackson|okhttp3|okio|io|net|kotlin|lombok)\\.))([\\w$]+\\.(?:[\\w$]+\\.)*[\\w$*]+)");
    private static final Pattern NAMESPACE_PATTERN = Pattern.compile("namespace=\"(com\\.agentfoundry\\.[^\"]+)\"");
    private static final Pattern CTE_PATTERN = Pattern.compile("\\bWITH\\s+([a-z_][a-z0-9_]*)\\s+AS\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern MAPPER_ANNOTATION = Pattern.compile("(?m)^\\s*@(?:org\\.apache\\.ibatis\\.annotations\\.)?Mapper\\b");
    private static final Pattern FOR_UPDATE_CLAUSE = Pattern.compile(
            "\\bFOR\\s+UPDATE(?:\\s+OF\\s+[a-z_][a-z0-9_]*)?(?:\\s+SKIP\\s+LOCKED)?",
            Pattern.CASE_INSENSITIVE
    );
    private static final Pattern DO_UPDATE_CLAUSE = Pattern.compile("\\bDO\\s+UPDATE\\s+SET\\b", Pattern.CASE_INSENSITIVE);
    private static final Pattern SQL_TABLE_PATTERN = Pattern.compile(
            "\\b(?:FROM|JOIN|INTO|UPDATE|TRUNCATE)\\s+(?:ONLY\\s+)?(?:[a-z_][a-z0-9_]*\\s*\\.\\s*)?([a-z_][a-z0-9_]*)",
            Pattern.CASE_INSENSITIVE
    );

    private static final Map<String, Set<String>> ALLOWED_MODULE_DEPS = Map.ofEntries(
            Map.entry("(root)", Set.of()),
            Map.entry("common", Set.of()),
            Map.entry("config", Set.of()),
            Map.entry("health", Set.of()),
            Map.entry("model", Set.of("runtime.api")),
            Map.entry("runtime.api", Set.of()),
            Map.entry("runtime.internal", Set.of("runtime.api")),
            Map.entry("runtime", Set.of("runtime.api", "runtime.internal")),
            Map.entry("assembly", Set.of("skill", "agent", "common", "knowledge", "llm", "mcp", "runtime", "runtime.api")),
            Map.entry("auth", Set.of("common", "config")),
            Map.entry("operation", Set.of("auth", "common", "runtime.api")),
            Map.entry("llm", Set.of("auth", "common", "model", "runtime.api", "operation")),
            Map.entry("mcp", Set.of("auth", "common", "config", "runtime.api", "operation")),
            Map.entry("knowledge", Set.of("common", "llm", "runtime.api")),
            Map.entry("skill", Set.of("common")),
            Map.entry("agent", Set.of("skill", "common", "knowledge", "llm", "mcp")),
            Map.entry("session", Set.of("agent", "auth", "common", "llm", "assembly", "runtime.api")),
            Map.entry("playground", Set.of("auth", "common", "runtime.api", "session")),
            Map.entry("channel", Set.of("agent", "common", "runtime.api", "session")),
            Map.entry("channel.feishu", Set.of("channel"))
    );

    private static final Map<String, Set<String>> CONTEXT_OWNED_TABLES = Map.of(
            "auth", Set.of("sys_user", "sys_login_log"),
            "llm", Set.of("llm_provider", "llm_model"),
            "mcp", Set.of("mcp_server"),
            "knowledge", Set.of("knowledge_base", "knowledge_document", "knowledge_chunk", "knowledge_embedding", "knowledge_index_job"),
            "skill", Set.of("skill", "skill_version", "skill_resource"),
            "agent", Set.of("agent", "agent_skill_binding", "agent_mcp_binding", "agent_knowledge_binding"),
            "session", Set.of("chat_session", "chat_message", "agent_run"),
            "channel", Set.of("channel", "channel_inbound_message")
    );

    @Test
    void legacyAdminAndPersistencePackagesAreRemoved() {
        assertThat(MAIN_ROOT.resolve("gateway")).doesNotExist();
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
            for (String imported : projectReferences(file)) {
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
                .as("All cross-module references must follow the vertical bounded-context dependency matrix")
                .isEmpty();

        List<String> cycles = findCycles(graph);
        assertThat(cycles)
                .as("Module dependency graph must be a strict DAG without cycles")
                .isEmpty();
    }

    @Test
    void adaptersOnlyUsePublicContracts() throws IOException {
        Set<String> channelContracts = Set.of("ChannelAdapter", "ChannelChatType", "ChannelConnection",
                "ChannelCredentials", "ChannelMessage", "StreamingReplySink");
        Set<String> eventContracts = Set.of("AgentEvent", "AgentEventListener", "RunFailureCode", "CancellationToken");
        Set<String> sessionContracts = Set.of("ChatType", "DispatchHandle", "DispatchOutcome",
                "InboundMessage", "MessageDispatcher");
        Set<String> channelSessionContracts = Set.of("ChannelExistenceLookup", "ChannelRunLookup", "RunStarted");
        Set<String> playgroundContracts = Set.of("PlaygroundHistory", "PlaygroundRunCanceller",
                "PlaygroundSessionStore", "PlaygroundSessionSummary");

        List<String> violations = new ArrayList<>();
        for (String layer : List.of("channel", "playground")) {
            for (Path file : javaFiles(MAIN_ROOT.resolve(layer))) {
                String source = moduleOfFile(file);
                for (String reference : projectReferences(file)) {
                    String target = moduleOfImport(reference);
                    String type = reference.split("\\.")[3];
                    if (source.equals("channel.feishu") && target.equals("channel") && !channelContracts.contains(type)) {
                        violations.add(relative(file) + " -> " + reference);
                    }
                    if (target.equals("runtime.api") && !eventContracts.contains(reference.split("\\.")[4])) {
                        violations.add(relative(file) + " -> " + reference);
                    }
                    if (target.equals("session") && !sessionContracts.contains(type)
                            && !(layer.equals("channel") ? channelSessionContracts : playgroundContracts).contains(type)) {
                        violations.add(relative(file) + " -> " + reference);
                    }
                }
            }
        }
        assertThat(violations).as("Adapters must only use public channel and session contracts").isEmpty();
    }

    @Test
    void allMyBatisMappersArePackagePrivateAndResideInOwningContexts() throws IOException {
        List<String> violations = new ArrayList<>();
        List<String> mappers = new ArrayList<>();

        for (Path file : javaFiles(MAIN_ROOT)) {
            String content = javaSource(file);
            boolean isMyBatisMapper = MAPPER_ANNOTATION.matcher(content).find()
                    || (file.getFileName().toString().endsWith("Mapper.java")
                    && !file.getFileName().toString().equals("FeishuMessageMapper.java"));
            if (!isMyBatisMapper) {
                continue;
            }
            String name = file.getFileName().toString().replaceFirst("\\.java$", "");
            String module = moduleOfFile(file);
            mappers.add("com.agentfoundry." + module + "." + name);
            if (!CONTEXT_OWNED_TABLES.containsKey(module) || !file.getParent().equals(MAIN_ROOT.resolve(module))
                    || !content.contains("package com.agentfoundry." + module + ";")) {
                violations.add("Mapper in non-data-owning module " + module + ": " + relative(file));
            }
            if (!MAPPER_ANNOTATION.matcher(content).find()) {
                violations.add("Missing @Mapper annotation: " + relative(file));
            }
            if (!Pattern.compile("(?m)^\\s*interface\\s+" + name + "\\b").matcher(content).find()
                    || Pattern.compile("\\bpublic\\s+interface\\s+" + name + "\\b").matcher(content).find()) {
                violations.add("MyBatis mapper must be package-private: " + relative(file));
            }
        }

        List<String> namespaces = new ArrayList<>();
        for (Path xml : mapperXmls()) {
            Matcher matcher = NAMESPACE_PATTERN.matcher(Files.readString(xml));
            if (matcher.find()) {
                namespaces.add(matcher.group(1));
            }
        }
        assertThat(namespaces).as("Each mapper must have exactly one matching XML namespace")
                .containsExactlyInAnyOrderElementsOf(mappers);
        assertThat(violations)
                .as("All MyBatis mappers must be package-private, annotated with @Mapper, and in data-owning contexts")
                .isEmpty();
    }

    @Test
    void sdkAndAssemblyStayIndependentOfPersistenceAndCrypto() throws IOException {
        assertThat(javaFiles(MAIN_ROOT.resolve("runtime")).stream()
                .filter(file -> moduleOfFile(file).equals("runtime")).toList())
                .containsExactly(MAIN_ROOT.resolve("runtime/AgentRuntime.java"));
        List<String> violations = new ArrayList<>();
        for (String layer : List.of("runtime", "assembly")) {
            for (Path file : javaFiles(MAIN_ROOT.resolve(layer))) {
                String module = moduleOfFile(file);
                String code = javaCode(file);
                Matcher references = EXTERNAL_REFERENCE.matcher(code);
                while (references.find()) {
                    String name = references.group(1);
                    if (name.startsWith("com.agentfoundry.")) {
                        continue;
                    }
                    boolean forbidden = name.startsWith("java.sql.") || name.startsWith("javax.sql.")
                            || name.startsWith("javax.crypto.") || name.startsWith("java.security.")
                            || name.startsWith("org.apache.ibatis.") || name.startsWith("org.mybatis.")
                            || name.startsWith("org.springframework.jdbc.") || name.startsWith("org.springframework.data.")
                            || name.startsWith("jakarta.persistence.") || name.startsWith("org.hibernate.");
                    boolean allowed = name.startsWith("java.") || module.equals("assembly")
                            || (module.equals("runtime.internal")
                            && (name.startsWith("org.slf4j.") || name.startsWith("tools.jackson.")));
                    if (forbidden || !allowed) {
                        violations.add(relative(file) + " -> " + name);
                    }
                }
                for (String name : projectReferences(file)) {
                    if (name.startsWith("com.agentfoundry.common.crypto.") || name.endsWith("Entity")
                            || name.endsWith("Mapper") || name.endsWith("CryptoService")) {
                        violations.add(relative(file) + " -> " + name);
                    }
                }
            }
        }
        assertThat(violations).as("SDK dependencies and assembly persistence boundaries").isEmpty();
    }

    @Test
    void everyMigratedTableHasExactlyOneOwner() throws IOException {
        List<String> tables = new ArrayList<>();
        Pattern createTable = Pattern.compile("(?i)\\bCREATE\\s+TABLE\\s+(?:IF\\s+NOT\\s+EXISTS\\s+)?(\\w+)");
        try (Stream<Path> migrations = Files.walk(Path.of("src/main/resources/db/postgresql"))) {
            for (Path migration : migrations.filter(file -> file.toString().endsWith(".sql")).toList()) {
                Matcher matcher = createTable.matcher(Files.readString(migration));
                while (matcher.find()) {
                    tables.add(matcher.group(1).toLowerCase(Locale.ROOT));
                }
            }
        }
        assertThat(CONTEXT_OWNED_TABLES.values().stream().flatMap(Set::stream).toList())
                .containsExactlyInAnyOrderElementsOf(tables);
    }

    @Test
    void mapperXmlsOnlyAccessTablesOwnedByTheirContext() throws IOException {
        List<String> violations = new ArrayList<>();
        for (Path xmlFile : mapperXmls()) {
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

            // Remove XML markup and update clauses that do not name a table.
            String sql = raw.replaceAll("(?s)<!--.*?-->", " ")
                    .replaceAll("(?s)<[^>]+>", " ")
                    .replace("\"", " ");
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
                if (cteNames.contains(table)) {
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
        return moduleOfImport("com.agentfoundry." + rel.toString().replace('/', '.').replaceFirst("\\.java$", ""));
    }

    private static String moduleOfImport(String imported) {
        String[] parts = imported.substring("com.agentfoundry.".length()).split("\\.");
        if (parts.length == 1) {
            return "(root)";
        }
        String nested = parts[0] + "." + parts[1];
        return ALLOWED_MODULE_DEPS.containsKey(nested) ? nested : parts[0];
    }

    private static List<Path> mapperXmls() throws IOException {
        try (Stream<Path> stream = Files.walk(MAPPER_XML_ROOT)) {
            return stream.filter(path -> path.toString().endsWith(".xml")).sorted().toList();
        }
    }

    private static List<Path> javaFiles(Path dir) throws IOException {
        try (Stream<Path> stream = Files.walk(dir)) {
            return stream.filter(p -> p.toString().endsWith(".java")).sorted().toList();
        }
    }

    private static String javaSource(Path file) throws IOException {
        return JAVA_LITERALS_AND_COMMENTS.matcher(Files.readString(file)).replaceAll(" ");
    }

    private static String javaCode(Path file) throws IOException {
        return javaSource(file)
                .replaceAll("(?m)^\\s*package\\s+[^;]+;", " ")
                .replaceAll("\\s*\\.\\s*", ".");
    }

    private static List<String> projectReferences(Path file) throws IOException {
        return PROJECT_REFERENCE.matcher(javaCode(file)).results().map(match -> match.group()).toList();
    }

    private static String relative(Path file) {
        return MAIN_ROOT.relativize(file).toString();
    }
}
