"""Check product import boundaries without importing the application."""

import ast
import unittest
from collections import Counter, defaultdict
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "src" / "opspilot"
RULES = {"rules", "diagnosis.pool", "diagnosis.causes", "diagnosis.sql", "diagnosis.rules"}
DATABASE = {"sqlalchemy", "psycopg", "sqlite3"}
HTTP = {"fastapi", "starlette", "httpx", "requests", "aiohttp", "urllib.request", "http.client"}
SDK = {"openai", "mcp", "httpx", "requests", "aiohttp"}

# Counts are exact: removing a violation requires deleting its allowance in the same change.
DEBT = {}


def imports(node, package):
    if isinstance(node, ast.Import):
        for item in node.names:
            yield item.name, item.asname or item.name.split(".")[0]
    elif isinstance(node, ast.ImportFrom):
        base = resolve_name("." * node.level + (node.module or ""), package)
        for item in node.names:
            yield f"{base}.{item.name}", item.asname or item.name


def within(module, prefixes):
    return any(module == prefix or module.startswith(prefix + ".") for prefix in prefixes)


def import_rule(name, imported):
    kind = None
    if within(
        name, {"alerts.lifecycle", "alerts.coordination", "alerts.storage", "alerts.pipeline"}
    ) and within(imported, {"fastapi", "starlette", "opspilot.api"}):
        kind = "alert-http"
    elif within(imported, {"lab", "evals"}):
        kind = "experiment"
    elif within(name, {"runtime"}) and (
        (imported.startswith("opspilot.") and not within(imported, {"opspilot.runtime"}))
        or within(imported, HTTP | DATABASE | SDK)
    ):
        kind = "runtime"
    elif within(name, {"models"}) and within(
        imported, {"opspilot.agent", "opspilot.diagnosis", "opspilot.rules", "opspilot.tools"}
    ):
        kind = "model"
    elif within(name, {"agent"}) and within(imported, {"opspilot.models", "opspilot.integrations"}):
        kind = "agent"
    elif within(name, RULES) and within(
        imported,
        HTTP
        | DATABASE
        | SDK
        | {
            "opspilot.tools",
            "opspilot.integrations",
            "opspilot.diagnosis.readonly",
            "opspilot.diagnosis.lab",
        },
    ):
        kind = "rule"
    elif within(name, {"storage", "sessions.storage"}) and within(
        imported, {"fastapi", "starlette"}
    ):
        kind = "storage"
    elif within(imported, SDK) and not within(
        name, {"bootstrap", "integrations", "models.openai", "tools", "notifications.feishu"}
    ):
        kind = "sdk"
    elif imported.startswith("opspilot.") and any(s.startswith("_") for s in imported.split(".")):
        kind = "private"
    return kind


# replay.py keeps explicit same-name re-exports for historical callers.
REPLAY_EXPORTS = {
    item.name
    for node in ast.parse((ROOT / "diagnosis/replay.py").read_text()).body
    if isinstance(node, ast.ImportFrom)
    for item in node.names
    if item.asname == item.name
}


def reference_rule(name, symbol):
    module, _, member = symbol.rpartition(".")
    if module == "opspilot.diagnosis.replay" and member in REPLAY_EXPORTS | {"*"}:
        return "replay-export"
    if (
        name != "runtime.checkpoint"
        and module in {"opspilot.runtime.State", "opspilot.runtime.state.State"}
        and member in {"model_validate_json", "model_validate"}
    ):
        return "checkpoint"
    return None


def references(tree, package, *, imports_only=False):
    aliases = {}
    for node in ast.walk(tree):
        for imported, local in imports(node, package):
            yield imported, node.lineno
            aliases[local] = local if imported.startswith(local + ".") else imported
    if imports_only:
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            root, _, suffix = ast.unparse(node).partition(".")
            yield f"{aliases.get(root, root)}.{suffix}", node.lineno


def reaches(graph, start, end):
    pending = [start]
    seen = set()
    while pending:
        vertex = pending.pop()
        if vertex == end:
            return True
        if vertex not in seen:
            seen.add(vertex)
            pending.extend(graph[vertex])
    return False


