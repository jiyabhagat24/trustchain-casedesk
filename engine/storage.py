"""Append-only record store: SQLite by default, PostgreSQL (Supabase) when DATABASE_URL is a postgres URL.

There is deliberately no update or delete: replays, audits and corrections add linked rows.
"""
import hashlib
import json
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from . import ROOT

SCHEMA = """CREATE TABLE IF NOT EXISTS records (
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, case_id TEXT NOT NULL, parent_id TEXT,
  unique_key TEXT UNIQUE, created_at TEXT NOT NULL, body TEXT NOT NULL)"""
# Stops accidental edits, e.g. from a database browser. Someone who drops these is still caught by the seals.
GUARDS = [f"CREATE TRIGGER IF NOT EXISTS no_{op.lower()} BEFORE {op} ON records BEGIN SELECT RAISE(ABORT, 'records are append-only'); END"
          for op in ("UPDATE", "DELETE")]


# ponytail: one in-process lock keeps the chain straight; several engine processes would need a database lock.
CHAIN = threading.Lock()


def withdrawn(store) -> set:
    return {w["outcome_id"] for w in store.find("withdrawal")}


def standing_audits(store) -> list:
    """Audits whose typed outcome has not been withdrawn."""
    gone = withdrawn(store)
    return [a for a in store.find("audit") if a.get("outcome_id") not in gone]


def seal(record: dict) -> str:
    body = {k: v for k, v in record.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class Store:
    def __init__(self, url=None):
        self.url = url or os.getenv("DATABASE_URL") or str(ROOT / "data" / "app.db")
        self.pg = self.url.startswith(("postgres://", "postgresql://"))
        self.anchor = None if self.pg else self.url.removeprefix("sqlite:///") + ".seal"
        with self._db() as run:
            run(SCHEMA)
            if self.pg:  # Supabase exposes the public schema over REST; RLS with no policy closes that door.
                run("ALTER TABLE records ENABLE ROW LEVEL SECURITY")
            else:  # ponytail: SQLite only; PostgreSQL would need its own trigger function
                for sql in GUARDS:
                    run(sql)

    @contextmanager
    def _db(self):
        if self.pg:
            import psycopg  # optional: pip install -r requirements-postgres.txt

            conn = psycopg.connect(self.url)
        else:
            conn = sqlite3.connect(self.url.removeprefix("sqlite:///"), timeout=10)
        try:
            with conn:
                yield lambda sql, args=(): conn.execute(sql.replace("?", "%s") if self.pg else sql, args)
        finally:
            conn.close()

    def add(self, kind, case_id, body, parent_id=None, unique_key=None):
        """Insert and return (record, created). A repeated unique_key returns the original record."""
        with CHAIN, self._db() as run:
            record = {"id": f"{kind[:3]}-{uuid.uuid4().hex[:12]}", "created_at": now(), **body}
            last = run("SELECT body FROM records ORDER BY created_at DESC LIMIT 1").fetchone()
            record["prev_hash"] = json.loads(last[0]).get("hash", "") if last else ""
            record = json.loads(json.dumps(record))  # hash exactly what will be read back
            record["hash"] = seal(record)
            cur = run(
                "INSERT INTO records (id, kind, case_id, parent_id, unique_key, created_at, body) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT (unique_key) DO NOTHING",
                (record["id"], kind, case_id, parent_id, unique_key, record["created_at"], json.dumps(record)),
            )
            created = cur.rowcount == 1
            if not created:
                row = run("SELECT body FROM records WHERE unique_key = ?", (unique_key,)).fetchone()
        if not created:
            return json.loads(row[0]), False
        if self.anchor:  # a second copy of every seal, outside the database
            with CHAIN, open(self.anchor, "a", encoding="ascii") as f:
                f.write(record["hash"] + "\n")
        return record, True

    def _all(self):
        with self._db() as run:
            return [json.loads(r[0]) for r in run("SELECT body FROM records ORDER BY created_at").fetchall()]

    def verify_chain(self, receipt: str | None = None) -> dict:
        """Detects edited, removed and (through the outside copy of the seals, or a noted receipt) newest-deleted records."""
        rows = self._all()
        older = [r for r in rows if "hash" not in r]
        if older and not any(r.get("older_digest") for r in rows):  # first check: freeze records saved before sealing
            self.add("baseline", "-", {"older_digest": seal({"rows": older}), "older_count": len(older)}, unique_key="baseline")
            rows = self._all()
        sealed = [r for r in rows if "hash" in r]
        result = {"intact": False, "checked": len(sealed), "older_records": len(older),
                  "latest": sealed[-1]["hash"] if sealed else "", "problem": None}

        def bad(problem):
            return {**result, "problem": problem}

        previous = None
        for record in rows:
            if "hash" not in record:
                if previous is not None:
                    return bad(f"Record {record['id']} has no seal.")
                continue
            if record["hash"] != seal(record):
                return bad(f"Record {record['id']} was changed after it was saved.")
            if previous is not None and record["prev_hash"] != previous:
                return bad(f"A record is missing or out of order before {record['id']}.")
            previous = record["hash"]
        base = next((r for r in sealed if r.get("older_digest")), None)
        if base and base["older_digest"] != seal({"rows": older}):
            return bad("A record saved before sealing began was changed or removed.")
        known = {r["hash"] for r in sealed}
        if self.anchor and os.path.exists(self.anchor):
            with open(self.anchor, encoding="ascii") as f:
                lost = sum(line.strip() not in known for line in f if line.strip())
            if lost:
                return bad(f"{lost} sealed record(s) noted outside the database are gone.")
        if receipt and receipt.strip() not in known:
            return bad("The seal code you noted is no longer in the history.")
        return {**result, "intact": True}

    def get(self, record_id, kind):
        with self._db() as run:
            row = run("SELECT body FROM records WHERE id = ? AND kind = ?", (record_id, kind)).fetchone()
        return json.loads(row[0]) if row else None

    def by_key(self, unique_key):
        with self._db() as run:
            row = run("SELECT body FROM records WHERE unique_key = ?", (unique_key,)).fetchone()
        return json.loads(row[0]) if row else None

    def find(self, kind, case_id=None, parent_id=None):
        """Oldest first."""
        sql, args = "SELECT body FROM records WHERE kind = ?", [kind]
        for column, value in (("case_id", case_id), ("parent_id", parent_id)):
            if value is not None:
                sql += f" AND {column} = ?"
                args.append(value)
        with self._db() as run:
            return [json.loads(r[0]) for r in run(sql + " ORDER BY created_at", args).fetchall()]
