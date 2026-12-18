import unittest
from unittest.mock import AsyncMock, Mock

from opspilot.diagnosis.report import Finding, LockedReport, VerifiedEvidence, render_report
from opspilot.runtime import ModelError
from pydantic import ValidationError


def evidence(key, summary, diagnosis="d"):
    return VerifiedEvidence(diagnosis_id=diagnosis, evidence_id=key, summary=summary)


def sample(**override):
    return {
        "diagnosis_id": "d",
        "selections": [
            {"evidence_id": "E1", "action": "check_sql", **override},
            {"evidence_id": "E2", "action": "check_sql"},
        ],
    }


class ReportTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.report = LockedReport(
            diagnosis_id="d",
            outcome="已定位阻塞点",
            findings=(
                Finding(
                    conclusion="连接获取受阻",
                    status="已确认",
                    evidence=(evidence("E1", "获取超时 2 次"),),
                    actions=("check_pool", "check_sql"),
                ),
                Finding(
                    conclusion="慢 SQL 与排队的关联",
                    status="待核实",
                    evidence=(evidence("E2", "SQL 耗时增加"),),
                    actions=("check_sql",),
                ),
            ),
            gaps=("缺少连接占用时间",),
        )

    async def test_rejects_invalid_output_twice(self):
        for invalid in (
            sample() | {"diagnosis_id": "other"},
            sample(evidence_id="unknown"),
            sample(evidence_id="E2"),
            sample(action="restart"),
            sample(action="check_logs"),
            sample(explanation="慢 SQL 已导致排队"),
            sample() | {"gaps": []},
            sample() | {"selections": []},
        ):
            with self.subTest(invalid=invalid):
                propose = AsyncMock(return_value=invalid)
                result = await render_report(self.report, propose, lambda: True)
                self.assertEqual(propose.await_count, 2)
                self.assertTrue(propose.await_args.args[1])
                self.assertTrue(result.used_template)
                self.assertEqual(result.locked, self.report)
                self.assertNotIn("已导致", result.summary)
                self.assertIn("【待核实】慢 SQL", result.summary)
                self.assertIn("缺少连接占用时间", result.summary)
                self.assertIn("[E1]", result.summary)
                self.assertIn("[E2]", result.summary)

    async def test_successful_retry(self):
        propose = AsyncMock(side_effect=[sample(action="restart"), sample()])
        result = await render_report(self.report, propose, lambda: True)
        self.assertEqual(result.attempts, 2)
        self.assertFalse(result.used_template)
        self.assertIn("对照同窗慢查询", result.summary)
        self.assertIn("重点观察 [E1]", result.summary)

    async def test_budget_and_unavailable(self):
        for allowed, response, calls in (
            ([False], None, 0),
            ([True, False], {}, 1),
            ([True], ModelError("offline"), 1),
            ([True], TimeoutError(), 1),
        ):
            propose = AsyncMock(side_effect=[response])
            result = await render_report(self.report, propose, Mock(side_effect=allowed))
            self.assertEqual(propose.await_count, calls)
            self.assertTrue(result.used_template)
            self.assertEqual(result.summary, (await render_report(self.report)).summary)

    def test_no_cross_diagnosis_or_ambiguous_references_even_in_template(self):
        for item in (evidence("E1", "other", "foreign"), evidence("E1", "other")):
            with self.assertRaises(ValidationError):
                LockedReport(
                    diagnosis_id="d",
                    outcome="观察",
                    findings=(
                        *self.report.findings,
                        Finding(
                            conclusion="检查",
                            status="观察",
                            evidence=(item,),
                            actions=("check_pool",),
                        ),
                    ),
                )
