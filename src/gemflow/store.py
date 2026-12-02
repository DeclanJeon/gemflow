"""SQLite state: jobs, attempts, approvals, spend, quota, account blocks, meta."""

from __future__ import annotations

import sqlite3
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from gemflow.domain import Estimate, GenRequest

ACTIVE = ("queued", "running", "needs_approval")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY, kind TEXT, digest TEXT, request TEXT, via TEXT, account TEXT,
  status TEXT, route TEXT, files TEXT, text TEXT, detail TEXT, exit_code INTEGER,
  created_at TEXT, updated_at TEXT);
CREATE INDEX IF NOT EXISTS jobs_digest ON jobs(digest, status);
CREATE TABLE IF NOT EXISTS attempts (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, route TEXT, outcome TEXT,
  detail TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS approvals (
  id TEXT PRIMARY KEY, job_id TEXT, digest TEXT, route TEXT, model TEXT,
  usd_low REAL, usd_high REAL, note TEXT, created_at TEXT, expires_at TEXT,
  used_at TEXT, method TEXT);
CREATE TABLE IF NOT EXISTS spend (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, approval_id TEXT, model TEXT,
  usd REAL, status TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS quota (route TEXT PRIMARY KEY, until TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS blocks (account TEXT PRIMARY KEY, reason TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS usage (
  id INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT, route TEXT, kind TEXT, billing TEXT,
  status TEXT, usd REAL, flow_credits REAL, at TEXT);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime) -> datetime:
    """Naive datetimes are local wall-clock times (e.g. a reset time read off the UI)."""
    return dt.astimezone() if dt.tzinfo is None else dt


STALE_AFTER = timedelta(hours=2)


class _Result:
    """Rows already fetched under the store lock, with the cursor API the callers use."""

    def __init__(self, rows: list, rowcount: int) -> None:
        self._rows, self.rowcount = rows, rowcount

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self) -> list:
        return list(self._rows)


class Store:
    def __init__(self, path: Path, clock: Callable[[], datetime] = _utcnow) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.executescript(_SCHEMA)
        self._backfill_usage()

    def _backfill_usage(self) -> None:
        """One-off: DBs created before the usage ledger get their finished jobs copied in (atomically,
        so several processes opening a legacy DB at once cannot each copy them)."""

        def body():
            if self._db.execute("SELECT COUNT(*) FROM usage").fetchone()[0]:
                return False
            self._db.execute(
                "INSERT INTO usage(job_id,route,kind,billing,status,usd,flow_credits,at)"
                " SELECT id, route, kind, CASE WHEN route LIKE 'aistudio%' THEN 'metered' ELSE 'subscription' END,"
                " status, 0, NULL, updated_at FROM jobs WHERE status IN ('succeeded','failed','held')")
            return True

        self._tx(body)

    def _now(self) -> str:
        return self.clock().isoformat()

    def _x(self, sql: str, args: tuple = ()) -> _Result:
        """Execute and read every row while holding the lock.

        The connection is shared by all threads; handing back a live cursor would let another
        thread's transaction interleave with the caller's fetch and yield torn or missing rows.
        """
        with self._lock:
            cur = self._db.execute(sql, args)
            return _Result(cur.fetchall(), cur.rowcount)

    # ---- jobs -------------------------------------------------------------
    def create_job(self, req: GenRequest, via: str | None, account: str | None) -> str:
        jid = uuid.uuid4().hex
        now = self._now()
        self._x(
            "INSERT INTO jobs(id,kind,digest,request,via,account,status,created_at,updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (jid, req.kind, req.digest(), req.to_json(), via, account, "queued", now, now),
        )
        return jid

    def get_job(self, jid: str) -> dict | None:
        r = self._x("SELECT * FROM jobs WHERE id=? OR id LIKE ?", (jid, f"{jid}%")).fetchall()
        return dict(r[0]) if len(r) == 1 else None

    def set_job(self, jid: str, **fields) -> None:
        fields["updated_at"] = self._now()
        cols = ",".join(f"{k}=?" for k in fields)
        self._x(f"UPDATE jobs SET {cols} WHERE id=?", (*fields.values(), jid))

    def list_jobs(self, limit: int = 20) -> list[dict]:
        rows = self._x("SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,))
        return [dict(r) for r in rows.fetchall()]

    def _tx(self, fn):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                out = fn()
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            if out is False or out is None:
                self._db.execute("ROLLBACK")
            else:
                self._db.execute("COMMIT")
            return out

    def create_job_unless_active(self, req: GenRequest, via: str | None, account: str | None) -> tuple[str, bool]:
        """Atomically return (existing active job, False) or (new job, True)."""
        digest = req.digest()
        result: list[tuple[str, bool]] = []

        def body():
            if jid := self.find_active(digest):
                result.append((jid, False))
                return False
            jid = uuid.uuid4().hex
            now = self._now()
            self._db.execute(
                "INSERT INTO jobs(id,kind,digest,request,via,account,status,created_at,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?)",
                (jid, req.kind, digest, req.to_json(), via, account, "queued", now, now),
            )
            result.append((jid, True))
            return True

        self._tx(body)
        return result[0]

    def requeue(self, job_id: str) -> bool:
        """failed/held/needs_approval -> queued, only if still in one of those states (atomic)."""
        cur = self._x(
            "UPDATE jobs SET status='queued', updated_at=? WHERE id=? AND status IN ('failed','held','needs_approval')",
            (self._now(), job_id))
        return cur.rowcount == 1

    def fail_stale(self, older_than: timedelta = STALE_AFTER) -> int:
        cutoff = (self.clock() - older_than).isoformat()
        cur = self._x(
            "UPDATE jobs SET status='failed', exit_code=1, detail='중단된 작업 (프로세스 종료/시간 초과)', updated_at=?"
            " WHERE status IN ('running','queued') AND updated_at < ?",
            (self._now(), cutoff),
        )
        return cur.rowcount

    def find_active(self, digest: str) -> str | None:
        q = f"SELECT id FROM jobs WHERE digest=? AND status IN ({','.join('?' * len(ACTIVE))})"
        r = self._x(q + " ORDER BY created_at DESC", (digest, *ACTIVE)).fetchone()
        return r["id"] if r else None

    def active_count(self) -> int:
        self.fail_stale()
        q = "SELECT COUNT(*) c FROM jobs WHERE status IN ('queued','running')"
        return self._x(q).fetchone()["c"]

    def add_attempt(self, job_id: str, route: str, outcome: str, detail: str = "") -> None:
        self._x(
            "INSERT INTO attempts(job_id,route,outcome,detail,at) VALUES(?,?,?,?,?)",
            (job_id, route, outcome, detail, self._now()),
        )

    def attempts(self, job_id: str) -> list[dict]:
        rows = self._x("SELECT route,outcome,detail,at FROM attempts WHERE job_id=? ORDER BY id", (job_id,))
        return [dict(r) for r in rows.fetchall()]

    # ---- approvals --------------------------------------------------------
    def create_approval(
        self, job_id: str, digest: str, route: str, model: str, est: Estimate, ttl_s: int
    ) -> str:
        aid = uuid.uuid4().hex[:12]
        now = self.clock()
        self._x(
            "INSERT INTO approvals(id,job_id,digest,route,model,usd_low,usd_high,note,created_at,expires_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (aid, job_id, digest, route, model, est.usd_low, est.usd_high, est.note,
             now.isoformat(), (now + timedelta(seconds=ttl_s)).isoformat()),
        )
        return aid

    def get_approval(self, aid: str) -> dict | None:
        r = self._x("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
        return dict(r) if r else None

    def latest_approval(self, job_id: str) -> dict | None:
        r = self._x("SELECT * FROM approvals WHERE job_id=? ORDER BY created_at DESC LIMIT 1", (job_id,)).fetchone()
        return dict(r) if r else None

    def approval_expired(self, a: dict) -> bool:
        return datetime.fromisoformat(a["expires_at"]) <= self.clock()

    def supersede_approvals(self, job_id: str) -> None:
        self._x("UPDATE approvals SET used_at=?, method='superseded' WHERE job_id=? AND used_at IS NULL",
                (self._now(), job_id))

    def claim_approval(self, aid: str, method: str, job_id: str, from_status: str) -> bool:
        """Consume an approval AND move its job from_status -> running, atomically (all or nothing)."""

        def body():
            now = self._now()
            a = self._db.execute(
                "UPDATE approvals SET used_at=?, method=? WHERE id=? AND job_id=? AND used_at IS NULL AND expires_at>?",
                (now, method, aid, job_id, now))
            if a.rowcount != 1:
                return False
            j = self._db.execute("UPDATE jobs SET status='running', updated_at=? WHERE id=? AND status=?",
                                 (now, job_id, from_status))
            return j.rowcount == 1

        return bool(self._tx(body))

    def consume_approval(self, aid: str, method: str) -> bool:
        with self._lock:
            cur = self._db.execute(
                "UPDATE approvals SET used_at=?, method=? WHERE id=? AND used_at IS NULL AND expires_at>?",
                (self._now(), method, aid, self._now()),
            )
            return cur.rowcount == 1

    # ---- spend ------------------------------------------------------------
    def add_spend(self, job_id: str, approval_id: str | None, model: str, usd: float, status: str) -> None:
        self._x(
            "INSERT INTO spend(job_id,approval_id,model,usd,status,at) VALUES(?,?,?,?,?,?)",
            (job_id, approval_id, model, usd, status, self._now()),
        )

    def month_spend(self) -> float:
        prefix = self.clock().strftime("%Y-%m")
        r = self._x("SELECT COALESCE(SUM(usd),0) s FROM spend WHERE at LIKE ?", (f"{prefix}%",)).fetchone()
        return float(r["s"])

    def spend_rows(self, limit: int = 50) -> list[dict]:
        return [dict(r) for r in self._x("SELECT * FROM spend ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]

    # ---- usage ledger (every finished job: subscription, Flow credits, API dollars) ----
    def add_usage(self, job_id: str, route: str | None, kind: str, billing: str | None, status: str,
                  usd: float = 0.0, flow_credits: float | None = None) -> None:
        self._x("INSERT INTO usage(job_id,route,kind,billing,status,usd,flow_credits,at) VALUES(?,?,?,?,?,?,?,?)",
                (job_id, route, kind, billing, status, usd, flow_credits, self._now()))

    def usage_rows(self, since: datetime) -> list[dict]:
        rows = self._x("SELECT * FROM usage WHERE at >= ? ORDER BY id", (since.isoformat(),))
        return [dict(r) for r in rows.fetchall()]

    # ---- quota ------------------------------------------------------------
    def set_quota_exhausted(self, route: str, until: datetime, detail: str = "") -> None:
        self._x("INSERT OR REPLACE INTO quota(route,until,detail) VALUES(?,?,?)",
                (route, _aware(until).isoformat(), detail))

    def quota_blocked_until(self, route: str) -> datetime | None:
        r = self._x("SELECT until FROM quota WHERE route=?", (route,)).fetchone()
        if not r:
            return None
        until = _aware(datetime.fromisoformat(r["until"]))
        return until if until > self.clock() else None

    def quota_rows(self, active_only: bool = False) -> list[dict]:
        rows = [dict(r) for r in self._x("SELECT * FROM quota").fetchall()]
        if active_only:
            now = self.clock()
            rows = [r for r in rows if _aware(datetime.fromisoformat(r["until"])) > now]
        return rows

    def clear_quota(self, route: str | None = None) -> None:
        if route:
            self._x("DELETE FROM quota WHERE route=?", (route,))
        else:
            self._x("DELETE FROM quota")

    # ---- account blocks ---------------------------------------------------
    def block_account(self, account: str, reason: str) -> None:
        self._x("INSERT OR REPLACE INTO blocks(account,reason,at) VALUES(?,?,?)", (account, reason, self._now()))

    def account_blocked(self, account: str) -> str | None:
        r = self._x("SELECT reason FROM blocks WHERE account=?", (account,)).fetchone()
        return r["reason"] if r else None

    def unblock_account(self, account: str) -> None:
        suffix = f":{account}"
        # exact, case-sensitive match (LIKE would treat '_' and '%' as wildcards and ignore case)
        self._x("DELETE FROM blocks WHERE account=? OR (length(account) > ? AND substr(account, -?) = ?)",
                (account, len(suffix), len(suffix), suffix))

    def block_rows(self) -> list[dict]:
        return [dict(r) for r in self._x("SELECT * FROM blocks").fetchall()]

    # ---- meta -------------------------------------------------------------
    def meta_get(self, key: str) -> str | None:
        r = self._x("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return r["value"] if r else None

    def meta_set(self, key: str, value: str) -> None:
        self._x("INSERT OR REPLACE INTO meta(key,value) VALUES(?,?)", (key, value))
