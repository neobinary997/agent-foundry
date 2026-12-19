import re
import unittest
from pathlib import Path

import httpx
from opspilot.demo import create_demo
from opspilot.sessions import metadata
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

SAMPLE = Path(__file__).resolve().parents[3] / "evals/datasets/dev/orders.jsonl"


class DemoTests(unittest.IsolatedAsyncioTestCase):
    async def test_home_uses_one_persistent_public_example(self):
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        metadata.create_all(engine)
        ids = []
        for _ in range(2):
            app = create_demo(engine, SAMPLE, "synthetic")
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                self.assertEqual((await client.get("/ready")).status_code, 200)
                page = await client.get("/")
                self.assertEqual(page.status_code, 200)
                for text in (
                    "本地演示",
                    "离线固定检查",
                    "开发快照",
                    "连接获取受阻",
                    "38",
                    "基线窗",
                    "故障窗",
                    "下一步建议",
                    "待核实",
                ):
                    self.assertIn(text, page.text)
                self.assertNotIn("synthetic", page.text)
                key = re.search(r"诊断编号\s+([a-f0-9-]+)", page.text)[1]
                ids.append(key)
                for path in ("/reports/", "/diagnoses/"):
                    self.assertIn((await client.get(path + key)).status_code, (401, 403))
        self.assertEqual(ids[0], ids[1])

    async def test_missing_snapshot_has_recovery_steps(self):
        engine = create_engine("sqlite://")
        self.addCleanup(engine.dispose)
        app = create_demo(engine, SAMPLE.with_suffix(".missing"), "synthetic")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            page = await client.get("/")
            self.assertEqual(page.status_code, 503)
            self.assertIn("docker compose", page.text)
            self.assertNotIn(str(SAMPLE.parent), page.text)

    async def test_refresh_retries_failed_example(self):
        import json
        from tempfile import TemporaryDirectory

        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        self.addCleanup(engine.dispose)
        metadata.create_all(engine)
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "orders.jsonl"
            rows = [json.loads(line) for line in SAMPLE.read_text().splitlines()[:2]]
            path.write_text(
                "".join(json.dumps({k: r[k] for k in ("start", "end")}) + "\n" for r in rows)
            )
            app = create_demo(engine, path, "synthetic")
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://test"
            ) as client:
                self.assertEqual((await client.get("/")).status_code, 503)
                path.write_text(SAMPLE.read_text())
                self.assertIn("连接获取受阻", (await client.get("/")).text)
