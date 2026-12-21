import argparse
import asyncio
import sys
from collections.abc import Callable, Sequence

from agent_foundry.authorization import CallContext
from agent_foundry.demo import offline_application
from agent_foundry.framework import AgentFramework
from agent_foundry.runs import RunStatus
from agent_foundry.runtime import AgentError


async def main(
    argv: Sequence[str] | None = None,
    *,
    startup: Callable[[], tuple[AgentFramework, CallContext]] = offline_application,
) -> int:
    """Run one CLI message with a framework and identity supplied by trusted startup code."""
    parser = argparse.ArgumentParser(description="按业务 ID 调用 Agent", allow_abbrev=False)
    parser.add_argument("--agent", required=True, help="业务 Agent ID")
    parser.add_argument("message", help="要发送的消息，使用 - 从标准输入读取")
    args = parser.parse_args(argv)
    message = sys.stdin.read() if args.message == "-" else args.message
    if not message.strip():
        parser.error("消息不能为空")
    try:
        framework, context = startup()
    except (AgentError, OSError, ValueError):
        parser.error("应用配置无效")
    try:
        agent = framework.get_agent(args.agent, context)
        run = await agent.execute(message, context)
        final = await framework.wait(run.id, context)
    except PermissionError:
        print("无权使用该 Agent", file=sys.stderr)
        return 1
    except (AgentError, OSError, ValueError):
        parser.error("无法加载该 Agent 的定义或资源")
    if final.status != RunStatus.COMPLETED or final.output is None:
        print(final.error or final.status, file=sys.stderr)
        return 1
    print(final.output)
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
