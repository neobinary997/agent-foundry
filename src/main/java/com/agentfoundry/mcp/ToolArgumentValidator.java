package com.agentfoundry.mcp;

import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Lightweight pre-flight JSON and JSON Schema validation for MCP tool arguments
 * so malformed calls fail fast with actionable feedback for the model.
 */
final class ToolArgumentValidator {

    record ValidationResult(Map<String, Object> arguments, String errorMessage) {
        boolean isValid() {
            return errorMessage == null;
        }
    }

    private final ObjectMapper objectMapper;

    ToolArgumentValidator(ObjectMapper objectMapper) {
        this.objectMapper = objectMapper;
    }

    ValidationResult parseAndValidate(String argumentsJson, Map<String, Object> inputSchema) {
        JsonNode root;
        if (argumentsJson == null || argumentsJson.isBlank()) {
            root = objectMapper.createObjectNode();
        } else {
            try {
                root = objectMapper.readTree(argumentsJson);
            } catch (RuntimeException ex) {
                return new ValidationResult(null, "工具参数 JSON 格式无效，请输出合法的 JSON 对象后重试。");
            }
        }
        if (root == null || !root.isObject()) {
            return new ValidationResult(null, "工具参数必须是 JSON 对象（例如 {\"key\":\"value\"}），请修正后重试。");
        }

        if (inputSchema != null && !inputSchema.isEmpty()) {
            String schemaError = validateAgainstSchema(root, inputSchema);
            if (schemaError != null) {
                return new ValidationResult(null, schemaError);
            }
        }

        Map<String, Object> parsed = objectMapper.convertValue(root, new TypeReference<>() {});
        return new ValidationResult(parsed == null ? new LinkedHashMap<>() : new LinkedHashMap<>(parsed), null);
    }

    private static String validateAgainstSchema(JsonNode argsObject, Map<String, Object> schema) {
        List<String> missing = new ArrayList<>();
        Object requiredObj = schema.get("required");
        if (requiredObj instanceof List<?> requiredList) {
            for (Object item : requiredList) {
                if (item instanceof String field && !field.isBlank()) {
                    JsonNode value = argsObject.get(field);
                    if (value == null || value.isNull()) {
                        missing.add(field);
                    }
                }
            }
        }
        if (!missing.isEmpty()) {
            return "工具参数缺少必填字段：" + String.join(", ", missing) + "。请补全后重试。";
        }

        Map<?, ?> properties = schema.get("properties") instanceof Map<?, ?> props ? props : null;
        if (Boolean.FALSE.equals(schema.get("additionalProperties")) && properties != null) {
            List<String> unknown = new ArrayList<>();
            argsObject.properties().forEach(entry -> {
                if (!properties.containsKey(entry.getKey())) {
                    unknown.add(entry.getKey());
                }
            });
            if (!unknown.isEmpty()) {
                return "工具参数包含未定义字段：" + String.join(", ", unknown) + "。请移除后重试。";
            }
        }

        if (properties != null) {
            List<String> typeErrors = new ArrayList<>();
            argsObject.properties().forEach(entry -> {
                String field = entry.getKey();
                JsonNode value = entry.getValue();
                Object propSchemaObj = properties.get(field);
                if (propSchemaObj instanceof Map<?, ?> propSchema) {
                    Set<String> expectedTypes = extractExpectedTypes(propSchema.get("type"));
                    if (!expectedTypes.isEmpty() && !matchesAnyType(value, expectedTypes)) {
                        typeErrors.add(field + " 期望 " + String.join("/", expectedTypes));
                    }
                }
            });
            if (!typeErrors.isEmpty()) {
                return "工具参数类型不匹配：" + String.join("；", typeErrors) + "。请按参数定义修正后重试。";
            }
        }

        return null;
    }

    private static Set<String> extractExpectedTypes(Object typeObj) {
        Set<String> types = new LinkedHashSet<>();
        if (typeObj instanceof String single && !single.isBlank()) {
            types.add(single);
        } else if (typeObj instanceof List<?> list) {
            for (Object item : list) {
                if (item instanceof String t && !t.isBlank()) {
                    types.add(t);
                }
            }
        }
        return types;
    }

    private static boolean matchesAnyType(JsonNode value, Set<String> expectedTypes) {
        for (String expected : expectedTypes) {
            boolean matched = switch (expected) {
                case "string" -> value.isString();
                case "boolean" -> value.isBoolean();
                case "integer" -> value.isIntegralNumber();
                case "number" -> value.isNumber();
                case "array" -> value.isArray();
                case "object" -> value.isObject();
                case "null" -> value.isNull();
                default -> true;
            };
            if (matched) {
                return true;
            }
        }
        return false;
    }
}
