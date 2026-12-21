"""仅在隔离子进程加载 SDK，避免进程级环境变量在并发请求之间串用。"""

import asyncio
import json
import sys


def emit(text: str) -> None:
    print(json.dumps({"delta": text}), flush=True)


async def main() -> None:
    if sys.argv[1] == "codex":
        from .codex import run
    elif sys.argv[1] == "claude":
        from .claude import run
    else:
        raise ValueError("未知引擎")
    payload = json.load(sys.stdin)
    reply, native = await run(**payload, emit=emit)
    print(json.dumps({"reply": reply, "native": native}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
