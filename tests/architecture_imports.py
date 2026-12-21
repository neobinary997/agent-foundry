import ast
from importlib.util import resolve_name
from pathlib import Path
from tokenize import open as open_python_source

PRODUCT = "agent_foundry"
ALLOWED_LAYERS = {
    "entrypoints": {"entrypoints", "channels", "applications", "framework", "runtimes", "storage"},
    "channels": {"channels", "applications", "framework"},
    "applications": {"applications", "framework"},
    "framework": {"framework"},
    "runtimes": {"runtimes", "framework"},
    "storage": {"storage", "framework"},
}
ADAPTER_DEPENDENCIES = {
    "claude_agent_sdk": "runtimes",
    "openai_codex": "runtimes",
    "sqlite3": "storage",
}


def find_import_violations(project_root: Path) -> list[str]:
    """按架构第 1.4 节检查已有产品模块的静态导入。"""
    sources: dict[Path, str] = {}
    modules: set[str] = set()
    for path in sorted((project_root / PRODUCT).rglob("*.py")):
        relative_path = path.relative_to(project_root)
        parts = relative_path.with_suffix("").parts
        if path.name == "__init__.py":
            parts = parts[:-1]
        sources[relative_path] = ".".join(parts)
        modules.update(".".join(parts[:end]) for end in range(1, len(parts) + 1))

    violations: list[str] = []
    for path, source in sources.items():
        package = source if path.name == "__init__.py" else source.rpartition(".")[0]
        with open_python_source(project_root / path) as file:
            tree = ast.parse(file.read(), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for target in _import_targets(node, package, modules):
                    if not _is_allowed(source, target):
                        violations.append(f"{path}:{node.lineno}: {_layer(source)} -> {target}")
    return violations


def _import_targets(
    node: ast.Import | ast.ImportFrom, package: str, modules: set[str]
) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]

    name = resolve_name("." * node.level + (node.module or ""), package)
    candidates = (f"{name}.{alias.name}" for alias in node.names)
    return list(
        dict.fromkeys(candidate if candidate in modules else name for candidate in candidates)
    )


def _layer(module: str) -> str:
    parts = module.split(".")
    section = parts[1] if len(parts) > 1 else PRODUCT
    if section in {"__main__", "bootstrap"}:
        return "entrypoints"
    return section


def _is_allowed(source: str, target: str) -> bool:
    root = target.split(".")[0]
    if root in {"examples", "tests"}:
        return False

    source_layer = _layer(source)
    if root in ADAPTER_DEPENDENCIES:
        return source_layer == ADAPTER_DEPENDENCIES[root]
    if root != PRODUCT or target == PRODUCT:
        return True

    target_layer = _layer(target)
    if target_layer not in ALLOWED_LAYERS.get(source_layer, {source_layer}):
        return False

    if target_layer == "framework":
        section = target.removeprefix(f"{PRODUCT}.framework.")
        if source_layer == "channels":
            return section == "authorization"
        if source_layer in {"runtimes", "storage"}:
            # 接口以外只允许契约用到的公开类型，不能反向加载基座的执行流程。
            return section in {"interfaces", "audit", "authorization"} or section.startswith(
                "interfaces."
            )

    if source_layer == target_layer and source_layer in {"runtimes", "storage"}:
        source_implementation = source.split(".")[:3]
        target_implementation = target.split(".")[:3]
        if len(source_implementation) == len(target_implementation) == 3:
            return source_implementation == target_implementation
    return True
