package com.agentfoundry;

import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;

class ArchitectureBoundaryTest {

    private static final Path MAIN_ROOT = Path.of("src/main/java/com/agentfoundry");
    private static final Pattern IMPORT_PATTERN = Pattern.compile("^import\\s+(?:static\\s+)?(com\\.agentfoundry\\.[^;\\s]+);");

    @Test
    void feishuAdapterOnlyDependsOnChannelCoreContracts() throws IOException {
        List<String> violations = new ArrayList<>();
        for (Path file : javaFiles(MAIN_ROOT.resolve("channel/feishu"))) {
            for (String imported : projectImports(file)) {
                boolean allowed = imported.startsWith("com.agentfoundry.channel.")
                        && !imported.startsWith("com.agentfoundry.channel.feishu.");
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
    void channelLayerRespectsDownstreamInterfacesAndIsolation() throws IOException {
        List<String> violations = new ArrayList<>();
        for (Path file : javaFiles(MAIN_ROOT.resolve("channel"))) {
            for (String imported : projectImports(file)) {
                if (imported.startsWith("com.agentfoundry.gateway.")
                        || imported.startsWith("com.agentfoundry.mcp.")
                        || imported.startsWith("com.agentfoundry.knowledge.")
                        || imported.startsWith("com.agentfoundry.admin.")
                        || imported.startsWith("com.agentfoundry.playground.")
                        || imported.equals("com.agentfoundry.session.DefaultSessionDispatcher")
                        || imported.equals("com.agentfoundry.session.PlaygroundRunCanceller")
                        || imported.equals("com.agentfoundry.runtime.NativeAgentExecutor")
                        || imported.equals("com.agentfoundry.runtime.AgentExecutor")
                        || imported.equals("com.agentfoundry.runtime.AgentExecutorRegistry")) {
                    violations.add(relative(file) + " -> " + imported);
                }
            }
        }
        assertThat(violations)
                .as("channel layer must interact only via session/runtime contracts and never couple to admin/gateway/mcp/executors")
                .isEmpty();
    }

    @Test
    void playgroundLayerRespectsSessionInterfacesAndIsolation() throws IOException {
        List<String> violations = new ArrayList<>();
        for (Path file : javaFiles(MAIN_ROOT.resolve("playground"))) {
            for (String imported : projectImports(file)) {
                if (imported.startsWith("com.agentfoundry.gateway.")
                        || imported.startsWith("com.agentfoundry.mcp.")
                        || imported.startsWith("com.agentfoundry.knowledge.")
                        || imported.startsWith("com.agentfoundry.channel.")
                        || imported.equals("com.agentfoundry.session.DefaultSessionDispatcher")
                        || imported.equals("com.agentfoundry.runtime.NativeAgentExecutor")
                        || imported.equals("com.agentfoundry.runtime.AgentExecutor")) {
                    violations.add(relative(file) + " -> " + imported);
                }
            }
        }
        assertThat(violations)
                .as("playground layer must interact via session contracts without importing gateway/mcp/channel/executors")
                .isEmpty();
    }

    @Test
    void persistenceLayerDoesNotDependOnUpperLayers() throws IOException {
        List<String> violations = new ArrayList<>();
        for (Path file : javaFiles(MAIN_ROOT.resolve("persistence"))) {
            for (String imported : projectImports(file)) {
                if (imported.startsWith("com.agentfoundry.admin.")
                        || imported.startsWith("com.agentfoundry.channel.")
                        || imported.startsWith("com.agentfoundry.playground.")
                        || imported.startsWith("com.agentfoundry.session.")
                        || imported.startsWith("com.agentfoundry.runtime.")
                        || imported.startsWith("com.agentfoundry.gateway.")
                        || imported.startsWith("com.agentfoundry.mcp.")) {
                    violations.add(relative(file) + " -> " + imported);
                }
            }
        }
        assertThat(violations)
                .as("persistence layer must not depend on upper application/web DTO layers")
                .isEmpty();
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
