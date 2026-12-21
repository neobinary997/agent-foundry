import math
import tomllib
from pathlib import Path

from agent_foundry.mcp import load_servers
from agent_foundry.runtime import ModelProvider, Runtime, RuntimeRegistry, WireProtocol
from agent_foundry.skills import load_skills

DEFAULT_CONFIG = Path(__file__).resolve().parent.parent / "agent-foundry.toml"


def builtin_runtimes() -> RuntimeRegistry:
    from agent_foundry.claude import ClaudeCodeRuntime
    from agent_foundry.codex import CodexRuntime

    registry = RuntimeRegistry()
    registry.register("codex", CodexRuntime)
    registry.register("claude", ClaudeCodeRuntime)
    return registry


def load_runtime(
    path: Path | None = None,
    *,
    registry: RuntimeRegistry | None = None,
    agent: str | None = None,
    timeout: float | None = None,
    persist: bool | None = None,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key_env: str | None = None,
    protocol: str | None = None,
) -> Runtime:
    """按内置默认值、TOML、显式参数的顺序合并配置。"""
    config: dict[str, object] = {}
    if path is not None or DEFAULT_CONFIG.is_file():
        with (path or DEFAULT_CONFIG).open("rb") as file:
            config = tomllib.load(file)
    if config.keys() - {"agent", "timeout", "persist", "providers", "mcp", "skills"}:
        raise ValueError("存在未知的顶层配置项")
    name = agent if agent is not None else config.get("agent", "codex")
    if not isinstance(name, str):
        raise ValueError("Runtime 名称必须是字符串")
    registry = registry or builtin_runtimes()
    adapter = registry.get(name)
    seconds = timeout if timeout is not None else config.get("timeout", 120)
    if (
        isinstance(seconds, bool)
        or not isinstance(seconds, (int, float))
        or not math.isfinite(seconds)
        or seconds <= 0
    ):
        raise ValueError("timeout 必须是正数")
    save = persist if persist is not None else config.get("persist", False)
    if not isinstance(save, bool):
        raise ValueError("persist 必须是布尔值")

    providers = config.get("providers", {})
    if not isinstance(providers, dict) or providers.keys() - set(registry.names):
        raise ValueError("providers 必须按已注册的 Runtime 名称配置")
    fields = providers.get(name, {})
    overrides = {
        "name": provider,
        "model": model,
        "base_url": base_url,
        "api_key_env": api_key_env,
        "protocol": protocol,
    }
    if (
        not isinstance(fields, dict)
        or fields.keys() - overrides.keys()
        or not all(isinstance(v, str) for v in fields.values())
    ):
        raise ValueError("模型供应商配置项无效")
    # 切换端点时不要把原供应商的密钥转发到新地址。
    if base_url is not None and base_url != fields.get("base_url"):
        fields.pop("api_key_env", None)
    fields.update({k: v for k, v in overrides.items() if v is not None})
    selected = None
    if fields or name in providers:
        if not {"name", "model", "base_url"} <= fields.keys():
            raise ValueError("模型供应商需要 name、model 和 base_url")
        if "protocol" not in fields:
            if len(adapter.protocols) != 1:
                raise ValueError("请指定供应商协议")
            fields["protocol"] = next(iter(adapter.protocols))
        selected = ModelProvider(
            fields["name"],
            fields["model"],
            fields["base_url"],
            fields.get("api_key_env"),
            WireProtocol(fields["protocol"]),
        )
    root = (path or DEFAULT_CONFIG).resolve().parent
    return adapter(
        provider=selected,
        timeout=seconds,
        persist=save,
        servers=load_servers(config.get("mcp", {}), root),
        skills=load_skills(config.get("skills", {}), root),
    )
