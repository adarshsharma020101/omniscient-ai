"""SQLite engine: pragmas, ro/rw connections, single-writer coordinator, migrations, blob store."""
from __future__ import annotations

import os
import queue
import sqlite3
import tempfile
import threading
from concurrent.futures import Future
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

from ..util import sha256_hex, utcnow

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def _pragmas(conn: sqlite3.Connection, read_only: bool) -> None:
    if not read_only:
        conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA synchronous = FULL")
    conn.execute("PRAGMA trusted_schema = OFF")
    if read_only:
        conn.execute("PRAGMA query_only = ON")


def connect_rw(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    _pragmas(conn, read_only=False)
    return conn


def connect_ro(path: str) -> sqlite3.Connection:
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    _pragmas(conn, read_only=True)
    return conn


class Writer:
    """Bounded single-writer coordinator. Every mutation runs in one thread inside BEGIN IMMEDIATE."""

    def __init__(self, path: str, max_pending: int = 1000) -> None:
        self._path = path
        self._q: queue.Queue = queue.Queue(maxsize=max_pending)
        self._closed = False
        self._t = threading.Thread(target=self._loop, name="omni-writer", daemon=True)
        self._t.start()

    def _loop(self) -> None:
        conn = connect_rw(self._path)
        try:
            while True:
                item = self._q.get()
                if item is None:
                    break
                fut, fn = item
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    result = fn(conn)
                    conn.execute("COMMIT")
                    fut.set_result(result)
                except BaseException as exc:  # noqa: BLE001 - propagate any failure to the caller
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    fut.set_exception(exc)
        finally:
            conn.close()

    def run(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        if self._closed:
            raise RuntimeError("writer closed")
        fut: Future = Future()
        self._q.put((fut, fn))
        return fut.result()

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            self._q.put(None)
            self._t.join(timeout=10)


class BlobStore:
    """Content-addressed blobs; atomic write-temp-then-rename."""

    def __init__(self, root: str) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, sha: str) -> Path:
        return self.root / sha[:2] / sha

    def put(self, data: bytes) -> str:
        sha = sha256_hex(data)
        dest = self._path(sha)
        if dest.exists():
            return sha
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dest.parent)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, dest)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return sha

    def get(self, sha: str) -> bytes:
        data = self._path(sha).read_bytes()
        if sha256_hex(data) != sha:
            raise ValueError(f"blob {sha} is corrupt")
        return data


class Database:
    def __init__(self, path: str, blob_dir: str) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.blobs = BlobStore(blob_dir)
        self._writer: Writer | None = None
        self._lock = threading.Lock()

    @property
    def writer(self) -> Writer:
        with self._lock:
            if self._writer is None:
                self._writer = Writer(self.path)
            return self._writer

    def write(self, fn: Callable[[sqlite3.Connection], Any]) -> Any:
        return self.writer.run(fn)

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = connect_ro(self.path)
        try:
            yield conn
        finally:
            conn.close()

    def migrate(self) -> list[str]:
        conn = connect_rw(self.path)
        applied: list[str] = []
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL)")
            done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
            for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
                if f.stem in done:
                    continue
                conn.executescript("BEGIN;\n" + f.read_text(encoding="utf-8") + "\nCOMMIT;")
                conn.execute("INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)", (f.stem, utcnow()))
                applied.append(f.stem)
        finally:
            conn.close()
        return applied

    def close(self) -> None:
        if self._writer:
            self._writer.close()
            self._writer = None
