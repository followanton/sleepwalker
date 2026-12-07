"""SQLite storage for Sleepwalker local mode.

One database file (sleepwalker.db in the data directory) holds what the local
MCP tools read: AI Visibility runs with their probes and probe results, and
direct Content Intelligence runs. There are no users, tokens, credits or
saved tests here.

The run and probe state machine follows the engine's SQL functions
(claim_visibility_probes, complete_visibility_probe, cancel_visibility_run,
claim_content_runs and complete_owned_content_run in the engine's database
migration), minus leases and billing.

Several local MCP servers can share one data directory (for example two MCP
clients on the same machine). Each process holds an exclusive lock on its own
file under locks/ for as long as it runs. A run whose owning process no longer
holds its lock can never finish, so it is marked stopped.

The data directory and the database are private to the user who runs the
server. On POSIX systems an existing folder or file that another user owns is
refused, and one with broader permissions is tightened.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import re
import sqlite3
import stat
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Collection, Dict, Iterable, Iterator, List, Mapping, Optional, Sequence, Tuple

from local_views import (
    _build_visibility_ca_result,
    _merge_visibility_result_probe_metadata,
)
from sleepwalker.storable import storable_text

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]

try:  # Windows
    import msvcrt
except ImportError:  # POSIX
    msvcrt = None  # type: ignore[assignment]


logger = logging.getLogger(__name__)

DB_FILENAME = "sleepwalker.db"
LOCKS_DIRNAME = "locks"
SCHEMA_VERSION = 1
BUSY_TIMEOUT_SECONDS = 10.0

VISIBILITY_ACTIVE_STATUSES = ("queued", "running")
VISIBILITY_TERMINAL_STATUSES = ("completed", "partially_completed", "failed", "cancelled")
PROBE_TERMINAL_STATUSES = ("succeeded", "errored", "timed_out", "cancelled")
PROBE_COMPLETION_STATUSES = frozenset(PROBE_TERMINAL_STATUSES)
CONTENT_ACTIVE_STATUSES = ("queued", "running")

_JSON_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "visibility_runs": ("competitors", "summary", "metadata", "compatibility_ca_result"),
    "visibility_probes": ("metadata",),
    "visibility_probe_results": (
        "citations",
        "body_mentions",
        "citation_mentions",
        "competitor_mentions",
        "provider_metadata",
    ),
    "content_runs": ("ca_result", "metadata"),
}
_BOOL_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "visibility_probe_results": ("mentioned",),
}

# Columns that list views read; the stored result payload stays out of them.
_VISIBILITY_RUN_LIST_COLUMNS = (
    "id, created_at, updated_at, started_at, completed_at, source, status, url, "
    "target_entity, competitors, language, country, requested_probe_count, "
    "queued_probe_count, running_probe_count, succeeded_probe_count, "
    "errored_probe_count, cancelled_probe_count, idempotency_key, summary, "
    "error_code, error_message, metadata, owner_instance_id"
)
_CONTENT_RUN_LIST_COLUMNS = (
    "id, created_at, updated_at, started_at, completed_at, source, status, url, "
    "language, country, analysis_depth, extraction_mode, overall_score, "
    "overall_band, explanation, idempotency_key, error_code, error_message, "
    "metadata, owner_instance_id"
)

_INSTANCE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_MIGRATIONS: Dict[int, Tuple[str, ...]] = {
    1: (
        """
        CREATE TABLE visibility_runs (
          id TEXT PRIMARY KEY,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          started_at TEXT,
          completed_at TEXT,
          source TEXT NOT NULL DEFAULT 'mcp',
          status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN (
            'queued', 'running', 'completed', 'partially_completed', 'failed', 'cancelled'
          )),
          url TEXT NOT NULL,
          target_entity TEXT NOT NULL,
          competitors TEXT NOT NULL DEFAULT '[]',
          language TEXT NOT NULL DEFAULT 'en',
          country TEXT NOT NULL DEFAULT 'US',
          requested_probe_count INTEGER NOT NULL DEFAULT 0 CHECK (requested_probe_count >= 0),
          queued_probe_count INTEGER NOT NULL DEFAULT 0 CHECK (queued_probe_count >= 0),
          running_probe_count INTEGER NOT NULL DEFAULT 0 CHECK (running_probe_count >= 0),
          succeeded_probe_count INTEGER NOT NULL DEFAULT 0 CHECK (succeeded_probe_count >= 0),
          errored_probe_count INTEGER NOT NULL DEFAULT 0 CHECK (errored_probe_count >= 0),
          cancelled_probe_count INTEGER NOT NULL DEFAULT 0 CHECK (cancelled_probe_count >= 0),
          idempotency_key TEXT,
          compatibility_ca_result TEXT,
          summary TEXT NOT NULL DEFAULT '{}',
          error_code TEXT,
          error_message TEXT,
          metadata TEXT NOT NULL DEFAULT '{}',
          owner_instance_id TEXT
        )
        """,
        """
        CREATE UNIQUE INDEX visibility_runs_idempotency_idx
          ON visibility_runs (source, idempotency_key)
          WHERE idempotency_key IS NOT NULL
        """,
        "CREATE INDEX visibility_runs_created_idx ON visibility_runs (created_at, id)",
        "CREATE INDEX visibility_runs_status_idx ON visibility_runs (status)",
        """
        CREATE TABLE visibility_probes (
          id TEXT PRIMARY KEY,
          run_id TEXT NOT NULL REFERENCES visibility_runs(id) ON DELETE CASCADE,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          started_at TEXT,
          completed_at TEXT,
          ordinal INTEGER NOT NULL CHECK (ordinal >= 0),
          prompt TEXT NOT NULL,
          platform TEXT NOT NULL,
          model TEXT,
          language TEXT NOT NULL DEFAULT 'en',
          country TEXT NOT NULL DEFAULT 'US',
          target_entity TEXT NOT NULL,
          target_url TEXT NOT NULL,
          status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN (
            'queued', 'running', 'succeeded', 'errored', 'timed_out', 'cancelled'
          )),
          worker_id TEXT,
          attempt_count INTEGER NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
          error_code TEXT,
          error_message TEXT,
          metadata TEXT NOT NULL DEFAULT '{}'
        )
        """,
        "CREATE UNIQUE INDEX visibility_probes_run_ordinal_idx ON visibility_probes (run_id, ordinal)",
        "CREATE INDEX visibility_probes_run_status_idx ON visibility_probes (run_id, status)",
        """
        CREATE TABLE visibility_probe_results (
          id TEXT PRIMARY KEY,
          created_at TEXT NOT NULL,
          run_id TEXT NOT NULL REFERENCES visibility_runs(id) ON DELETE CASCADE,
          probe_id TEXT NOT NULL REFERENCES visibility_probes(id) ON DELETE CASCADE,
          platform TEXT NOT NULL,
          model TEXT,
          prompt TEXT NOT NULL,
          response_text TEXT,
          response_excerpt TEXT,
          citations TEXT NOT NULL DEFAULT '[]',
          body_mentions TEXT NOT NULL DEFAULT '{}',
          citation_mentions TEXT NOT NULL DEFAULT '{}',
          competitor_mentions TEXT NOT NULL DEFAULT '{}',
          mentioned INTEGER NOT NULL DEFAULT 0,
          tokens_used INTEGER NOT NULL DEFAULT 0 CHECK (tokens_used >= 0),
          latency_ms INTEGER CHECK (latency_ms IS NULL OR latency_ms >= 0),
          error_code TEXT,
          error_message TEXT,
          provider_metadata TEXT NOT NULL DEFAULT '{}'
        )
        """,
        "CREATE UNIQUE INDEX visibility_probe_results_probe_idx ON visibility_probe_results (probe_id)",
        "CREATE INDEX visibility_probe_results_run_idx ON visibility_probe_results (run_id)",
        """
        CREATE TABLE content_runs (
          id TEXT PRIMARY KEY,
          created_at TEXT NOT NULL,
          updated_at TEXT NOT NULL,
          started_at TEXT,
          completed_at TEXT,
          source TEXT NOT NULL DEFAULT 'mcp',
          status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN (
            'queued', 'running', 'completed', 'failed', 'cancelled'
          )),
          url TEXT NOT NULL,
          language TEXT NOT NULL DEFAULT 'en',
          country TEXT NOT NULL DEFAULT 'US',
          analysis_depth TEXT NOT NULL DEFAULT 'full' CHECK (analysis_depth IN ('score', 'full')),
          extraction_mode TEXT NOT NULL DEFAULT 'ssr',
          overall_score INTEGER CHECK (overall_score IS NULL OR (overall_score >= 0 AND overall_score <= 100)),
          overall_band TEXT,
          explanation TEXT,
          ca_result TEXT NOT NULL DEFAULT '{}',
          idempotency_key TEXT,
          worker_id TEXT,
          error_code TEXT,
          error_message TEXT,
          metadata TEXT NOT NULL DEFAULT '{}',
          owner_instance_id TEXT
        )
        """,
        """
        CREATE UNIQUE INDEX content_runs_idempotency_idx
          ON content_runs (source, idempotency_key)
          WHERE idempotency_key IS NOT NULL
        """,
        "CREATE INDEX content_runs_created_idx ON content_runs (created_at, id)",
        "CREATE INDEX content_runs_status_idx ON content_runs (status)",
    ),
}


class StoreClosed(RuntimeError):
    """The store was closed; background work that is still running stops here."""


class SchemaTooNew(RuntimeError):
    """The database was written by a newer version of Sleepwalker."""


class CursorNotFound(LookupError):
    """A pagination cursor does not match a stored run."""


class LostClaim(RuntimeError):
    """A run or probe is no longer owned by the worker that tried to finish it."""


class UnsafeDataPath(RuntimeError):
    """The data folder or a database file belongs to another user."""


def utc_now() -> str:
    """Current time as an ISO 8601 UTC string. All timestamps use this format, so they sort as text."""

    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def _storable_parameters(parameters: Any) -> Any:
    if isinstance(parameters, Mapping):
        return {key: storable_text(value) if isinstance(value, str) else value for key, value in parameters.items()}
    if isinstance(parameters, (list, tuple)):
        return [storable_text(value) if isinstance(value, str) else value for value in parameters]
    return parameters


class _StorableConnection(sqlite3.Connection):
    """SQLite connection that makes every text parameter storable.

    A lone surrogate cannot be encoded as UTF-8, so binding one would fail
    and the write would be lost (see sleepwalker/storable.py).
    """

    def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
        return super().execute(sql, _storable_parameters(parameters))

    def executemany(self, sql: str, seq_of_parameters: Any, /) -> sqlite3.Cursor:
        return super().executemany(sql, (_storable_parameters(item) for item in seq_of_parameters))


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


# ---------------------------------------------------------------------------
# Private files and directories
# ---------------------------------------------------------------------------


PRIVATE_DIR_MODE = 0o700
PRIVATE_FILE_MODE = 0o600

# Owners and permission bits are only checked where they mean something (POSIX).
_CHECK_OWNERSHIP = os.name == "posix" and hasattr(os, "getuid")


def _current_uid() -> int:
    return os.getuid()


def secure_existing_path(path: Path, private_mode: int) -> None:
    """Refuse a folder or file that another user owns, and make ours private.

    Group and other permission bits beyond private_mode are removed, with a
    warning. Does nothing on systems without POSIX owners (Windows).
    """

    if not _CHECK_OWNERSHIP:
        return
    info = os.stat(path)
    if info.st_uid != _current_uid():
        raise UnsafeDataPath(
            f"Sleepwalker will not use {path}: it belongs to another user, who could read or "
            "change your runs. Set SLEEPWALKER_DATA_DIR to a folder that your user owns."
        )
    mode = stat.S_IMODE(info.st_mode)
    if not mode & ~private_mode:
        return
    tightened = mode & private_mode
    try:
        os.chmod(path, tightened)
    except OSError as exc:  # pragma: no cover - best effort on unusual file systems
        logger.warning("Could not make %s private (permissions %s): %s", path, oct(mode), exc)
        return
    logger.warning(
        "Made %s private to your user: its permissions were %s and are now %s",
        path,
        oct(mode),
        oct(tightened),
    )


def ensure_private_dir(path: Path) -> None:
    """Create path (and missing parents) owner-only (0700), or check an existing folder."""

    if path.is_dir():
        secure_existing_path(path, PRIVATE_DIR_MODE)
        return
    path.mkdir(mode=PRIVATE_DIR_MODE, parents=True, exist_ok=True)
    try:
        os.chmod(path, PRIVATE_DIR_MODE)
    except OSError:  # pragma: no cover - best effort on unusual file systems
        logger.warning("Could not restrict permissions on %s", path)


def ensure_private_file(path: Path) -> None:
    """Create path as an empty owner-only file (0600), or check an existing file."""

    try:
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, PRIVATE_FILE_MODE)
    except FileExistsError:
        secure_existing_path(path, PRIVATE_FILE_MODE)
        return
    try:
        if hasattr(os, "fchmod"):
            os.fchmod(fd, PRIVATE_FILE_MODE)
    finally:
        os.close(fd)
    if not hasattr(os, "fchmod"):  # pragma: no cover - Windows
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)


# ---------------------------------------------------------------------------
# Process ownership through lock files
# ---------------------------------------------------------------------------


LOCKING_AVAILABLE = fcntl is not None or msvcrt is not None


def _try_lock(fd: int) -> bool:
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError as exc:
            if exc.errno in (errno.EAGAIN, errno.EACCES, errno.EWOULDBLOCK):
                return False
            raise
    if msvcrt is not None:  # pragma: no cover - Windows
        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return True
        except OSError:
            return False
    return True  # pragma: no cover - no locking primitive on this platform


def _unlock(fd: int) -> None:
    if fcntl is not None:
        fcntl.flock(fd, fcntl.LOCK_UN)
    elif msvcrt is not None:  # pragma: no cover - Windows
        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)


class InstanceLock:
    """Exclusive lock that marks one running local backend as alive.

    The operating system releases the lock when the process exits for any
    reason, so another process can tell a stopped owner from a running one.
    """

    def __init__(self, locks_dir: Path, instance_id: str) -> None:
        if not _INSTANCE_ID_RE.fullmatch(instance_id):
            raise ValueError("instance id must be a short identifier")
        ensure_private_dir(locks_dir)
        self.path = locks_dir / f"{instance_id}.lock"
        fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            if not _try_lock(fd):
                raise RuntimeError("Another process holds this instance lock")
        except Exception:
            os.close(fd)
            raise
        self._fd: Optional[int] = fd

    def release(self) -> None:
        fd, self._fd = self._fd, None
        if fd is None:
            return
        try:
            _unlock(fd)
        except OSError:
            pass
        finally:
            os.close(fd)
        try:
            self.path.unlink()
        except OSError:
            pass


# A lock file this old whose lock nobody holds belongs to a stopped process.
# New files are skipped, so a process that is still starting up keeps its file.
STALE_LOCK_SECONDS = 60.0


def remove_stale_locks(locks_dir: Path, *, keep: str) -> int:
    """Delete lock files that stopped processes left behind. Returns how many."""

    removed = 0
    try:
        candidates = list(locks_dir.glob("*.lock"))
    except OSError:
        return 0
    now = time.time()
    for path in candidates:
        instance_id = path.stem
        if instance_id == keep or not _INSTANCE_ID_RE.fullmatch(instance_id):
            continue
        try:
            if now - path.stat().st_mtime < STALE_LOCK_SECONDS:
                continue
        except OSError:
            continue
        if not instance_is_alive(locks_dir, instance_id) and not path.exists():
            removed += 1
    return removed


def instance_is_alive(locks_dir: Path, instance_id: Optional[str]) -> bool:
    """Return whether the backend that owns instance_id still holds its lock."""

    if not instance_id or not _INSTANCE_ID_RE.fullmatch(instance_id):
        return False
    path = locks_dir / f"{instance_id}.lock"
    if not path.exists():
        return False
    if not LOCKING_AVAILABLE:  # pragma: no cover - no locking primitive
        return True
    try:
        fd = os.open(path, os.O_RDWR)
    except FileNotFoundError:
        return False
    except OSError:
        return True  # cannot tell, so do not fail its runs
    try:
        acquired = _try_lock(fd)
        if acquired:
            _unlock(fd)
    except OSError:
        return True  # cannot tell, so do not fail its runs
    finally:
        os.close(fd)
    if acquired:
        try:
            path.unlink()
        except OSError:
            pass
        return False
    return True


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


class LocalStore:
    """Thread-safe access to the local SQLite database.

    Two connections serve every thread in the process, each guarded by its
    own lock. Writes share one connection, so write transactions never
    interleave inside a process; they start with BEGIN IMMEDIATE so other
    processes wait on the busy timeout instead of failing midway. Reads use
    the other connection: in WAL mode they see the last committed state and
    never wait for a writer, so status polls stay quick while a write waits
    for the database.
    """

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        ensure_private_dir(self.data_dir)
        self.path = self.data_dir / DB_FILENAME
        self.locks_dir = self.data_dir / LOCKS_DIRNAME
        ensure_private_file(self.path)
        for sidecar in self._sidecar_paths():
            if sidecar.exists():
                secure_existing_path(sidecar, PRIVATE_FILE_MODE)
        self._lock = threading.RLock()
        self._read_lock = threading.RLock()
        self._closed = False
        self._conn = self._connect()
        self._read_conn: Optional[sqlite3.Connection] = None
        try:
            self._configure()
            self._migrate()
            self._read_conn = self._connect()
            self._read_conn.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_SECONDS * 1000)}")
            self._read_conn.execute("PRAGMA query_only = ON")
        except Exception:
            self._conn.close()
            if self._read_conn is not None:
                self._read_conn.close()
            self._closed = True
            raise
        self._restrict_sidecar_files()

    # -- connection management -------------------------------------------

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self.path),
            timeout=BUSY_TIMEOUT_SECONDS,
            isolation_level=None,
            check_same_thread=False,
            factory=_StorableConnection,
        )
        conn.row_factory = sqlite3.Row
        return conn

    def _configure(self) -> None:
        conn = self._conn
        conn.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_SECONDS * 1000)}")
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA foreign_keys = ON")

    def _sidecar_paths(self) -> List[Path]:
        return [Path(str(self.path) + suffix) for suffix in ("-wal", "-shm")]

    def _restrict_sidecar_files(self) -> None:
        """SQLite creates its WAL files with the database's permissions; make sure."""

        for sidecar in self._sidecar_paths():
            try:
                if sidecar.exists() and stat.S_IMODE(sidecar.stat().st_mode) & ~PRIVATE_FILE_MODE:
                    os.chmod(sidecar, PRIVATE_FILE_MODE)
            except OSError:  # pragma: no cover - best effort
                pass

    def _migrate(self) -> None:
        conn = self._conn
        conn.execute("BEGIN IMMEDIATE")
        try:
            version = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if version > SCHEMA_VERSION:
                raise SchemaTooNew(
                    f"The local database at {self.path} was created by a newer "
                    f"version of Sleepwalker (schema {version}, this version reads "
                    f"schema {SCHEMA_VERSION}). Update Sleepwalker or use another "
                    "SLEEPWALKER_DATA_DIR."
                )
            for step in range(version + 1, SCHEMA_VERSION + 1):
                for statement in _MIGRATIONS[step]:
                    conn.execute(statement)
                conn.execute(f"PRAGMA user_version = {step}")
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise

    def schema_version(self) -> int:
        with self._reading() as conn:
            return int(conn.execute("PRAGMA user_version").fetchone()[0])

    def close(self) -> None:
        with self._lock, self._read_lock:
            if self._closed:
                return
            self._closed = True
            for conn in (self._conn, self._read_conn):
                try:
                    if conn is not None:
                        conn.close()
                except sqlite3.Error:  # pragma: no cover - best effort
                    pass

    @property
    def closed(self) -> bool:
        return self._closed

    @contextmanager
    def _locked(self) -> Iterator[sqlite3.Connection]:
        """The write connection, for this thread only."""

        with self._lock:
            if self._closed:
                raise StoreClosed("The local database is closed")
            yield self._conn

    @contextmanager
    def _reading(self) -> Iterator[sqlite3.Connection]:
        """The read connection, for this thread only. It cannot write."""

        with self._read_lock:
            if self._closed or self._read_conn is None:
                raise StoreClosed("The local database is closed")
            yield self._read_conn

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self._locked() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
                conn.execute("COMMIT")
            except BaseException:
                # Also after a failed COMMIT, so the connection never stays
                # inside a transaction that would block every later write.
                if conn.in_transaction:
                    with contextlib.suppress(sqlite3.Error):
                        conn.execute("ROLLBACK")
                raise

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        """A read transaction, so several queries see one consistent snapshot."""

        with self._reading() as conn:
            conn.execute("BEGIN")
            try:
                yield conn
            finally:
                if conn.in_transaction:
                    try:
                        conn.execute("COMMIT")
                    except sqlite3.Error:
                        with contextlib.suppress(sqlite3.Error):
                            conn.execute("ROLLBACK")

    # -- row helpers --------------------------------------------------------

    @staticmethod
    def _decode(table: str, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        data = dict(row)
        for column in _JSON_COLUMNS.get(table, ()):
            if column in data and data[column] is not None:
                try:
                    data[column] = json.loads(data[column])
                except (TypeError, ValueError):
                    data[column] = None
        for column in _BOOL_COLUMNS.get(table, ()):
            if column in data and data[column] is not None:
                data[column] = bool(data[column])
        return data

    def _decode_all(self, table: str, rows: Iterable[sqlite3.Row]) -> List[Dict[str, Any]]:
        return [self._decode(table, row) for row in rows]  # type: ignore[misc]

    @staticmethod
    def _encode(table: str, row: Dict[str, Any]) -> Dict[str, Any]:
        encoded = dict(row)
        for column in _JSON_COLUMNS.get(table, ()):
            if column in encoded and encoded[column] is not None:
                encoded[column] = _dumps(encoded[column])
        for column in _BOOL_COLUMNS.get(table, ()):
            if column in encoded and encoded[column] is not None:
                encoded[column] = 1 if encoded[column] else 0
        return encoded

    def _insert(self, conn: sqlite3.Connection, table: str, row: Dict[str, Any]) -> None:
        encoded = self._encode(table, row)
        columns = list(encoded)
        placeholders = ", ".join("?" for _ in columns)
        conn.execute(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
            [encoded[column] for column in columns],
        )

    # -- AI Visibility runs ---------------------------------------------------

    def create_visibility_run(
        self,
        run_row: Dict[str, Any],
        probe_rows: Sequence[Dict[str, Any]],
    ) -> Tuple[Dict[str, Any], bool]:
        """Insert a run and its probes. Returns (row, created).

        A run that already holds the same (source, idempotency_key) is
        returned instead, with created False.
        """

        with self.write() as conn:
            key = run_row.get("idempotency_key")
            if key:
                existing = conn.execute(
                    "SELECT * FROM visibility_runs WHERE source = ? AND idempotency_key = ?",
                    (run_row.get("source"), key),
                ).fetchone()
                if existing is not None:
                    return self._decode("visibility_runs", existing), False  # type: ignore[return-value]
            self._insert(conn, "visibility_runs", run_row)
            for probe in probe_rows:
                self._insert(conn, "visibility_probes", probe)
        return dict(run_row), True

    def find_visibility_run_by_idempotency(self, source: str, key: Optional[str]) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        with self._reading() as conn:
            row = conn.execute(
                "SELECT * FROM visibility_runs WHERE source = ? AND idempotency_key = ?",
                (source, key),
            ).fetchone()
        return self._decode("visibility_runs", row)

    def get_visibility_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._reading() as conn:
            row = conn.execute("SELECT * FROM visibility_runs WHERE id = ?", (run_id,)).fetchone()
        return self._decode("visibility_runs", row)

    def get_visibility_run_bundle(
        self,
        run_id: str,
        *,
        include_probes: bool = True,
        include_results: bool = True,
    ) -> Tuple[Optional[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Read a run with its probes and results from one snapshot."""

        with self.read() as conn:
            run = self._decode(
                "visibility_runs",
                conn.execute("SELECT * FROM visibility_runs WHERE id = ?", (run_id,)).fetchone(),
            )
            if run is None:
                return None, [], []
            probes: List[Dict[str, Any]] = []
            results: List[Dict[str, Any]] = []
            if include_probes:
                probes = self._decode_all(
                    "visibility_probes",
                    conn.execute(
                        "SELECT * FROM visibility_probes WHERE run_id = ? ORDER BY ordinal",
                        (run_id,),
                    ).fetchall(),
                )
            if include_results:
                results = self._decode_all(
                    "visibility_probe_results",
                    conn.execute(
                        "SELECT * FROM visibility_probe_results WHERE run_id = ?",
                        (run_id,),
                    ).fetchall(),
                )
        return run, probes, results

    def list_visibility_runs(
        self,
        *,
        status: Optional[str],
        limit: int,
        starting_after: Optional[str],
    ) -> List[Dict[str, Any]]:
        """Newest first. Returns up to limit + 1 rows so callers can tell whether more exist."""

        return self._list_runs(
            "visibility_runs",
            _VISIBILITY_RUN_LIST_COLUMNS,
            status=status,
            limit=limit,
            starting_after=starting_after,
        )

    def _list_runs(
        self,
        table: str,
        columns: str,
        *,
        status: Optional[str],
        limit: int,
        starting_after: Optional[str],
    ) -> List[Dict[str, Any]]:
        with self.read() as conn:
            where: List[str] = []
            params: List[Any] = []
            if starting_after:
                cursor = conn.execute(
                    f"SELECT id, created_at FROM {table} WHERE id = ?",
                    (starting_after,),
                ).fetchone()
                if cursor is None:
                    raise CursorNotFound(starting_after)
                where.append("(created_at < ? OR (created_at = ? AND id < ?))")
                params.extend([cursor["created_at"], cursor["created_at"], cursor["id"]])
            if status:
                where.append("status = ?")
                params.append(status)
            sql = f"SELECT {columns} FROM {table}"
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY created_at DESC, id DESC LIMIT ?"
            params.append(int(limit) + 1)
            rows = conn.execute(sql, params).fetchall()
        return self._decode_all(table, rows)

    def list_runs_since(self, table: str, since_iso: Optional[str] = None) -> List[Dict[str, Any]]:
        """Light rows of every run of one kind, newest first, for summaries and URL lookups."""

        columns = _VISIBILITY_RUN_LIST_COLUMNS if table == "visibility_runs" else _CONTENT_RUN_LIST_COLUMNS
        sql = f"SELECT {columns} FROM {table}"
        params: List[Any] = []
        if since_iso:
            sql += " WHERE created_at >= ?"
            params.append(since_iso)
        sql += " ORDER BY created_at DESC, id DESC"
        with self._reading() as conn:
            rows = conn.execute(sql, params).fetchall()
        return self._decode_all(table, rows)

    def claim_probe(self, probe_id: str, worker_id: str) -> Optional[Dict[str, Any]]:
        """Move one queued probe to running, like claim_visibility_probes.

        Returns the probe with its run's competitors, or None when the probe
        was cancelled, already claimed, or its run is no longer active.
        """

        now = utc_now()
        with self.write() as conn:
            row = conn.execute(
                "SELECT p.*, r.status AS run_status, r.competitors AS run_competitors "
                "FROM visibility_probes p JOIN visibility_runs r ON r.id = p.run_id "
                "WHERE p.id = ?",
                (probe_id,),
            ).fetchone()
            if row is None or row["status"] != "queued" or row["run_status"] not in VISIBILITY_ACTIVE_STATUSES:
                return None
            conn.execute(
                "UPDATE visibility_probes SET status = 'running', "
                "started_at = COALESCE(started_at, ?), worker_id = ?, "
                "attempt_count = attempt_count + 1, updated_at = ? "
                "WHERE id = ? AND status = 'queued'",
                (now, worker_id, now, probe_id),
            )
            counts = self._probe_counts(conn, row["run_id"])
            conn.execute(
                "UPDATE visibility_runs SET status = 'running', "
                "started_at = COALESCE(started_at, ?), queued_probe_count = ?, "
                "running_probe_count = ?, updated_at = ? WHERE id = ?",
                (now, counts["queued"], counts["running"], now, row["run_id"]),
            )
            claimed = self._decode(
                "visibility_probes",
                conn.execute("SELECT * FROM visibility_probes WHERE id = ?", (probe_id,)).fetchone(),
            ) or {}
        try:
            competitors = json.loads(row["run_competitors"] or "[]")
        except (TypeError, ValueError):
            competitors = []
        claimed["competitors"] = competitors if isinstance(competitors, list) else []
        claimed["user_id"] = None
        return claimed

    def complete_probe(
        self,
        probe_id: str,
        worker_id: str,
        status: str,
        result: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Store one probe outcome and recount its run, like complete_visibility_probe.

        When nothing is left in flight the run gets its terminal status and
        its stored result and summary are rebuilt.
        """

        if status not in PROBE_COMPLETION_STATUSES:
            raise ValueError(f"invalid visibility probe completion status: {status}")
        now = utc_now()
        result = result if isinstance(result, dict) else {}
        with self.write() as conn:
            probe = self._decode(
                "visibility_probes",
                conn.execute("SELECT * FROM visibility_probes WHERE id = ?", (probe_id,)).fetchone(),
            )
            if probe is None:
                raise LookupError(f"visibility probe not found: {probe_id}")
            if probe["status"] in PROBE_TERMINAL_STATUSES:
                return {
                    "probe_id": probe_id,
                    "run_id": probe["run_id"],
                    "status": probe["status"],
                    "already_completed": True,
                }
            if probe["status"] != "running" or probe.get("worker_id") != worker_id:
                raise LostClaim("visibility probe is not running for this worker")

            metadata = dict(probe.get("metadata") or {})
            metadata["completion"] = {"worker_id": worker_id, "completed_at": now, "status": status}
            conn.execute(
                "UPDATE visibility_probes SET status = ?, completed_at = ?, updated_at = ?, "
                "error_code = ?, error_message = ?, metadata = ? WHERE id = ?",
                (
                    status,
                    now,
                    now,
                    result.get("error_code"),
                    result.get("error_message"),
                    _dumps(metadata),
                    probe_id,
                ),
            )
            self._store_probe_result(conn, probe, result, now)
            return self._refresh_visibility_run(conn, probe["run_id"], now, probe_id=probe_id, probe_status=status)

    def _store_probe_result(
        self,
        conn: sqlite3.Connection,
        probe: Dict[str, Any],
        result: Dict[str, Any],
        now: str,
    ) -> None:
        def _int_or_none(value: Any) -> Optional[int]:
            try:
                return None if value is None else max(0, int(value))
            except (TypeError, ValueError):
                return None

        citations = result.get("citations")
        row = {
            "id": str(uuid.uuid4()),
            "created_at": now,
            "run_id": probe["run_id"],
            "probe_id": probe["id"],
            "platform": result.get("platform") or probe.get("platform"),
            "model": result.get("model") or probe.get("model"),
            "prompt": result.get("prompt") or probe.get("prompt"),
            "response_text": result.get("response_text"),
            "response_excerpt": result.get("response_excerpt"),
            "citations": citations if isinstance(citations, list) else [],
            "body_mentions": result.get("body_mentions") if isinstance(result.get("body_mentions"), dict) else {},
            "citation_mentions": result.get("citation_mentions") if isinstance(result.get("citation_mentions"), dict) else {},
            "competitor_mentions": result.get("competitor_mentions") if isinstance(result.get("competitor_mentions"), dict) else {},
            "mentioned": bool(result.get("mentioned")),
            "tokens_used": _int_or_none(result.get("tokens_used")) or 0,
            "latency_ms": _int_or_none(result.get("latency_ms")),
            "error_code": result.get("error_code"),
            "error_message": result.get("error_message"),
            "provider_metadata": result.get("provider_metadata") if isinstance(result.get("provider_metadata"), dict) else {},
        }
        conn.execute("DELETE FROM visibility_probe_results WHERE probe_id = ?", (probe["id"],))
        self._insert(conn, "visibility_probe_results", row)

    @staticmethod
    def _probe_counts(conn: sqlite3.Connection, run_id: str) -> Dict[str, int]:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM visibility_probes WHERE run_id = ? GROUP BY status",
            (run_id,),
        ).fetchall()
        by_status = {row["status"]: int(row["n"]) for row in rows}
        return {
            "queued": by_status.get("queued", 0),
            "running": by_status.get("running", 0),
            "succeeded": by_status.get("succeeded", 0),
            "errored": by_status.get("errored", 0) + by_status.get("timed_out", 0),
            "cancelled": by_status.get("cancelled", 0),
            "requested": sum(by_status.values()),
        }

    @staticmethod
    def _derive_run_status(counts: Dict[str, int]) -> str:
        if counts["queued"] + counts["running"] > 0:
            return "running"
        if counts["succeeded"] == counts["requested"]:
            return "completed"
        if counts["succeeded"] > 0:
            return "partially_completed"
        if counts["cancelled"] == counts["requested"]:
            return "cancelled"
        return "failed"

    def _refresh_visibility_run(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        now: str,
        *,
        probe_id: Optional[str] = None,
        probe_status: Optional[str] = None,
    ) -> Dict[str, Any]:
        counts = self._probe_counts(conn, run_id)
        run_status = self._derive_run_status(counts)
        active = counts["queued"] + counts["running"]
        conn.execute(
            "UPDATE visibility_runs SET status = ?, completed_at = ?, queued_probe_count = ?, "
            "running_probe_count = ?, succeeded_probe_count = ?, errored_probe_count = ?, "
            "cancelled_probe_count = ?, updated_at = ? WHERE id = ?",
            (
                run_status,
                None if active else now,
                counts["queued"],
                counts["running"],
                counts["succeeded"],
                counts["errored"],
                counts["cancelled"],
                now,
                run_id,
            ),
        )
        if not active:
            self._finalize_visibility_run(conn, run_id)
        return {
            "probe_id": probe_id,
            "run_id": run_id,
            "status": probe_status,
            "run_status": run_status,
            "remaining_probe_count": active,
        }

    def _finalize_visibility_run(self, conn: sqlite3.Connection, run_id: str) -> None:
        """Store the run's result payload and summary once nothing is in flight."""

        run = self._decode(
            "visibility_runs",
            conn.execute("SELECT * FROM visibility_runs WHERE id = ?", (run_id,)).fetchone(),
        )
        if run is None:
            return
        probes = self._decode_all(
            "visibility_probes",
            conn.execute("SELECT * FROM visibility_probes WHERE run_id = ?", (run_id,)).fetchall(),
        )
        results = self._decode_all(
            "visibility_probe_results",
            conn.execute("SELECT * FROM visibility_probe_results WHERE run_id = ?", (run_id,)).fetchall(),
        )
        if not results:
            # Nothing ran (for example every probe was cancelled). An empty
            # summary keeps the run from reading as 0% visibility.
            return
        ca_result = _build_visibility_ca_result(
            run,
            _merge_visibility_result_probe_metadata(probes, results),
        )
        conn.execute(
            "UPDATE visibility_runs SET compatibility_ca_result = ?, summary = ? WHERE id = ?",
            (_dumps(ca_result), _dumps(ca_result.get("summary") or {}), run_id),
        )

    def cancel_visibility_run(
        self,
        run_id: str,
        *,
        stuck_probe_ids: Collection[str] = (),
        worker_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cancel the queued remainder of a run, like cancel_visibility_run.

        Probes already running finish normally; the last of them settles the
        run status. stuck_probe_ids names running probes of worker_id whose
        worker has stopped without finishing them (for example after a failed
        write); they are cancelled too, since nothing else will finish them.
        Returns {"not_found": True} for an unknown run.
        """

        now = utc_now()
        with self.write() as conn:
            run = conn.execute(
                "SELECT id, status FROM visibility_runs WHERE id = ?",
                (run_id,),
            ).fetchone()
            if run is None:
                return {"not_found": True}
            if run["status"] in VISIBILITY_TERMINAL_STATUSES:
                counts = self._probe_counts(conn, run_id)
                return {
                    "run_id": run_id,
                    "run_status": run["status"],
                    "already_terminal": True,
                    "newly_cancelled_count": 0,
                    **self._count_fields(counts),
                }
            probe_rows = list(conn.execute(
                "SELECT id, metadata FROM visibility_probes WHERE run_id = ? AND status = 'queued' ORDER BY id",
                (run_id,),
            ).fetchall())
            if stuck_probe_ids and worker_id:
                placeholders = ", ".join("?" for _ in stuck_probe_ids)
                probe_rows += conn.execute(
                    "SELECT id, metadata FROM visibility_probes WHERE run_id = ? AND status = 'running' "
                    f"AND worker_id = ? AND id IN ({placeholders}) ORDER BY id",
                    (run_id, worker_id, *stuck_probe_ids),
                ).fetchall()
            for probe in probe_rows:
                try:
                    metadata = json.loads(probe["metadata"] or "{}")
                except (TypeError, ValueError):
                    metadata = {}
                if not isinstance(metadata, dict):
                    metadata = {}
                metadata["completion"] = {"source": "run_cancel", "cancelled_at": now, "status": "cancelled"}
                conn.execute(
                    "UPDATE visibility_probes SET status = 'cancelled', completed_at = ?, "
                    "updated_at = ?, metadata = ? WHERE id = ? AND status IN ('queued', 'running')",
                    (now, now, _dumps(metadata), probe["id"]),
                )
            newly_cancelled = len(probe_rows)
            refreshed = self._refresh_visibility_run(conn, run_id, now)
            counts = self._probe_counts(conn, run_id)
            active = counts["queued"] + counts["running"]
            return {
                "run_id": run_id,
                "run_status": refreshed["run_status"],
                "already_terminal": newly_cancelled == 0 and active == 0,
                "newly_cancelled_count": newly_cancelled,
                **self._count_fields(counts),
            }

    @staticmethod
    def _count_fields(counts: Dict[str, int]) -> Dict[str, int]:
        return {
            "queued_probe_count": counts["queued"],
            "running_probe_count": counts["running"],
            "succeeded_probe_count": counts["succeeded"],
            "errored_probe_count": counts["errored"],
            "cancelled_probe_count": counts["cancelled"],
        }

    # -- Content Intelligence runs ---------------------------------------------

    def create_content_run(self, run_row: Dict[str, Any]) -> Tuple[Dict[str, Any], bool]:
        """Insert a queued run. Returns (row, created), replaying an idempotency key match."""

        with self.write() as conn:
            key = run_row.get("idempotency_key")
            if key:
                existing = conn.execute(
                    "SELECT * FROM content_runs WHERE source = ? AND idempotency_key = ?",
                    (run_row.get("source"), key),
                ).fetchone()
                if existing is not None:
                    return self._decode("content_runs", existing), False  # type: ignore[return-value]
            self._insert(conn, "content_runs", run_row)
        return dict(run_row), True

    def find_content_run_by_idempotency(self, source: str, key: Optional[str]) -> Optional[Dict[str, Any]]:
        if not key:
            return None
        with self._reading() as conn:
            row = conn.execute(
                "SELECT * FROM content_runs WHERE source = ? AND idempotency_key = ?",
                (source, key),
            ).fetchone()
        return self._decode("content_runs", row)

    def get_content_run(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._reading() as conn:
            row = conn.execute("SELECT * FROM content_runs WHERE id = ?", (run_id,)).fetchone()
        return self._decode("content_runs", row)

    def get_content_runs(self, run_ids: Sequence[str]) -> Dict[str, Dict[str, Any]]:
        ids = [run_id for run_id in dict.fromkeys(run_ids) if run_id]
        if not ids:
            return {}
        placeholders = ", ".join("?" for _ in ids)
        with self._reading() as conn:
            rows = conn.execute(
                f"SELECT * FROM content_runs WHERE id IN ({placeholders})",
                ids,
            ).fetchall()
        return {row["id"]: row for row in self._decode_all("content_runs", rows)}

    def list_content_runs(
        self,
        *,
        status: Optional[str],
        limit: int,
        starting_after: Optional[str],
    ) -> List[Dict[str, Any]]:
        return self._list_runs(
            "content_runs",
            _CONTENT_RUN_LIST_COLUMNS,
            status=status,
            limit=limit,
            starting_after=starting_after,
        )

    def claim_content_run(self, run_id: str, worker_id: str) -> Optional[Dict[str, Any]]:
        now = utc_now()
        with self.write() as conn:
            cursor = conn.execute(
                "UPDATE content_runs SET status = 'running', started_at = COALESCE(started_at, ?), "
                "worker_id = ?, updated_at = ? WHERE id = ? AND status = 'queued'",
                (now, worker_id, now, run_id),
            )
            if cursor.rowcount != 1:
                return None
            row = conn.execute("SELECT * FROM content_runs WHERE id = ?", (run_id,)).fetchone()
        return self._decode("content_runs", row)

    def complete_content_run(self, run_id: str, worker_id: str, payload: Dict[str, Any]) -> None:
        """Write a terminal outcome, like complete_owned_content_run."""

        status = payload.get("status")
        if status in (None, "queued", "running"):
            raise ValueError("terminal content status required")
        with self.write() as conn:
            cursor = conn.execute(
                "UPDATE content_runs SET status = ?, completed_at = ?, url = COALESCE(?, url), "
                "ca_result = COALESCE(?, ca_result), overall_score = ?, overall_band = ?, "
                "explanation = ?, metadata = ?, error_code = ?, error_message = ?, updated_at = ? "
                "WHERE id = ? AND status = 'running' AND worker_id = ?",
                (
                    status,
                    payload.get("completed_at") or utc_now(),
                    payload.get("url"),
                    _dumps(payload["ca_result"]) if isinstance(payload.get("ca_result"), dict) else None,
                    payload.get("overall_score"),
                    payload.get("overall_band"),
                    payload.get("explanation"),
                    _dumps(payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}),
                    payload.get("error_code"),
                    payload.get("error_message"),
                    utc_now(),
                    run_id,
                    worker_id,
                ),
            )
            if cursor.rowcount != 1:
                raise LostClaim("content run is no longer running for this worker")

    # -- Interrupted runs -------------------------------------------------------

    def list_unfinished_work(self, owner_instance_id: str) -> Dict[str, List[Dict[str, Any]]]:
        """The queued and running probes and content runs of one process's unfinished runs.

        Returns {"probes": [...], "content_runs": [...]}, each row with id,
        status and worker_id.
        """

        with self.read() as conn:
            probes = conn.execute(
                "SELECT p.id, p.run_id, p.status, p.worker_id FROM visibility_probes p "
                "JOIN visibility_runs r ON r.id = p.run_id "
                "WHERE r.owner_instance_id = ? AND r.status IN ('queued', 'running') "
                "AND p.status IN ('queued', 'running') ORDER BY r.created_at, p.run_id, p.ordinal",
                (owner_instance_id,),
            ).fetchall()
            content_runs = conn.execute(
                "SELECT id, status, worker_id FROM content_runs "
                "WHERE owner_instance_id = ? AND status IN ('queued', 'running') ORDER BY created_at, id",
                (owner_instance_id,),
            ).fetchall()
        return {
            "probes": [dict(row) for row in probes],
            "content_runs": [dict(row) for row in content_runs],
        }

    def running_probe_ids(self, run_id: str, worker_id: str) -> List[str]:
        """Probes of a run that worker_id claimed and has not finished yet."""

        with self._reading() as conn:
            rows = conn.execute(
                "SELECT id FROM visibility_probes WHERE run_id = ? AND status = 'running' AND worker_id = ? ORDER BY id",
                (run_id, worker_id),
            ).fetchall()
        return [row["id"] for row in rows]

    def fail_unfinished_runs(
        self,
        *,
        should_fail: Callable[[Optional[str]], bool],
        error_code: str,
        message: str,
    ) -> Dict[str, List[str]]:
        """Stop queued or running runs when should_fail(owner_instance_id) is true.

        Queued probes become cancelled; probes that were running become
        errored with an error result, so finished results stay readable. An AI
        Visibility run with successful probes ends partially_completed, any
        other run failed; each keeps error_code and message.
        """

        with self._reading() as conn:
            candidates = {
                "visibility_runs": conn.execute(
                    "SELECT id, owner_instance_id FROM visibility_runs WHERE status IN ('queued', 'running')"
                ).fetchall(),
                "content_runs": conn.execute(
                    "SELECT id, owner_instance_id FROM content_runs WHERE status IN ('queued', 'running')"
                ).fetchall(),
            }
        verdicts: Dict[Optional[str], bool] = {}
        targets: Dict[str, List[str]] = {"visibility_runs": [], "content_runs": []}
        for table, rows in candidates.items():
            for row in rows:
                owner = row["owner_instance_id"]
                if owner not in verdicts:
                    verdicts[owner] = bool(should_fail(owner))
                if verdicts[owner]:
                    targets[table].append(row["id"])
        if not targets["visibility_runs"] and not targets["content_runs"]:
            return targets

        now = utc_now()
        failed: Dict[str, List[str]] = {"visibility_runs": [], "content_runs": []}
        with self.write() as conn:
            for run_id in targets["visibility_runs"]:
                if self._fail_visibility_run(conn, run_id, now, error_code, message):
                    failed["visibility_runs"].append(run_id)
            for run_id in targets["content_runs"]:
                if self._fail_content_run(conn, run_id, now, error_code, message):
                    failed["content_runs"].append(run_id)
        return failed

    def _fail_visibility_run(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        now: str,
        error_code: str,
        message: str,
    ) -> bool:
        run = conn.execute("SELECT status FROM visibility_runs WHERE id = ?", (run_id,)).fetchone()
        if run is None or run["status"] not in VISIBILITY_ACTIVE_STATUSES:
            return False
        conn.execute(
            "UPDATE visibility_probes SET status = 'cancelled', completed_at = ?, updated_at = ?, "
            "error_code = ?, error_message = ? WHERE run_id = ? AND status = 'queued'",
            (now, now, error_code, message, run_id),
        )
        running = self._decode_all(
            "visibility_probes",
            conn.execute(
                "SELECT * FROM visibility_probes WHERE run_id = ? AND status = 'running'",
                (run_id,),
            ).fetchall(),
        )
        for probe in running:
            conn.execute(
                "UPDATE visibility_probes SET status = 'errored', completed_at = ?, updated_at = ?, "
                "error_code = ?, error_message = ? WHERE id = ?",
                (now, now, error_code, message, probe["id"]),
            )
            self._store_probe_result(
                conn,
                probe,
                {
                    "response_text": "",
                    "response_excerpt": "",
                    "citations": [],
                    "mentioned": False,
                    "tokens_used": 0,
                    "error_code": error_code,
                    "error_message": message,
                    "provider_metadata": {"source": "local_recovery"},
                },
                now,
            )
        counts = self._probe_counts(conn, run_id)
        # The same derivation as a normal finish, so results that did come back
        # count: a run with successful probes is partially_completed.
        run_status = self._derive_run_status(counts)
        if run_status == "cancelled":
            # Every probe was still waiting: the stop ended the run, not a cancel.
            run_status = "failed"
        interrupted = run_status != "completed"
        conn.execute(
            "UPDATE visibility_runs SET status = ?, completed_at = COALESCE(completed_at, ?), "
            "queued_probe_count = ?, running_probe_count = ?, succeeded_probe_count = ?, "
            "errored_probe_count = ?, cancelled_probe_count = ?, error_code = ?, error_message = ?, "
            "updated_at = ? WHERE id = ?",
            (
                run_status,
                now,
                counts["queued"],
                counts["running"],
                counts["succeeded"],
                counts["errored"],
                counts["cancelled"],
                error_code if interrupted else None,
                message if interrupted else None,
                now,
                run_id,
            ),
        )
        self._finalize_visibility_run(conn, run_id)
        return True

    def _fail_content_run(
        self,
        conn: sqlite3.Connection,
        run_id: str,
        now: str,
        error_code: str,
        message: str,
    ) -> bool:
        row = self._decode(
            "content_runs",
            conn.execute("SELECT status, metadata FROM content_runs WHERE id = ?", (run_id,)).fetchone(),
        )
        if row is None or row["status"] not in CONTENT_ACTIVE_STATUSES:
            return False
        metadata = dict(row.get("metadata") or {})
        metadata.update({"completed_at": now, "error": message[:500]})
        conn.execute(
            "UPDATE content_runs SET status = 'failed', completed_at = ?, explanation = ?, "
            "error_code = ?, error_message = ?, metadata = ?, updated_at = ? WHERE id = ?",
            (now, message, error_code, message, _dumps(metadata), now, run_id),
        )
        return True
