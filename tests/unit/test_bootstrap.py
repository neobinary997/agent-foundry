import unittest

from agent_foundry.bootstrap import StorageBackend


class StorageBackendTests(unittest.TestCase):
    def test_storage_name_requires_exact_match(self) -> None:
        for name in ("", "mem", "sqlite3", "postgres", "MYSQL"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                StorageBackend(name)
