import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tests.architecture_imports import find_import_violations

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class ArchitectureImportTests(unittest.TestCase):
    def test_product_imports_respect_architecture(self) -> None:
        self.assertEqual(find_import_violations(PROJECT_ROOT), [])

    def test_reports_disallowed_imports(self) -> None:
        violations = self.check_sources(
            {
                "framework/new_feature/drafts.py": (
                    "from ...storage.memory import MemoryStorage\nimport sqlite3\n"
                ),
                "applications/custom/workflow.py": (
                    "from agent_foundry import runtimes as engines\n"
                    "from claude_agent_sdk import query\n"
                ),
                "channels/cli/handler.py": "import os, tests.contracts",
                "channels/http/handler.py": "from ...framework import execution",
                "framework/execution/__init__.py": "",
                "bootstrap.py": "from examples import demo",
                "storage/memory/storage.py": "from .. import other_backend",
                "storage/other_backend.py": "",
                "storage/memory/__init__.py": "",
                "runtimes/simulated/runtime.py": "from agent_foundry.storage import memory",
                "channels/http/__init__.py": "from ... import bootstrap, storage",
            }
        )

        self.assertCountEqual(
            violations,
            [
                "agent_foundry/framework/new_feature/drafts.py:1: "
                "framework -> agent_foundry.storage.memory",
                "agent_foundry/framework/new_feature/drafts.py:2: framework -> sqlite3",
                "agent_foundry/applications/custom/workflow.py:1: "
                "applications -> agent_foundry.runtimes",
                "agent_foundry/applications/custom/workflow.py:2: applications -> claude_agent_sdk",
                "agent_foundry/channels/cli/handler.py:1: channels -> tests.contracts",
                "agent_foundry/bootstrap.py:1: entrypoints -> examples",
                "agent_foundry/storage/memory/storage.py:1: storage -> "
                "agent_foundry.storage.other_backend",
                "agent_foundry/runtimes/simulated/runtime.py:1: "
                "runtimes -> agent_foundry.storage.memory",
                "agent_foundry/channels/http/__init__.py:1: channels -> agent_foundry.bootstrap",
                "agent_foundry/channels/http/__init__.py:1: channels -> agent_foundry.storage",
                "agent_foundry/channels/http/handler.py:1: channels -> "
                "agent_foundry.framework.execution",
            ],
        )

    def test_accepts_allowed_imports(self) -> None:
        self.assertEqual(
            self.check_sources(
                {
                    "__main__.py": "from . import bootstrap",
                    "bootstrap.py": "from .storage.memory import MemoryStorage",
                    "storage/memory/__init__.py": "from .storage import MemoryStorage",
                    "storage/memory/storage.py": (
                        "from agent_foundry.framework.interfaces.storage import Storage"
                    ),
                    "channels/cli/handler.py": (
                        "from agent_foundry.applications.workflow import run\n"
                        "from ...framework.authorization import CallContext\n"
                        "from ...framework import authorization\n"
                    ),
                    "framework/authorization/__init__.py": "",
                    "applications/workflow.py": (
                        "from agent_foundry.framework.interfaces.runtime import Runtime"
                    ),
                }
            ),
            [],
        )

    def test_engine_sdk_and_execution_services_stay_behind_contracts(self) -> None:
        self.assertCountEqual(
            self.check_sources(
                {
                    "framework/agents/service.py": "from openai_codex import AsyncCodex",
                    "runtimes/codex/adapter.py": (
                        "from openai_codex import AsyncCodex\n"
                        "from ...framework.execution import RuntimeRegistry"
                    ),
                    "storage/memory/backend.py": (
                        "from ...framework.audit import AuditEvent\n"
                        "from ...framework.execution import RuntimeRegistry"
                    ),
                }
            ),
            [
                "agent_foundry/framework/agents/service.py:1: framework -> openai_codex",
                "agent_foundry/runtimes/codex/adapter.py:2: runtimes -> agent_foundry.framework.execution",
                "agent_foundry/storage/memory/backend.py:2: storage -> agent_foundry.framework.execution",
            ],
        )

    def test_contracts_can_be_imported_independently(self) -> None:
        command = """\
import sys
from agent_foundry.framework.interfaces.runtime import Runtime
from agent_foundry.framework.interfaces.storage import Storage

excluded = (
    'agent_foundry.bootstrap',
    'agent_foundry.__main__',
    'agent_foundry.channels',
    'agent_foundry.applications',
    'agent_foundry.framework.execution',
    'agent_foundry.runtimes',
    'agent_foundry.storage',
)
loaded = sorted(name for name in sys.modules if any(
    name == prefix or name.startswith(prefix + '.') for prefix in excluded
))
if loaded:
    raise SystemExit(f'Contract imports loaded implementation modules: {loaded}')
"""
        result = subprocess.run(
            [sys.executable, "-c", command],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def check_sources(self, sources: dict[str, str]) -> list[str]:
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name, source in sources.items():
                path = root / "agent_foundry" / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(source, encoding="utf-8")
            return find_import_violations(root)
