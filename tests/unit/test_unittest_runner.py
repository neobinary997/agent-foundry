import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent


class UnittestRunnerTests(unittest.TestCase):
    def discover(self, source: str) -> subprocess.CompletedProcess[str]:
        with TemporaryDirectory() as directory:
            Path(directory, "test_example.py").write_text(dedent(source))
            return subprocess.run(
                [sys.executable, "-m", "tests.unittest_runner", "discover", "-s", directory],
                capture_output=True,
                text=True,
                check=False,
                timeout=10,
            )

    def test_shutdown_exception_fails_an_otherwise_passing_suite(self) -> None:
        result = self.discover("""
            import asyncio
            import unittest

            class Example(unittest.IsolatedAsyncioTestCase):
                async def test_example(self):
                    async def background():
                        try:
                            await asyncio.Event().wait()
                        finally:
                            raise RuntimeError("shutdown failure")

                    asyncio.create_task(background())
                    await asyncio.sleep(0)
        """)
        self.assertIn("shutdown failure", result.stderr)
        self.assertIn("FAILED (asyncio", result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_unobserved_task_error_fails_discovery(self) -> None:
        result = self.discover("""
            import asyncio
            import unittest

            class Example(unittest.IsolatedAsyncioTestCase):
                async def test_example(self):
                    async def fail():
                        raise RuntimeError("background failure")

                    asyncio.create_task(fail())
                    await asyncio.sleep(0)
        """)
        self.assertIn("background failure", result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_ordinary_failure_remains_unsuccessful(self) -> None:
        result = self.discover("""
            import unittest

            class Example(unittest.TestCase):
                def test_example(self):
                    self.fail("ordinary failure")
        """)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ordinary failure", result.stderr)

    def test_task_retained_until_interpreter_shutdown_fails_discovery(self) -> None:
        result = self.discover("""
            import asyncio
            import unittest

            tasks = []
            class Example(unittest.IsolatedAsyncioTestCase):
                async def test_example(self):
                    async def fail():
                        raise RuntimeError("retained failure")

                    tasks.append(asyncio.create_task(fail()))
                    await asyncio.sleep(0)
        """)
        self.assertIn("retained failure", result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_success_remains_successful(self) -> None:
        result = self.discover("""
            import unittest

            class Example(unittest.TestCase):
                def test_example(self):
                    pass
        """)
        self.assertEqual(result.returncode, 0, result.stderr)
