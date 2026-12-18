import unittest

from opspilot.diagnosis.causes import (
    Distribution,
    Occupancy,
    Thresholds,
    analyze_causes,
    compare_sql,
)
from opspilot.diagnosis.readonly import ToolEvidence
from opspilot.diagnosis.replay import Window
from opspilot.diagnosis.report import Finding, VerifiedEvidence


def span(start, end):
    return Window(start=f"2026-12-18T00:00:{start:02}Z", end=f"2026-12-18T00:00:{end:02}Z")


WINDOW = span(0, 20)
SLOW = {
    "event": "slow_sql",
    "timestamp": "2026-12-18T00:00:10Z",
    "instance": "i",
    "request_id": "a",
    "ms": 500,
    "fingerprint": "f",
}


def logs(*events):
    return ToolEvidence(
        diagnosis_id="d",
        evidence_id="L",
        source="search_logs",
        phase="incident",
        instance="i",
        window=WINDOW,
        status="success",
        summary="日志样例",
        values={"samples": list(events)},
        truncated=True,
    )


class CauseTests(unittest.TestCase):
    def test_sql_boundaries(self):
        def dist(ms, count=30, key="f"):
            return Distribution(fingerprint=key, count=count, p95_ms=ms)

        self.assertEqual(compare_sql(dist(100), dist(200)), "SQL 性能退化")
        self.assertIsNone(compare_sql(dist(99), dist(198)))
        self.assertIsNone(compare_sql(dist(110), dist(215)))
        self.assertIsNone(compare_sql(dist(100), dist(200), Thresholds(ratio=3)))
        self.assertIsNone(compare_sql(dist(100), dist(200), Thresholds(increase_ms=101)))
        self.assertIsNone(compare_sql(dist(100, key="other"), dist(200, key="other")))
        self.assertIsNone(compare_sql(dist(100), dist(200, key="g")))
        for a, b in [(29, 30), (30, 29)]:
            self.assertIn("基线可信度不足", compare_sql(dist(100, a), dist(200, b)))
        self.assertIn("绝对慢查询", analyze_causes("d", WINDOW, [logs(SLOW)])[0].conclusion)
        self.assertFalse(
            analyze_causes("d", WINDOW, [logs(SLOW)], thresholds=Thresholds(slow_ms=501))
        )

    def test_distinct_requests_and_instance_scope(self):
        timeout = SLOW | {"event": "downstream", "status": "timeout", "request_id": "b"}
        a, b = analyze_causes("d", WINDOW, [logs(timeout, SLOW)])
        self.assertIn("请求 b 下游调用超时", a.conclusion)
        self.assertNotIn("SQL", a.conclusion)
        self.assertIn("请求 a", b.conclusion)
        del timeout["request_id"]
        self.assertNotIn("请求", analyze_causes("d", WINDOW, [logs(timeout)])[0].conclusion)
        self.assertFalse(analyze_causes("x", WINDOW, [logs(timeout)]))
        self.assertFalse(analyze_causes("d", WINDOW, [logs(timeout | {"instance": "j"})]))

    def test_overlap_and_counterexamples(self):
        pool = Finding(
            conclusion="连接等待",
            status="已确认",
            actions=("check_pool",),
            evidence=(VerifiedEvidence(diagnosis_id="d", evidence_id="P", summary="等待"),),
        )
        direct = Occupancy(
            evidence=VerifiedEvidence(diagnosis_id="d", evidence_id="H", summary="连接占用"),
            instance="i",
            request_id="a",
            fingerprint="f",
            holder_pool="p",
            waiter_pool="p",
            execution=span(8, 10),
            holding=span(7, 11),
            waiting=span(9, 12),
            counterexamples_excluded=True,
        )
        for change in (
            None,
            {"request_id": "other"},
            {"waiting": span(10, 11)},
            {"holder_pool": "other"},
            {"counterexamples_excluded": False},
        ):
            first, last = analyze_causes(
                "d",
                WINDOW,
                [logs(SLOW)],
                pool,
                occupancy=direct.model_copy(update=change) if change else None,
            )
            self.assertIn("未核实", first.conclusion)
            self.assertEqual(last, pool)
        first, last = analyze_causes("d", WINDOW, [logs(SLOW)], pool, occupancy=direct)
        self.assertIn("影响了连接排队", first.conclusion)
        self.assertEqual(last, pool)
        self.assertEqual([e.evidence_id for e in first.evidence], ["L", "H", "P"])
