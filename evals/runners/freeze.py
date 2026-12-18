"""Prepare private review material, then publish only independently approved samples."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import mkdtemp

from evals.runners.capture import Plan, plans
from evals.runners.provenance import digest
from evals.scoring.contracts import Answer, Sample, Signal, Target, validate_dataset
from lab.scenarios.control import LAB

type Interval = tuple[datetime, datetime]


def development_windows(directory: Path) -> list[Interval]:
    windows: list[Interval] = []
    for path in directory.glob("*.jsonl"):
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if "first_epoch" in row:
                windows.append(
                    (
                        datetime.fromtimestamp(row["first_epoch"], UTC),
                        datetime.fromtimestamp(row["last_epoch"], UTC),
                    )
                )
            else:
                windows.append(
                    (datetime.fromisoformat(row["start"]), datetime.fromisoformat(row["end"]))
                )
    return windows


def check_independence(samples: list[Sample], development: list[Interval]) -> None:
    windows = list(development)
    seen: set[str] = set()
    for sample in samples:
        incident = sample.pair.incident
        start, end = sample.pair.baseline.start, incident.end
        if any(start < b and end > a for a, b in windows):
            raise ValueError("overlapping capture or development interval")
        windows.append((start, end))
        payload = incident.model_dump(exclude={"start", "end", "events"})
        payload["events"] = sorted(
            json.dumps(
                {k: v for k, v in e.items() if k not in ("timestamp", "request_id")}, sort_keys=True
            )
            for e in incident.events
        )
        key = json.dumps(payload, sort_keys=True)
        if key in seen:
            raise ValueError("duplicate traffic")
        seen.add(key)


def draft_answer(plan: Plan, sample: Sample) -> Answer:
    """Use the injection plan and evaluation rubric, never a diagnosis output."""
    targets: list[Target] = []
    forbidden = {"leak", "downstream_root", "exclude_sql"}
    if plan.mode == "hold" and plan.omit != "pool_logs":
        row = sample.pair.incident
        paths: list[Signal] = []
        if (row.timeouts or 0) >= 2:
            paths.append("pool_timeout")
        if (
            (row.pending or 0) > 0
            and 600 <= (row.wait_ms or 0) <= plan.seconds * 1000
            and ((row.acquire or {}).get("mean_ms") or 0) >= 250
        ):
            paths.append("pool_wait")
        if not paths:
            raise ValueError("pool injection lacks sufficient evidence")
        for signal in paths:
            targets.append(
                Target(
                    version=1,
                    direction="pool",
                    aliases=frozenset({"pool", "连接获取受阻"}),
                    required=frozenset({signal}),
                    actions=frozenset({"check_pool", "check_sql"}),
                )
            )
    if plan.mode == "downstream" and plan.omit != "events":
        targets.append(
            Target(
                version=1,
                direction="downstream",
                aliases=frozenset({"downstream", "下游调用超时"}),
                required=frozenset({"downstream_timeout"}),
                actions=frozenset({"check_downstream"}),
            )
        )
    if plan.mode == "sql":
        if plan.omit != "events":
            targets.append(
                Target(
                    version=1,
                    direction="absolute_sql",
                    aliases=frozenset({"absolute_sql", "绝对慢查询"}),
                    required=frozenset({"slow_query"}),
                    actions=frozenset({"check_sql"}),
                )
            )
        if any(
            a.fingerprint == b.fingerprint != "other"
            and min(a.count, b.count) >= 30
            and b.p95_ms >= 2 * a.p95_ms
            and b.p95_ms - a.p95_ms >= 100
            for a in sample.pair.baseline.sql_p95
            for b in sample.pair.incident.sql_p95
        ):
            targets.append(
                Target(
                    version=1,
                    direction="sql_regression",
                    aliases=frozenset({"sql_regression", "SQL 性能退化"}),
                    required=frozenset({"sql_baseline", "sql_incident"}),
                    actions=frozenset({"check_sql"}),
                )
            )
        else:
            forbidden.add("sql_regression")
    return Answer(
        version=1,
        case_id=sample.case_id,
        scenario=plan.scenario,
        expected="normal" if plan.mode == "normal" else "locate" if targets else "abstain",
        targets=tuple(targets),
        forbidden=frozenset(forbidden),
        follow_up=frozenset({"check_logs", "check_source"}) if plan.omit else frozenset(),
    )


def verify_review(checks: dict[str, str], review: dict[str, object]) -> None:
    reviewer = review.get("reviewer")
    if (
        not isinstance(reviewer, str)
        or not reviewer.strip()
        or not checks
        or review.get("approved") != checks
    ):
        raise ValueError("independent review missing or stale")


def batch(
    private: Path, development: list[Interval]
) -> tuple[list[Sample], list[Answer], dict[str, str]]:
    samples: list[Sample] = []
    answers: list[Answer] = []
    checks: dict[str, str] = {}
    remaining = plans()
    source = digest(private / "provenance.json")
    for path in sorted((private / "captures").glob("*.json")):
        raw = path.read_bytes()
        data = json.loads(raw)
        plan = Plan(**data["plan"])
        remaining.remove(plan)
        sample = Sample.model_validate(data["sample"])
        a, b = sample.pair.baseline, sample.pair.incident
        if (
            sample.case_id != path.stem
            or sample.clock != b.end
            or (b.end - b.start).total_seconds() != plan.seconds
            or [a.requests, b.requests] != data["requests"]
        ):
            raise ValueError("capture metadata mismatch")
        answer = draft_answer(plan, sample)
        samples.append(sample)
        answers.append(answer)
        canonical = json.dumps(answer.model_dump(), sort_keys=True, default=sorted)
        checks[sample.case_id] = hashlib.sha256(
            raw + source.encode() + canonical.encode()
        ).hexdigest()
    check_independence(samples, development)
    validate_dataset(samples, answers, development=[])
    return samples, answers, checks


def prepare(root: Path, development: list[Interval]) -> dict[str, str]:
    private = root / "private"
    _, answers, checks = batch(private, development)
    with (private / "candidates.jsonl").open("x") as f:
        for answer in answers:
            print(
                json.dumps(
                    {"answer": answer.model_dump(mode="json"), "digest": checks[answer.case_id]},
                    ensure_ascii=False,
                ),
                file=f,
            )
    return checks


def freeze(root: Path, development: list[Interval]) -> None:
    private = root / "private"
    samples, answers, checks = batch(private, development)
    review = private / "review.json"
    if not review.exists():
        raise ValueError("independent review required")
    verify_review(checks, json.loads(review.read_text()))
    candidates = private / "candidates.jsonl"
    lines = candidates.read_text().splitlines()
    if len(lines) != len(answers):
        raise ValueError("candidate count changed")
    for line, answer in zip(lines, answers, strict=True):
        row = json.loads(line)
        if (
            Answer.model_validate(row["answer"]) != answer
            or row["digest"] != checks[answer.case_id]
        ):
            raise ValueError("candidate changed after preparation")
    output = root / "frozen"
    if output.exists():
        raise FileExistsError(output)
    # Publish both streams together. A failed write never blocks a fresh staging directory.
    bundle = Path(mkdtemp(dir=private))
    restricted = bundle / "private"
    restricted.mkdir(mode=0o700)
    truth = restricted / "answers.jsonl"
    with truth.open("x") as f:
        for answer in answers:
            print(answer.model_dump_json(), file=f)
    staged = bundle / "input"
    staged.mkdir()
    cases = staged / "samples.jsonl"
    with cases.open("x") as f:
        for sample in samples:
            print(sample.model_dump_json(), file=f)
    with (restricted / "manifest.json").open("x") as f:
        json.dump(
            {
                "version": 1,
                "frozen_at": datetime.now(UTC).isoformat(),
                "samples": len(samples),
                "development_windows": len(development),
                "overlaps": 0,
                "duplicate_incidents": 0,
                "sha256": {
                    p.name: digest(p)
                    for p in (
                        cases,
                        truth,
                        review,
                        candidates,
                        private / "provenance.json",
                        Path(__file__),
                    )
                },
            },
            f,
            indent=2,
        )
    for path in (cases, truth, restricted / "manifest.json"):
        path.chmod(0o400)
    bundle.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["prepare", "freeze"])
    args = parser.parse_args()
    run = prepare if args.action == "prepare" else freeze
    windows = development_windows(Path("evals/datasets/dev"))
    for file in (LAB / "dev-26-dry").glob("*.json"):
        pair = Sample.model_validate(json.loads(file.read_text())["sample"]).pair
        windows.append((pair.baseline.start, pair.incident.end))
    run(LAB / "blind-26", windows)
