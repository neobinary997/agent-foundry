import unittest
from datetime import UTC, datetime, timedelta

from opspilot.diagnosis.models import Snapshot

from evals.runners.capture import make_sample, plans


class CaptureTests(unittest.TestCase):
    def test_anonymous_pair(self):
        now = datetime(2026, 1, 1, tzinfo=UTC)
        step = timedelta(seconds=10)
        event = {
            "request_id": "original",
            "event": "request",
            "truth": "hold",
            "message": "private",
        }
        sample = make_sample(
            Snapshot(start=now - step, end=now),
            Snapshot(start=now, end=now + step, events=[event, event]),
        )
        self.assertEqual(sample.clock, now + step)
        self.assertNotIn("original", sample.model_dump_json())
        self.assertNotIn("private", sample.model_dump_json())
        self.assertEqual(sample.pair.incident.events[0], sample.pair.incident.events[1])
        self.assertEqual(len(set(plans())), 30)

    def test_missing_evidence_does_not_leave_raw_events(self):
        from evals.runners.capture import omit_evidence

        now = datetime(2026, 1, 1, tzinfo=UTC)
        step = timedelta(seconds=9)
        pair = make_sample(
            Snapshot(start=now - step, end=now),
            Snapshot(start=now, end=now + step, events=[{"event": "pool"}], timeouts=9),
        ).pair
        omit_evidence(pair, "pool_logs")
        self.assertEqual(pair.incident.events, [])
        self.assertIsNone(pair.incident.timeouts)
        self.assertEqual(set(pair.incident.tool_errors), {"inspect_pool", "search_logs"})

    def test_repeated_traffic_and_overlapping_windows_are_rejected(self):
        from evals.runners.freeze import check_independence

        now = datetime(2026, 1, 1, tzinfo=UTC)
        step = timedelta(seconds=9)

        def example(offset, ms):
            middle = now + step * offset
            return make_sample(
                Snapshot(start=middle - step, end=middle),
                Snapshot(
                    start=middle,
                    end=middle + step,
                    events=[
                        {
                            "request_id": "new",
                            "event": "request",
                            "timestamp": middle.isoformat(),
                            "ms": ms,
                        }
                    ],
                ),
            )

        a = example(0, 10)
        check_independence([a, example(2, 11)], [])
        with self.assertRaisesRegex(ValueError, "traffic"):
            check_independence([a, example(2, 10)], [])
        with self.assertRaisesRegex(ValueError, "overlap"):
            check_independence([a, example(1, 20)], [])
        with self.assertRaisesRegex(ValueError, "overlap"):
            check_independence([a], [(now, now + step)])

    def test_sql_requires_matching_fingerprint_and_sufficient_counts(self):
        from evals.runners.capture import Plan
        from evals.runners.freeze import draft_answer
        from evals.scoring.contracts import Scenario

        now = datetime(2026, 1, 1, tzinfo=UTC)
        step = timedelta(seconds=10)

        def directions(count, ms, fp):
            row = make_sample(
                Snapshot(
                    start=now - step,
                    end=now,
                    sql_p95=[{"fingerprint": "a", "count": 32, "p95_ms": 100}],
                ),
                Snapshot(
                    start=now,
                    end=now + step,
                    sql_p95=[{"fingerprint": fp, "count": count, "p95_ms": ms}],
                ),
            )
            return [
                t.direction for t in draft_answer(Plan(Scenario.SQL, "sql", 10, 2), row).targets
            ]

        self.assertEqual(directions(29, 200, "a"), ["absolute_sql"])
        self.assertEqual(directions(30, 200, "b"), ["absolute_sql"])
        self.assertEqual(directions(30, 199, "a"), ["absolute_sql"])
        self.assertEqual(directions(30, 200, "a"), ["absolute_sql", "sql_regression"])

    def test_freeze_requires_individual_approval_of_exact_inputs(self):
        from evals.runners.freeze import verify_review

        checks = {"a": "hash-a", "b": "hash-b"}
        review = {"reviewer": "independent", "approved": checks.copy()}
        verify_review(checks, review)
        for invalid in ({"a": "hash-a"}, {"a": "changed", "b": "hash-b"}, {}):
            with self.assertRaises(ValueError):
                verify_review(checks, dict(review, approved=invalid))

    def test_freeze_is_write_once_and_keeps_truth_private(self):
        import json
        from dataclasses import asdict
        from pathlib import Path
        from tempfile import TemporaryDirectory

        from evals.runners.freeze import freeze, prepare
        from evals.scoring.contracts import Sample

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            private = root / "private"
            captures = private / "captures"
            captures.mkdir(parents=True)
            (private / "provenance.json").write_text("{}")
            for i, plan in enumerate(plans()):
                now = datetime(2026, 1, 1, tzinfo=UTC) + timedelta(minutes=i)
                step = timedelta(seconds=plan.seconds)
                sample = make_sample(
                    Snapshot(start=now - step, end=now, requests=1),
                    Snapshot(start=now, end=now + step, requests=i + 1, timeouts=2),
                )
                (captures / f"{sample.case_id}.json").write_text(
                    json.dumps(
                        {
                            "plan": asdict(plan),
                            "sample": sample.model_dump(mode="json"),
                            "requests": [1, i + 1],
                        }
                    )
                )
            checks = prepare(root, [])
            with self.assertRaises(ValueError):
                freeze(root, [])
            self.assertFalse((root / "frozen/input").exists())
            (private / "review.json").write_text(
                json.dumps({"reviewer": "synthetic", "approved": checks})
            )
            candidates = private / "candidates.jsonl"
            original = candidates.read_text()
            candidates.write_text(original.replace("downstream_root", "changed", 1))
            with self.assertRaisesRegex(ValueError, "candidate"):
                freeze(root, [])
            candidates.write_text(original)
            freeze(root, [])

            rows = (root / "frozen/input/samples.jsonl").read_text().splitlines()
            self.assertEqual(len({Sample.model_validate_json(r).case_id for r in rows}), 30)
            self.assertEqual(
                len((root / "frozen/private/answers.jsonl").read_text().splitlines()), 30
            )
            self.assertEqual(
                list((root / "frozen/input").iterdir()), [root / "frozen/input/samples.jsonl"]
            )
            with self.assertRaises(FileExistsError):
                freeze(root, [])

    def test_unknown_mask_is_rejected(self):
        from evals.runners.capture import Plan

        with self.assertRaises(ValueError):
            Plan("missing", "hold", 10, 15, omit="typo")

    def test_pool_answer_tracks_only_supported_paths(self):
        from evals.runners.capture import Plan
        from evals.runners.freeze import draft_answer
        from evals.scoring.contracts import Scenario

        now = datetime(2026, 1, 1, tzinfo=UTC)
        step = timedelta(seconds=9)
        row = make_sample(
            Snapshot(start=now - step, end=now),
            Snapshot(
                start=now,
                end=now + step,
                pending=1,
                wait_ms=600,
                acquire={"mean_ms": 250},
                timeouts=2,
            ),
        )
        plan = Plan(Scenario.POOL, "hold", 9, 15)
        self.assertEqual(
            {s for t in draft_answer(plan, row).targets for s in t.required},
            {"pool_wait", "pool_timeout"},
        )
        row.pair.incident.timeouts = 1
        self.assertEqual(draft_answer(plan, row).targets[0].required, {"pool_wait"})
        row.pair.incident.wait_ms = None
        with self.assertRaises(ValueError):
            draft_answer(plan, row)
