import sqlite3
from dataclasses import replace
from datetime import datetime
from typing import TYPE_CHECKING

from agent_foundry.framework.audit import AuditReason
from agent_foundry.framework.authorization import AgentAction, CallContext, GrantKey
from agent_foundry.framework.interfaces.submission import (
    CapacityExceeded,
    Run,
    RunEvent,
    Session,
    SubmissionDenied,
)

from .usage import SQLiteUsage

if TYPE_CHECKING:
    from agent_foundry.framework.interfaces.usage import UsageRecord

    from .storage import _Transaction


RUN_SCHEMA = {
    "runs": """
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY NOT NULL,
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            request_id TEXT NOT NULL,
            queued_at TEXT NOT NULL,
            engine TEXT NOT NULL,
            model TEXT NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            error_code TEXT,
            UNIQUE (session_id, run_id)
        )
    """,
    "run_events": """
        CREATE TABLE run_events (
            run_id TEXT NOT NULL REFERENCES runs(run_id),
            sequence INTEGER NOT NULL CHECK (sequence > 0),
            occurred_at TEXT NOT NULL,
            kind TEXT NOT NULL,
            text TEXT,
            PRIMARY KEY (run_id, sequence),
            CHECK ((sequence = 1) = (kind = 'PENDING')),
            CHECK (kind = 'DELTA' OR text IS NULL)
        )
    """,
}


def _run(row: sqlite3.Row) -> Run:
    return Run(
        row["run_id"],
        row["session_id"],
        row["request_id"],
        datetime.fromisoformat(row["queued_at"]),
        row["engine"],
        row["model"],
        datetime.fromisoformat(row["started_at"]) if row["started_at"] else None,
        datetime.fromisoformat(row["ended_at"]) if row["ended_at"] else None,
        AuditReason(row["error_code"]) if row["error_code"] else None,
    )


def _event(row: sqlite3.Row) -> RunEvent:
    return RunEvent(
        row["run_id"],
        row["sequence"],
        datetime.fromisoformat(row["occurred_at"]),
        row["kind"],
        row["text"],
    )


