"""Resolve trusted resources by ID without starting any external process."""

import tomllib
from pathlib import Path

from .mcp import Server, load_servers
from .provider import ModelProvider, WireProtocol
from .skills import Skill, load_skills


def _provider(name: str, fields: object) -> ModelProvider:
    required = {"protocol", "model", "base_url"}
    if (
        not isinstance(fields, dict)
        or not required <= fields.keys()
        or fields.keys() - required - {"api_key_env"}
        or not all(isinstance(field, str) for field in fields.values())
    ):
        raise ValueError("无效的供应商配置")
    try:
        protocol = WireProtocol(fields["protocol"])
    except ValueError:
        raise ValueError("未知的供应商协议") from None
    return ModelProvider(
        name, fields["model"], fields["base_url"], fields.get("api_key_env"), protocol
    )


class ResourceCatalog:
    def __init__(self) -> None:
        self._providers: dict[str, ModelProvider] = {}
        self._servers: dict[str, Server] = {}
        self._skills: dict[str, Skill] = {}

    @classmethod
    def load(cls, path: Path) -> "ResourceCatalog":
        catalog = cls()
        try:
            with path.open("rb") as file:
                data = tomllib.load(file)
        except tomllib.TOMLDecodeError:
            raise ValueError("资源配置格式错误或 ID 重复") from None
        providers = data.get("providers", {})
        if data.keys() - {"providers", "servers", "skills"} or not isinstance(providers, dict):
            raise ValueError("资源配置仅接受 providers、servers 和 skills 表")
        for name, fields in providers.items():
            catalog._providers[name] = _provider(name, fields)
        root = path.resolve().parent
        for server in load_servers(data.get("servers", {}), root):
            catalog._servers[server.name] = server
        for skill in load_skills(data.get("skills", {}), root):
            catalog._skills[skill.name] = skill
        return catalog

    def provider(self, name: str) -> ModelProvider:
        if name not in self._providers:
            raise ValueError("未知的供应商")
        return self._providers[name]

    def server(self, name: str) -> Server:
        if name not in self._servers:
            raise ValueError("未知或未启用的 MCP 服务")
        return self._servers[name]

    def skill(self, name: str) -> Skill:
        if name not in self._skills:
            raise ValueError("未知或未启用的技能")
        return self._skills[name]
