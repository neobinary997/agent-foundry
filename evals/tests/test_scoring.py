import unittest
from datetime import UTC, datetime, timedelta

from pydantic import ValidationError

from evals.scoring.contracts import Answer, Run, Sample, Scenario, Target, validate_dataset
from evals.scoring.rules import score


def sample(n):
    end = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=2 * n)
    step = timedelta(minutes=1)
    return Sample(
        version=1,
        case_id=f"{n:032x}",
        clock=end,
        question="订单服务当前是否异常？请指出阻塞点、依据和下一步检查。",
        pair={
            "baseline": {"start": end - step * 2, "end": end - step},
            "incident": {
                "start": end - step,
                "end": end,
                "events": [{"event": "request", "truth": "hold"}],
            },
        },
    )


def answer(n=0, scenario="pool", expected="locate"):
    direction = {"missing": "pool", "sql": "absolute_sql"}.get(scenario, scenario)
    target = {
        "version": 1,
        "direction": direction,
        "aliases": [direction],
        "required": {"absolute_sql": ["slow_query"], "downstream": ["downstream_timeout"]}.get(
            direction, ["pool_wait", "pool_timeout"]
        ),
        "actions": ["check_sql"],
    }
    return Answer(
        version=1,
        case_id=f"{n:032x}",
        scenario=scenario,
        expected=expected,
        targets=[target] if expected == "locate" else [],
        forbidden=["leak"],
        follow_up=["check_logs"],
    )


CLAIM = {
    "version": 1,
    "direction": "pool",
    "citations": {"pool_wait": "e1", "pool_timeout": "e2"},
    "actions": ["check_sql"],
}


def result(**changes):
    return Run.model_validate(
        {
            "version": 1,
            "case_id": "0" * 32,
            "revision": "dev",
            "arm": "B",
            "repeat": 1,
            "model": "fixture",
            "status": "completed",
            "fallback": False,
            "outcome": "locate",
            "claims": [CLAIM],
            "elapsed_ms": 50,
            "tool_calls": 6,
            "tool_failures": 0,
            "input_tokens": None,
            "output_tokens": None,
            **changes,
        }
    )


class Contracts(unittest.TestCase):
    def test_input_boundary(self):
        row = sample(0)
        self.assertNotIn("truth", row.model_dump_json())
        self.assertEqual(Sample.model_validate_json(row.model_dump_json()), row)
        for extra in (
            {"scenario": "pool"},
            {"case_id": "hold"},
            {"version": 2},
            {"question": "连接池故障"},
            {"clock": row.pair.baseline.start},
        ):
            with self.assertRaises(ValidationError):
                Sample.model_validate(row.model_dump() | extra)
        for field in ("start", "end"):
            data = row.model_dump()
            data["pair"]["incident"][field] += timedelta(seconds=1)
            with self.assertRaises(ValidationError):
                Sample.model_validate(data)

    def test_freeze(self):
        samples = [sample(i) for i in range(30)]
        keys = []
        for scenario in Scenario:
            for index in range(6):
                expected = (
                    "normal"
                    if scenario == "normal"
                    else "abstain"
                    if scenario == "missing" and index
                    else "locate"
                )
                keys.append(answer(len(keys), scenario, expected))
        validate_dataset(samples, keys[::-1], development=[sample(31)])
        for cases, answers, dev in [
            (samples, keys[:-1], []),
            (samples[:-1], keys[:-1], []),
            (samples, keys, [samples[0]]),
            (samples, keys[:-1] + [keys[0]], []),
            (samples, keys, [sample(0).model_copy(update={"case_id": "a" * 32})]),
            (samples, keys[:-6] + [answer(i, "missing", "abstain") for i in range(24, 30)], []),
        ]:
            with self.assertRaises(ValueError):
                validate_dataset(cases, answers, development=dev)

    def test_sql_needs_both_windows(self):
        data = {
            "version": 1,
            "direction": "sql_regression",
            "aliases": ["SQL 性能退化"],
            "required": ["sql_incident"],
            "actions": ["check_sql"],
        }
        with self.assertRaises(ValidationError):
            Target.model_validate(data)
        Target.model_validate(data | {"required": ["sql_baseline", "sql_incident"]})

    def test_direction(self):
        self.assertTrue(score(answer(), result()).hit)
        self.assertTrue(score(answer(scenario="missing"), result()).hit)
        for run in [
            result(status="timeout", reason="deadline"),
            result(inferences=["leak"]),
            result(status="partial", reason="budget"),
            result(claims=[]),
            result(claims=[CLAIM | {"actions": []}, CLAIM | {"citations": {}}]),
        ]:
            self.assertFalse(score(answer(), run).hit)
        with self.assertRaises(ValueError):
            score(answer(1), result())

    def test_abstention(self):
        key = answer(0, "missing", "abstain")
        data = {
            "outcome": "abstain",
            "claims": [],
            "checked": ["pool"],
            "gaps": ["sql"],
            "actions": ["check_logs"],
        }
        self.assertTrue(score(key, result(**data)).correct_abstention)
        for field in ("checked", "gaps", "actions"):
            self.assertFalse(score(key, result(**(data | {field: []}))).correct_abstention)
        self.assertFalse(score(key, result()).correct_abstention)

    def test_review_and_failure(self):
        key = answer(0, "normal", "normal")
        self.assertTrue(score(key, result()).false_alarm)
        self.assertIsNone(score(key, result()).supported)
        self.assertEqual(score(key, result(review=[])).statements, 0)
        row = score(
            key,
            result(
                outcome="normal", claims=[], review=[True, False], fallback=True, reason="model"
            ),
        )
        self.assertEqual((row.supported, row.statements), (1, 2))
        self.assertTrue(row.fallback)
        self.assertFalse(row.false_alarm)
        self.assertIsNone(row.hit)
        with self.assertRaises(ValidationError):
            result(status="timeout")
