"""完全离线的业务调用示例。"""

import asyncio

from agent_foundry.demo import offline_application


async def main() -> None:
    framework, owner = offline_application()
    agent = framework.get_agent("uppercase", owner)
    run = await agent.execute("hello", owner)
    async for event in framework.events(run.id, owner):
        print(event.sequence, event.kind, event.text)
    print((await framework.wait(run.id, owner)).status)


if __name__ == "__main__":
    asyncio.run(main())
