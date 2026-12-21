import unittest
from unittest.mock import patch

from agent_foundry.framework.resources import ProviderConfig, ResourceCatalog
from agent_foundry.storage.memory import MemoryStorage
from tests.contracts.audit_contract import context


class ProviderTests(unittest.TestCase):
    def test_registering_a_provider_never_resolves_credentials_or_contacts_service(self) -> None:
        catalog = ResourceCatalog(MemoryStorage())
        with (
            patch("socket.getaddrinfo", side_effect=AssertionError("不应查询 DNS")),
            patch("socket.socket.connect", side_effect=AssertionError("不应连接模型服务")),
            patch("os.getenv", side_effect=AssertionError("不应解析凭据")),
        ):
            for protocol in ("responses", "anthropic_messages"):
                config = ProviderConfig(
                    protocol, "model", "https://model.invalid", "env:TEST_MODEL"
                )
                saved = catalog.save_provider(context("resource.manage"), protocol, "名称", config)
                self.assertEqual(saved.config, config)