class SQLiteRuns:
    def __init__(self, transaction: "_Transaction") -> None:
        self._transaction = transaction
        self._usage = SQLiteUsage(transaction)
        self._submitted: dict[str, tuple[Session, CallContext]] = {}
        self._started: dict[str, str] = {}
        self._releases: set[str] = set()

    def append_usage(self, record: "UsageRecord") -> None:
        self._usage.append(record)

    def list_usage(self, run_id: str) -> tuple["UsageRecord", ...]:
        return self._usage.list_records(run_id)

    def recoverable_runs(self) -> tuple[Run, ...]:
        rows = self._transaction.connection.execute(
            """SELECT runs.* FROM runs LEFT JOIN sessions USING (session_id)
            WHERE runs.ended_at IS NULL OR sessions.active_run_id = runs.run_id
            ORDER BY runs.rowid"""
        )
        occupied = tuple(_run(row) for row in rows)
        if occupied:
            self._transaction.executors.confirm_loss()
        return occupied

    def check_capacity(self, capacity: int) -> None:
        if type(capacity) is not int or capacity < 1:
            raise ValueError("排队容量须为正整数")
        # 首问先占用会话再插入执行，尚未插入的本轮不重复计数。
        count = self._transaction.connection.execute(
            "SELECT COUNT(*) FROM sessions JOIN runs ON active_run_id = run_id"
        ).fetchone()[0]
        if count >= capacity:
            raise CapacityExceeded("排队容量已满")

    def insert_run(self, run: Run, capacity: int, actor: CallContext) -> None:
        if type(run) is not Run or run.status != "PENDING":
            raise ValueError("只能提交 PENDING 执行")
        self.check_capacity(capacity)
        session = self._transaction.sessions.get_session(run.session_id)
        if session is None or session.active_run_id != run.run_id:
            raise ValueError("执行未占用会话")
        self._transaction.executors.register()
        self._transaction.connection.execute(
            """INSERT INTO runs (run_id, session_id, request_id, queued_at, engine, model)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (
                run.run_id,
                run.session_id,
                run.request_id,
                run.queued_at.isoformat(),
                run.engine,
                run.model,
            ),
        )
        self._submitted[run.run_id] = session, actor

    def submitted_for(self, run_id: str, session_id: str) -> bool:
        submission = self._submitted.get(run_id)
        return submission is not None and submission[0].session_id == session_id

    def validate_commit(self) -> None:
        for session_id in self._started.values():
            if self._transaction.sessions.get_recovery_mapping(session_id) is not None:
                raise ValueError("启动追问时须使用原生映射")
        for run_id, (session, actor) in self._submitted.items():
            if self.get_event(run_id, 1) is None:
                raise ValueError("执行须关联首事件")
            if not session.allows_actor(actor):
                raise SubmissionDenied("无权访问会话")
            if not AgentAction.DEBUG.covers_all_agents(actor):
                key = GrantKey(
                    actor.principal_kind, actor.principal_id, actor.scope, session.agent_id
                )
                grant = self._transaction.grants.get_grant(key)
                if grant is None or AgentAction.DEBUG not in grant.actions:
                    raise SubmissionDenied("调试授权已失效")
        for run_id in self._releases:
            if self._transaction.connection.execute(
                "SELECT 1 FROM sessions WHERE active_run_id = ?", (run_id,)
            ).fetchone():
                raise ValueError("执行终态须与会话释放一起提交")

    def get_run(self, run_id: str) -> Run | None:
        row = self._transaction.connection.execute(
            "SELECT * FROM runs WHERE run_id = ?", (run_id,)
        ).fetchone()
        return _run(row) if row else None

    def list_runs(self) -> tuple[Run, ...]:
        rows = self._transaction.connection.execute("SELECT * FROM runs ORDER BY rowid")
        return tuple(_run(row) for row in rows)

    def _active_run(self, run_id: str, *expected: str) -> Run:
        run = self.get_run(run_id)
        if run is None:
            raise LookupError("执行不存在")
        if run.status not in expected or run_id in self._submitted:
            raise RuntimeError("执行状态已变化")
        self._transaction.sessions.require_occupancy(run)
        return run

    def start_run(self, run_id: str, at: datetime) -> None:
        run = self._active_run(run_id, "PENDING")
        self._advance(replace(run, started_at=at), at)
        self._started[run_id] = run.session_id

    def started_for(self, run_id: str, session_id: str) -> bool:
        return self._started.get(run_id) == session_id

    def finish_run(
        self,
        run_id: str,
        at: datetime,
        *,
        error_code: AuditReason | None = None,
        model: str | None = None,
    ) -> None:
        if error_code is not None and not isinstance(error_code, AuditReason):
            raise ValueError("无效的执行错误类别")
        if error_code == AuditReason.CANCELLED:
            run = self._active_run(run_id, "PENDING", "RUNNING")
        else:
            expected = "PENDING" if error_code == AuditReason.QUEUE_TIMEOUT else "RUNNING"
            run = self._active_run(run_id, expected)
        finished = replace(run, ended_at=at, error_code=error_code, model=model or run.model)
        self._advance(finished, at)
        if not finished.defers_session_release:
            self._releases.add(run_id)

    def _advance(self, run: Run, at: datetime) -> None:
        # BEGIN IMMEDIATE 在状态复核到事件落库期间排除其他写者。
        self._transaction.connection.execute(
            """UPDATE runs SET started_at = ?, ended_at = ?, error_code = ?, model = ?
            WHERE run_id = ?""",
            (
                run.started_at.isoformat() if run.started_at else None,
                run.ended_at.isoformat() if run.ended_at else None,
                run.error_code,
                run.model,
                run.run_id,
            ),
        )
        self._write_event(RunEvent(run.run_id, self._next_sequence(run.run_id), at, run.status))

    def _next_sequence(self, run_id: str) -> int:
        row = self._transaction.connection.execute(
            "SELECT MAX(sequence) FROM run_events WHERE run_id = ?", (run_id,)
        ).fetchone()
        return int(row[0]) + 1

    def append_fragment(self, run_id: str, at: datetime, text: str | None) -> None:
        self._active_run(run_id, "RUNNING")
        self._write_event(RunEvent(run_id, self._next_sequence(run_id), at, "DELTA", text))

    def append_event(self, event: RunEvent) -> None:
        if event.run_id not in self._submitted:
            raise LookupError("执行不存在")
        if type(event.sequence) is not int or event.sequence != 1:
            raise ValueError("首事件序号无效")
        self._write_event(event)

    def _write_event(self, event: RunEvent) -> None:
        self._transaction.connection.execute(
            """INSERT INTO run_events (run_id, sequence, occurred_at, kind, text)
            VALUES (?, ?, ?, ?, ?)""",
            (event.run_id, event.sequence, event.occurred_at.isoformat(), event.kind, event.text),
        )

    def get_event(self, run_id: str, sequence: int) -> RunEvent | None:
        if not 1 <= sequence < 2**63:
            return None
        row = self._transaction.connection.execute(
            "SELECT * FROM run_events WHERE run_id = ? AND sequence = ?", (run_id, sequence)
        ).fetchone()
        return _event(row) if row else None

    def event_page(self, run_id: str, after_sequence: int, limit: int) -> tuple[RunEvent, ...]:
        if after_sequence >= 2**63:
            return ()
        rows = self._transaction.connection.execute(
            """SELECT * FROM run_events WHERE run_id = ? AND sequence > ?
            ORDER BY sequence LIMIT ?""",
            (run_id, after_sequence, limit),
        )
        return tuple(_event(row) for row in rows)

    def list_events(self) -> tuple[RunEvent, ...]:
        rows = self._transaction.connection.execute(
            """SELECT run_events.* FROM run_events JOIN runs USING (run_id)
            ORDER BY runs.rowid, sequence"""
        )
        return tuple(_event(row) for row in rows)
