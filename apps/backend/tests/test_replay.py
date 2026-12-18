import json
import unittest

from evals.runners.runtime import replay


class OrdersReplayTest(unittest.IsolatedAsyncioTestCase):
    async def test_script_follows_snapshot_evidence_without_exporting_logs(self) -> None:
        trace = await replay()
        self.assertEqual(trace["stop_reason"], "model_finished")
        self.assertEqual(trace["evidence_refs"], ["orders:2:pool", "orders:2:sample"])
        self.assertEqual(trace["facts"], ["timeouts=38", "pool_wait_ms=305"])
        events = json.dumps(trace["events"])
        self.assertIn("pool_metrics", events)
        self.assertIn("sample_logs", events)
        self.assertNotIn("request_id", json.dumps(trace))
