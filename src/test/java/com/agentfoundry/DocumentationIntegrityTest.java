package com.agentfoundry;

import org.junit.jupiter.api.Test;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import static org.assertj.core.api.Assertions.assertThat;

class DocumentationIntegrityTest {

    private static final Path REPO_ROOT = Path.of("").toAbsolutePath().normalize();
    private static final Pattern LINK_PATTERN = Pattern.compile("(?<!!)\\[[^\\]]+\\]\\(([^)\\s]+)\\)");
    private static final Pattern HEADING_PATTERN = Pattern.compile("^#{1,6}\\s+(.+?)\\s*#*$");
    private static final Pattern INLINE_LINK_PATTERN = Pattern.compile("\\[([^\\]]+)\\]\\([^)]+\\)");

    @Test
    void allMarkdownRelativeLinksAndAnchorsResolve() throws IOException {
        List<Path> markdownFiles = collectMarkdownFiles();
        Map<Path, Set<String>> anchorCache = new HashMap<>();
        List<String> violations = new ArrayList<>();

        for (Path file : markdownFiles) {
            List<String> lines = Files.readAllLines(file);
            boolean inFence = false;
            for (int i = 0; i < lines.size(); i++) {
                String line = lines.get(i);
                String trimmed = line.trim();
                if (trimmed.startsWith("```") || trimmed.startsWith("~~~")) {
                    inFence = !inFence;
                    continue;
                }
                if (inFence) {
                    continue;
                }
                String withoutCodeSpans = stripInlineCode(line);
                Matcher matcher = LINK_PATTERN.matcher(withoutCodeSpans);
                while (matcher.find()) {
                    String rawTarget = matcher.group(1);
                    if (isExternal(rawTarget)) {
                        continue;
                    }
                    int hashIdx = rawTarget.indexOf('#');
                    String pathPart = hashIdx >= 0 ? rawTarget.substring(0, hashIdx) : rawTarget;
                    String anchorPart = hashIdx >= 0 ? rawTarget.substring(hashIdx + 1) : null;

                    Path targetPath = pathPart.isEmpty()
                            ? file
                            : file.getParent().resolve(pathPart).normalize();

                    if (!Files.exists(targetPath)) {
                        violations.add(rel(file) + ":" + (i + 1) + " missing target -> " + rawTarget);
                        continue;
                    }
                    if (anchorPart != null && !anchorPart.isEmpty()
                            && Files.isRegularFile(targetPath)
                            && targetPath.toString().endsWith(".md")) {
                        Set<String> anchors = anchorCache.computeIfAbsent(targetPath, DocumentationIntegrityTest::extractAnchors);
                        if (!anchors.contains(anchorPart.toLowerCase(Locale.ROOT))) {
                            violations.add(rel(file) + ":" + (i + 1) + " missing anchor #" + anchorPart
                                    + " in " + rel(targetPath));
                        }
                    }
                }
            }
        }

        assertThat(violations)
                .as("All relative file links and markdown anchors in repository docs must resolve")
                .isEmpty();
    }

    @Test
    void agentEntryPointsStayLeanAndSynchronized() throws IOException {
        Path agentsMd = REPO_ROOT.resolve("AGENTS.md");
        Path claudeMd = REPO_ROOT.resolve("CLAUDE.md");
        Path sharedSkill = REPO_ROOT.resolve(".agents/skills/session-handoff/SKILL.md");
        Path claudeSkill = REPO_ROOT.resolve(".claude/skills/session-handoff/SKILL.md");

        assertThat(agentsMd).exists();
        assertThat(Files.readAllLines(agentsMd).size())
                .as("AGENTS.md should stay concise (<= 120 lines) to avoid bloating new session context")
                .isLessThanOrEqualTo(120);

        assertThat(claudeMd).exists();
        assertThat(Files.readString(claudeMd)).contains("@AGENTS.md");

        assertThat(sharedSkill).exists();
        assertThat(claudeSkill).exists();
        assertThat(claudeSkill.toRealPath()).isEqualTo(sharedSkill.toRealPath());
    }

    private static List<Path> collectMarkdownFiles() throws IOException {
        List<Path> files = new ArrayList<>();
        for (String rootFile : List.of("AGENTS.md", "CLAUDE.md", "README.md", "CONTRIBUTING.md")) {
            Path p = REPO_ROOT.resolve(rootFile);
            if (Files.exists(p)) {
                files.add(p);
            }
        }
        for (String dir : List.of("docs", ".agents/skills")) {
            Path root = REPO_ROOT.resolve(dir);
            if (Files.exists(root)) {
                try (Stream<Path> stream = Files.walk(root)) {
                    stream.filter(p -> Files.isRegularFile(p) && p.toString().endsWith(".md"))
                            .sorted()
                            .forEach(files::add);
                }
            }
        }
        return files;
    }

    private static boolean isExternal(String target) {
        return target.startsWith("http://")
                || target.startsWith("https://")
                || target.startsWith("mailto:");
    }

    private static String stripInlineCode(String line) {
        return line.replaceAll("`[^`]*`", "");
    }

    private static Set<String> extractAnchors(Path mdFile) {
        Set<String> anchors = new HashSet<>();
        Map<String, Integer> counts = new HashMap<>();
        try {
            boolean inFence = false;
            for (String line : Files.readAllLines(mdFile)) {
                String trimmed = line.trim();
                if (trimmed.startsWith("```") || trimmed.startsWith("~~~")) {
                    inFence = !inFence;
                    continue;
                }
                if (inFence) {
                    continue;
                }
                Matcher matcher = HEADING_PATTERN.matcher(trimmed);
                if (matcher.matches()) {
                    String slug = toGfmSlug(matcher.group(1));
                    if (!slug.isEmpty()) {
                        int seen = counts.getOrDefault(slug, 0);
                        counts.put(slug, seen + 1);
                        anchors.add(seen == 0 ? slug : slug + "-" + seen);
                    }
                }
            }
        } catch (IOException ex) {
            throw new IllegalStateException("Failed to read " + mdFile, ex);
        }
        return anchors;
    }

    private static String toGfmSlug(String heading) {
        String plain = INLINE_LINK_PATTERN.matcher(heading).replaceAll("$1").replace("`", "").trim();
        String lower = plain.toLowerCase(Locale.ROOT);
        StringBuilder out = new StringBuilder();
        for (int i = 0; i < lower.length(); i++) {
            char c = lower.charAt(i);
            if (c == ' ') {
                out.append('-');
            } else if (Character.isLetterOrDigit(c) || c == '-' || c == '_') {
                out.append(c);
            }
        }
        return out.toString();
    }

    private static String rel(Path path) {
        return REPO_ROOT.relativize(path).toString();
    }
}
