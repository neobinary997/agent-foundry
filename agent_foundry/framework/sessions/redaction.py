import re

_FIELD = re.compile(
    r"""(?ix)
    (?:
        (?P<private_key>-----BEGIN[ ](?:[A-Z0-9]+[ ])*PRIVATE[ ]KEY-----)
      | (?<![a-z0-9])bearer\s+
      |
        (?<![a-z0-9_.-])[a-z0-9_.-]*
        (?:
            authorization|cookie|password|passwd|pwd|passphrase|token|secret
          | (?:api|access|secret|private|signing|auth|encryption)[\t ._-]*key
            (?:[\t ._-]*id)?
          | 密码|口令|密钥|令牌|私钥
        )(?:_\d+)?
        # 引号、索引括号、排版标记等可能处于字段名和赋值符之间。
        (?:\[\d+\]|[^\w:=：\N{FULLWIDTH EQUALS SIGN}])*+
        [:=：\N{FULLWIDTH EQUALS SIGN}]\s*(?:(?:bearer|basic)\s+)?
    )
    """
)
_QUOTED = re.compile(
    r"""(?isx)
    [bruf]{0,2}(?P<quote>"{3}|'{3}|`{3}|["'`])
    (?:\\.|(?!(?P=quote))[^\\])*+(?P=quote)
    (?=[ \t]*(?:[}\]\r\n]|,\s*["']|$))
    """
)
_PLAIN = re.compile(r"(?!-----BEGIN)[\w./+=:@%~!,; \t-]++(?=[\r\n]|\Z)", re.IGNORECASE)
_CONTINUATION = re.compile(r"[\r\n]+[ \t]")
_ADJACENT_STRING = re.compile(r"""[ \t]*[\r\n]\s*["']""")


def _value_end(message: str, start: int) -> int:
    if quoted := _QUOTED.match(message, start):
        # 换行后紧邻的字符串可能仍是同一凭据的一部分。
        if _ADJACENT_STRING.match(message, quoted.end()):
            return len(message)
        return quoted.end()
    plain = _PLAIN.match(message, start)
    if not plain or _CONTINUATION.match(message, plain.end()):
        return len(message)
    # 只限制嵌套字段的起点，赋值符和值可能在下一行。
    nested = _FIELD.search(message, start)
    if nested and nested.start() < plain.end():
        return len(message)
    return plain.end()


def redact(message: str) -> str:
    """领域内容由应用预处理，留存前另行屏蔽常见凭据字段。"""
    parts: list[str] = []
    start = 0
    while field := _FIELD.search(message, start):
        parts.extend((message[start : field.start()], "[已脱敏]"))
        if field["private_key"]:
            return "".join(parts)
        start = _value_end(message, field.end())
    parts.append(message[start:])
    return "".join(parts)


class StreamRedactor:
    """字段名和值可能跨片段。发现敏感字段后，后续进度仅保留元数据。"""

    def __init__(self) -> None:
        self._prefix: str | None = ""

    def fragment(self, text: str) -> str | None:
        if self._prefix is None:
            return None
        start = len(self._prefix)
        self._prefix += text
        # 普通片段无需重扫整轮；跨片段的 Bearer 前缀最多占用前六个字符。
        if (
            not any(c in text for c in ":=：\N{FULLWIDTH EQUALS SIGN}-")
            and "bearer" not in self._prefix[max(0, start - 6) :].lower()
        ):
            return text
        field = _FIELD.search(self._prefix)
        if field is None:
            return text
        self._prefix = None
        return text[: max(0, field.start() - start)] + "[已脱敏]"
