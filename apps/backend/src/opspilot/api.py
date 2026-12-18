from fastapi import FastAPI

from .diagnosis.replay import Replay, Report, replay

app = FastAPI(title="OpsPilot")


@app.post("/diagnoses/replay")
async def replay_orders(pair: Replay) -> Report:
    """提交 orders.jsonl 的基线和故障两行。回放窗等长，captured 保留实际采集时间。"""
    return await replay(pair)
