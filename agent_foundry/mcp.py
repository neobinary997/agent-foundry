import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


@dataclass(frozen=True)
class StdioServer:
    name: str
    tools: tuple[str, ...]
    command: str
    args: tuple[str, ...]
    cwd: Path


@dataclass(frozen=True)
class HttpServer:
    name: str
    tools: tuple[str, ...]
    url: str


type Server = StdioServer | HttpServer


def load_servers(config: object, root: Path) -> tuple[Server, ...]:
    if not isinstance(config, dict):
        raise ValueError("mcp 必须按服务名配置")
    servers: list[Server] = []
    for name, fields in config.items():
        if (
            not re.fullmatch(r"[a-zA-Z0-9_-]+", name)
            or "__" in name
            or not isinstance(fields, dict)
        ):
            raise ValueError("无效的 MCP 服务名或配置")
        enabled = fields.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("MCP enabled 必须是布尔值")
        if not enabled:
            continue
        tools = fields.get("tools")
        if (
            not isinstance(tools, list)
            or not tools
            or not all(
                isinstance(t, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", t) and "__" not in t
                for t in tools
            )
        ):
            raise ValueError(f"MCP {name} 需要显式的只读工具白名单")
        extra = fields.keys() - {"enabled", "transport", "tools"}
        if fields.get("transport") == "stdio":
            command = fields.get("command")
            args = fields.get("args", [])
            if (
                extra - {"command", "args"}
                or not isinstance(command, str)
                or not command.strip()
                or not isinstance(args, list)
                or not all(isinstance(x, str) for x in args)
            ):
                raise ValueError(f"MCP {name} 的 stdio 启动参数无效")
            # 两个 SDK 解析相对可执行路径的时机不同，保留虚拟环境的符号链接。
            if "/" in command:
                command = str(root / command)
            servers.append(StdioServer(name, tuple(tools), command, tuple(args), root))
        elif fields.get("transport") == "http":
            url = fields.get("url")
            if extra != {"url"} or not isinstance(url, str):
                raise ValueError(f"MCP {name} 需要 HTTP 地址")
            parts = urlsplit(url)
            local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
            if (
                not parts.hostname
                or parts.username is not None
                or parts.query
                or parts.fragment
                or parts.port == 0
                or any(c.isspace() or c == "\\" for c in url)
                or not (parts.scheme == "https" or (local and parts.scheme == "http"))
            ):
                raise ValueError(f"MCP {name} 仅允许 HTTPS 或回环 HTTP，不允许内嵌凭据")
            servers.append(HttpServer(name, tuple(tools), url))
        else:
            raise ValueError(f"MCP {name} 仅支持 stdio 或 http")
    return tuple(servers)
