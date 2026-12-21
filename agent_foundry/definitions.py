"""Business definitions contain resource references, never live SDK state."""

import math
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .mcp import valid_name


@dataclass(frozen=True)
class AgentDefinition:
    id: str
    version: str
    instructions: str
    runtime: str
    provider: str
    skills: tuple[str, ...]
    tools: Mapping[str, frozenset[str]]
    timeout: float
    persist: bool


def _references(value: object, field: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(x, str) and valid_name(x) for x in value):
        raise ValueError(f"{field} 需要显式的名称列表")
    if len(value) != len(set(value)):
        raise ValueError(f"{field} 含重复名称")
    return tuple(value)


def _read_definition(path: Path) -> tuple[AgentDefinition, bool]:
    with path.open("rb") as file:
        data: dict[str, object] = tomllib.load(file)
    required = {"id", "version", "instructions", "runtime", "provider"}
    if data.keys() - required - {"current", "skills", "tools", "timeout", "persist"}:
        raise ValueError(f"{path} 包含未知定义字段")

    def text(field: str) -> str:
        value = data.get(field)
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"{path} 缺少有效的 {field}")
        return value

    current, persist = data.get("current", False), data.get("persist", False)
    if not isinstance(current, bool) or not isinstance(persist, bool):
        raise ValueError(f"{path} 的 current 和 persist 必须为布尔值")
    seconds = data.get("timeout", 120)
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, (int, float))
        or not math.isfinite(seconds)
        or seconds <= 0
    ):
        raise ValueError(f"{path} 的 timeout 必须是有限正数")
    tools = data.get("tools", {})
    if not isinstance(tools, dict) or not all(valid_name(k) for k in tools):
        raise ValueError(f"{path} 的 tools 必须按 MCP 服务名配置")
    try:
        instructions = (path.parent / text("instructions")).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"{path} 无法读取指令文件") from exc
    if not instructions.strip():
        raise ValueError(f"{path} 的指令不能为空")
    return AgentDefinition(
        id=text("id"),
        version=text("version"),
        instructions=instructions,
        runtime=text("runtime"),
        provider=text("provider"),
        skills=_references(data.get("skills", []), "skills"),
        tools=MappingProxyType(
            {k: frozenset(_references(v, f"tools.{k}")) for k, v in tools.items()}
        ),
        timeout=seconds,
        persist=persist,
    ), current


class AgentRegistry:
    def __init__(self) -> None:
        self._versions: dict[tuple[str, str], AgentDefinition] = {}
        self._current: dict[str, str] = {}

    @classmethod
    def load(cls, paths: Iterable[Path]) -> "AgentRegistry":
        registry = cls()
        for path in paths:
            definition, current = _read_definition(path)
            key = definition.id, definition.version
            if key in registry._versions:
                raise ValueError(f"{path} 的 Agent ID 和版本重复")
            registry._versions[key] = definition
            if current:
                if definition.id in registry._current:
                    raise ValueError(f"{path} 指定了多个当前版本")
                registry._current[definition.id] = definition.version
        for agent_id, _ in registry._versions:
            if agent_id not in registry._current:
                raise ValueError(f"{agent_id} 未指定当前版本")
        return registry

    @property
    def ids(self) -> tuple[str, ...]:
        return tuple(self._current)

    def get(self, agent_id: str, version: str | None = None) -> AgentDefinition:
        try:
            if version is None:
                version = self._current[agent_id]
            return self._versions[agent_id, version]
        except KeyError:
            raise ValueError("未知的 Agent ID 或版本") from None
