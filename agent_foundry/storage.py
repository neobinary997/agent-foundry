"""Single-instance, local SQLite history. Only redacted records cross the storage boundary."""

import json
import os
import sqlite3
import stat
from collections.abc import Callable
from contextlib import AbstractContextManager, ExitStack
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from threading import Lock
from types import MappingProxyType, TracebackType

from .authorization import CallContext
from .runs import AgentRun, MemoryRunStore, RunEvent, RunStatus, StorageError, redact_credentials
from .runtime import ToolEvent, Usage
from .sessions import Session, SessionIndex


def _encode_session(session: Session) -> str:
    return json.dumps(
        {
            "owner": asdict(session.owner),
            "agent_id": session.agent_id,
            "version": session.version,
            "runtime": session.runtime,
            "fingerprint": session.fingerprint,
            "tools": {service: sorted(names) for service, names in session.tools.items()},
        }
    )


class _SQLiteSessions(SessionIndex):
    def __init__(self, db: sqlite3.Connection) -> None:
        super().__init__()
        self._db = db
        self.uncertain: set[str] = set()
        # Load authorization metadata without reading native identifiers.
        for session_id, payload in db.execute("SELECT id, metadata FROM sessions"):
            data = json.loads(payload)
            data["owner"] = CallContext(**data["owner"])
            data["tools"] = MappingProxyType(
                {name: frozenset(tools) for name, tools in data["tools"].items()}
            )
            self._sessions[session_id] = Session(id=session_id, persist=True, **data)

    def native_id(self, session_id: str) -> str | None:
        if session_id in self.uncertain:
            return None
        row = self._db.execute(
            "SELECT native_id FROM sessions WHERE id=?", (session_id,)
        ).fetchone()
        return str(row[0]) if row and row[0] is not None else None

    def save_native_id(self, session_id: str, native_id: str | None) -> None:
        if self._sessions[session_id].persist:
            self._db.execute("UPDATE sessions SET native_id=? WHERE id=?", (native_id, session_id))


def _decode_run(payload: str) -> AgentRun:
    data = json.loads(payload)
    data["status"] = RunStatus(data["status"])
    for field in ("created_at", "started_at", "ended_at"):
        if data[field] is not None:
            data[field] = datetime.fromisoformat(data[field])
    if data["usage"] is not None:
        data["usage"] = Usage(**data["usage"])
    data["events"] = ()
    return AgentRun(**data)


def _decode_event(payload: str) -> RunEvent:
    data = json.loads(payload)
    if data["tool"] is not None:
        data["tool"] = ToolEvent(**data["tool"])
    if data["usage"] is not None:
        data["usage"] = Usage(**data["usage"])
    return RunEvent(**data)


_creation_lock = Lock()


def _private_file(path: Path) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError("执行记录必须是仅允许当前用户访问的普通文件")
    return info


class SQLiteRunStore(MemoryRunStore, AbstractContextManager["SQLiteRunStore"]):
    """Open one history file per framework. Keep the context open until all runs finish."""

    def __init__(self, path: Path, *, redact: Callable[[str], str] = redact_credentials) -> None:
        path = path.absolute()
        # Closing any independent fd drops this process's SQLite locks on the inode.
        # Only open new files, and close before another thread can connect.
        with _creation_lock:
            try:
                fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            except FileExistsError:
                pass
            else:
                os.close(fd)
        info = _private_file(path)
        with ExitStack() as stack:
            self._db = sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True, timeout=0)
            stack.callback(self._db.close)
            if not os.path.samestat(info, _private_file(path)):
                raise PermissionError("执行记录文件在打开期间被替换")
            # A second framework must not recover work that is still running.
            self._db.execute("PRAGMA locking_mode=EXCLUSIVE")
            self._db.execute("BEGIN EXCLUSIVE")
            self._db.executescript("""
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, metadata TEXT NOT NULL, native_id TEXT
                );
                CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, record TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS events (
                    run_id TEXT NOT NULL, seq INTEGER NOT NULL, event TEXT NOT NULL,
                    PRIMARY KEY (run_id, seq)
                );
            """)
            self._index = _SQLiteSessions(self._db)
            super().__init__(redact, sessions=self._index)
            for run_id, payload in self._db.execute("SELECT id, record FROM runs"):
                self._runs[run_id] = _decode_run(payload)
                self._events[run_id] = []
            for run_id, payload in self._db.execute(
                "SELECT run_id, event FROM events ORDER BY run_id, seq"
            ):
                self._events[run_id].append(_decode_event(payload))
            for run in self._runs.values():
                if run.status == RunStatus.RUNNING:
                    # Invalidate the uncertain mapping in the same transaction as the terminal event.
                    self._index.uncertain.add(run.session_id)
                    self.finish(run.id, RunStatus.FAILED, error="进程中断，原生会话状态未知")
                elif run.status == RunStatus.PENDING:
                    self.finish(run.id, RunStatus.CANCELLED, error="排队期间进程中断")
            self._stack = stack.pop_all()

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._stack.close()

    def _write(self, run: AgentRun, event: RunEvent, native_id: str | None) -> None:
        session = self.sessions.get(run.session_id)
        if session is None:
            raise ValueError("缺少会话元数据")
        if not session.persist:
            return
        try:
            self._commit(run, event, native_id, session)
        except sqlite3.Error:
            # The Runtime may have advanced even when its completion was rolled back.
            previous = self._runs.get(run.id)
            if previous is not None and previous.status == RunStatus.RUNNING:
                self._index.uncertain.add(run.session_id)
            raise StorageError("执行记录存储失败") from None

    def _commit(
        self, run: AgentRun, event: RunEvent, native_id: str | None, session: Session
    ) -> None:
        # Publish the event, status and native mapping together or roll all three back.
        with self._db:
            if event.sequence == 1:
                self._db.execute(
                    "INSERT OR IGNORE INTO sessions(id,metadata) VALUES(?,?)",
                    (session.id, _encode_session(session)),
                )
            self._db.execute(
                "INSERT INTO runs VALUES(?,?) ON CONFLICT(id) DO UPDATE SET record=excluded.record",
                (run.id, json.dumps(asdict(run), default=datetime.isoformat)),
            )
            self._db.execute(
                "INSERT INTO events VALUES(?,?,?)",
                (run.id, event.sequence, json.dumps(asdict(event))),
            )
            if session.id in self._index.uncertain:
                self.sessions.save_native_id(session.id, None)
            else:
                super()._write(run, event, native_id)
