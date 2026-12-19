import asyncio
from collections.abc import Callable


async def run_sync[**P, T](operation: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    # Cancellation cannot stop a running SQL transaction. Keep the coordinator
    # lock and mutable checkpoint until its thread has committed or rolled back.
    task = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise
