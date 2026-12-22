import hashlib
import json
import re
from dataclasses import asdict
from urllib.parse import urlsplit

from agent_foundry.framework.interfaces.resources import ProviderConfig


class InvalidConfig(ValueError):
    pass


def validate_provider(name: str, config: ProviderConfig) -> None:
    if not isinstance(name, str) or not name.strip():
        raise InvalidConfig("模型服务名不能为空")
    if type(config) is not ProviderConfig or not all(
        isinstance(value, str) and value.strip()
        for value in (config.protocol, config.model, config.endpoint, config.credential_ref)
    ):
        raise InvalidConfig("模型服务配置不完整")
    if config.protocol not in {"simulated", "responses", "anthropic_messages"}:
        raise InvalidConfig("不支持的模型协议")
    validate_binding(config.endpoint, config.credential_ref)


def validate_binding(endpoint: str, credential_ref: str) -> None:
    if not re.fullmatch(r"env:[A-Za-z_][A-Za-z0-9_]*", credential_ref):
        raise InvalidConfig("凭据引用须为 env:变量名")
    try:
        url = urlsplit(endpoint)
        hostname = (url.hostname or "").encode("idna")
        port = url.port
    except ValueError:
        raise InvalidConfig("模型服务地址无效") from None
    if (
        url.scheme not in {"http", "https"}
        or not re.fullmatch(rb"[a-zA-Z0-9.:-]+", hostname)
        or url.username is not None
        or url.query
        or url.fragment
        or port == 0
        or url.netloc.endswith(":")
        or re.search(r"[\s\\\x00-\x1f\x7f]", endpoint)
    ):
        raise InvalidConfig("模型服务地址无效或包含凭据参数")


def config_digest(config: ProviderConfig) -> str:
    content = json.dumps(asdict(config), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()
