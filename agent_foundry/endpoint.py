from urllib.parse import urlsplit


def valid_endpoint(address: str) -> bool:
    # urllib 的异常可能回显原始地址片段，调用方只报告配置项名称。
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError:
        return False
    local = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    return (
        bool(parts.hostname)
        and parts.username is None
        and not parts.query
        and not parts.fragment
        and port != 0
        and address.isprintable()
        and not any(c.isspace() or c == "\\" for c in address)
        and (parts.scheme == "https" or (local and parts.scheme == "http"))
    )
