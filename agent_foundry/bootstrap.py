"""Assemble a framework using configuration and authorization supplied by the launcher."""

from collections.abc import Iterable
from pathlib import Path

from agent_foundry.authorization import Authorization
from agent_foundry.definitions import AgentRegistry
from agent_foundry.factory import AgentFactory
from agent_foundry.framework import AgentFramework
from agent_foundry.resources import ResourceCatalog
from agent_foundry.runtime import RuntimeRegistry


def builtin_runtimes() -> RuntimeRegistry:
    from agent_foundry.claude import ClaudeCodeRuntime
    from agent_foundry.codex import CodexRuntime

    registry = RuntimeRegistry()
    registry.register("codex", CodexRuntime)
    registry.register("claude", ClaudeCodeRuntime)
    return registry


def build_framework(
    resources: Path,
    definitions: Iterable[Path],
    authorization: Authorization,
    *,
    runtimes: RuntimeRegistry | None = None,
) -> AgentFramework:
    return AgentFramework(
        AgentFactory(
            AgentRegistry.load(definitions),
            ResourceCatalog.load(resources),
            runtimes if runtimes is not None else builtin_runtimes(),
            authorization,
        )
    )