def violations(files):
    errors = defaultdict(list)
    graph = defaultdict(set)
    packages = defaultdict(set)
    edges = []
    modules = {
        path.removesuffix(".py").replace("/", ".").removesuffix(".__init__") for path in files
    }

    for path, source in files.items():
        name = path.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
        package = ".".join(("opspilot", *Path(path).parts[:-1]))
        tree = ast.parse(source, filename=path)
        for symbol, line in references(tree, package):
            if kind := reference_rule(name, symbol):
                errors[name, kind, symbol].append(f"{path}:{line}")
        aliases = {}
        for node in ast.walk(tree):
            for imported, local in imports(node, package):
                aliases[local] = imported
                target = (
                    imported.rsplit(".", 1)[0] if isinstance(node, ast.ImportFrom) else imported
                )
                if imported.startswith("opspilot."):
                    target = imported.removeprefix("opspilot.")
                    if target not in modules:
                        target = target.rsplit(".", 1)[0]
                    if target != name:
                        edges.append((name, target, path, node.lineno))
                        graph[name].add(target)
                        packages[name.split(".")[0]].add(target.split(".")[0])
                kind = import_rule(name, imported)
                if kind == "private":
                    target = imported
                if kind:
                    errors[name, kind, target].append(f"{path}:{node.lineno}")
        for call in (node for node in ast.walk(tree) if isinstance(node, ast.Call)):
            func = ast.unparse(call.func)
            symbol = aliases.get(func, func).split(".")[-1]
            if (
                symbol.startswith("_")
                and not symbol.startswith("__")
                and "." in func
                and func.rsplit(".", 1)[0] not in {"self", "cls"}
            ):
                errors[name, "private", func].append(f"{path}:{call.lineno}")
            if symbol in {"investigate", "diagnose", "Runtime"} and not within(
                name,
                {"queue.worker", "alerts.pipeline", "agent.investigator", "diagnosis.replay"},
            ):
                errors[name, "execution", symbol].append(f"{path}:{call.lineno}")

    for name, target, path, line in edges:
        a, b = name.split(".")[0], target.split(".")[0]
        if reaches(graph, target, name) or (a != b and reaches(packages, b, a)):
            errors[name, "cycle", target].append(f"{path}:{line}")
    return errors


class ArchitectureTests(unittest.TestCase):
    def test_boundaries(self):
        actual = violations(
            {p.relative_to(ROOT).as_posix(): p.read_text() for p in ROOT.rglob("*.py")}
        )
        counts = Counter({key: len(lines) for key, lines in actual.items()})
        self.assertEqual(counts, Counter(DEBT), dict(actual))

    def test_consumer_imports(self):
        # Compatibility tests exercise the old module attributes explicitly.
        repo = ROOT.parents[3]
        for folder in ("apps/backend/tests", "evals/runners", "evals/scoring", "evals/tests"):
            for path in (repo / folder).rglob("*.py"):
                package = ".".join(path.parent.relative_to(repo).parts)
                tree = ast.parse(path.read_text(), filename=str(path))
                for symbol, line in references(
                    tree, package, imports_only=folder.endswith("/tests")
                ):
                    if rule := reference_rule(package, symbol):
                        self.fail(f"{path}:{line} {rule}: {symbol}")

    def test_counterexamples(self):
        for path, code, rule in (
            ("runtime/new.py", "from ..diagnosis import report", "runtime"),
            ("runtime/new.py", "import openai as ai", "runtime"),
            ("alerts/lifecycle.py", "import fastapi", "alert-http"),
            ("diagnosis/rules/net.py", "from urllib import request", "rule"),
            ("diagnosis/sql.py", "import sqlalchemy", "rule"),
            ("diagnosis/causes.py", "from .readonly import ToolEvidence", "rule"),
            ("diagnosis/pool.py", "from opspilot.integrations.telemetry import collect", "rule"),
            ("storage/new.py", "from fastapi import HTTPException", "storage"),
            ("app.py", "import lab.loadtest", "experiment"),
            ("app.py", "from evals import scoring", "experiment"),
            ("rules/new.py", "from opspilot.tools import readonly", "rule"),
            ("models/new.py", "from opspilot.agent import prompt", "model"),
            ("agent/new.py", "from opspilot.models import openai", "agent"),
            ("new.py", "import httpx", "sdk"),
            ("new.py", "from .diagnosis.replay import Report as R", "replay-export"),
            ("new.py", "from opspilot.diagnosis import replay as r\nr.Snapshot()", "replay-export"),
            (
                "new.py",
                "from .runtime import State as S\nS.model_validate_json(data)",
                "checkpoint",
            ),
            (
                "new.py",
                "import opspilot.runtime.state as rt\nrt.State.model_validate(data)",
                "checkpoint",
            ),
            ("new.py", "from .queue import _write", "private"),
            ("new.py", "service._run()", "private"),
            (
                "api/new.py",
                "from ..diagnosis.investigate import investigate as run\nrun()",
                "execution",
            ),
        ):
            with self.subTest(path=path, rule=rule):
                found = violations({path: code})
                self.assertTrue(any(key[1] == rule for key in found), found)

    def test_allowed(self):
        self.assertFalse(
            violations(
                {
                    "runtime/state.py": "from pydantic import BaseModel",
                    "diagnosis/rules/pool.py": "from ...runtime import state",
                    "integrations/metrics.py": "import httpx",
                    "app.py": "from .diagnosis import lab",
                    "reader.py": (
                        "from .diagnosis.replay import replay\n"
                        "from .diagnosis.models import Report\n"
                        "Report.model_validate_json(data)"
                    ),
                    "runtime/checkpoint.py": "from .state import State\nState.model_validate_json(data)",
                }
            )
        )

    def test_cycle(self):
        found = violations({"a.py": "import opspilot.b", "b.py": "from . import a"})
        self.assertEqual(found["a", "cycle", "b"], ["a.py:1"])
