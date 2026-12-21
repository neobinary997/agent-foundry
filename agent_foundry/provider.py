import re
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit


class WireProtocol(StrEnum):
    OPENAI_RESPONSES = "responses"
    OPENAI_CHAT = "chat-completions"
    ANTHROPIC_MESSAGES = "anthropic-messages"
    GEMINI = "gemini"


@dataclass(frozen=True)
class ModelProvider:
    name: str
    model: str
    base_url: str
    # 配置只保存环境变量名，避免打印配置对象时泄露密钥。
    api_key_env: str | None = None
    protocol: WireProtocol = WireProtocol.OPENAI_RESPONSES

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", self.name):
            raise ValueError("供应商名称仅支持字母、数字、下划线和连字符")
        if not self.model.strip() or self.model.startswith("-") or not self.model.isprintable():
            raise ValueError("模型名称无效")
        if not isinstance(self.protocol, WireProtocol):
            raise ValueError("无效的模型协议")
        if self.api_key_env is not None and not re.fullmatch(
            r"[a-zA-Z_][a-zA-Z0-9_]*", self.api_key_env
        ):
            raise ValueError("请指定密钥的环境变量名")
        url = urlsplit(self.base_url)
        loopback = url.hostname in {"localhost", "127.0.0.1", "::1"}
        if (
            not url.hostname
            or url.username is not None
            or url.query
            or url.fragment
            or any(c.isspace() or c == "\\" for c in self.base_url)
            or not self.base_url.isprintable()
            or url.port == 0
            or (url.scheme != "https" and not (loopback and url.scheme == "http"))
        ):
            raise ValueError("模型地址须为 HTTPS 或本机回环 HTTP，不能包含凭据、查询或片段")
