"""仅在隔离子进程加载 SDK，避免进程级环境变量在并发请求之间串用。"""

import asyncio
import json
import sys


def emit(text: str) -> None:
    print(json.dumps({"delta": text}), flush=True)


async def main() -> None:
    payload = json.load(sys.stdin)
    if sys.argv[1] == "claude":
        from .claude import run as claude_run

        reply, native, evidence = await claude_run(**payload, emit=emit)
    elif sys.argv[1] == "codex":
        from .codex import run

        reply, native = await run(**payload, emit=emit)
        evidence = None
    else:
        raise ValueError("未知引擎")
    print(json.dumps({"reply": reply, "native": native, "evidence": evidence}), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
