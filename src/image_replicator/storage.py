"""SQLite operation journal complements LangGraph's checkpoint database."""

import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def strict_json(raw: str):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field")
            result[key] = value
        return result

    def reject(value):
        raise ValueError("Non-finite JSON number")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=reject)


def atomic_write(path: Path, content: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        for attempt in range(4):
            try:
                os.replace(temp, path)
                break
            except PermissionError as exc:
                # Windows readers/scanners can briefly deny atomic replacement.
                # Preserve the old file and propagate permanent access denial.
                if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == 3:
                    raise
                time.sleep(0.05 * (2**attempt))
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


class Journal:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as conn:
            conn.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS records (
                    kind TEXT NOT NULL, key TEXT NOT NULL, value TEXT NOT NULL,
                    PRIMARY KEY(kind,key)
                );
            """)

    @contextmanager
    def connect(self):
        conn = sqlite3.connect(self.path, timeout=30)
        try:
            conn.execute("PRAGMA synchronous=FULL")
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def read_object(conn: sqlite3.Connection, kind: str, key: str) -> dict | None:
        """Reserve None for absent rows. An invalid object must fail structural validation."""
        row = conn.execute(
            "SELECT value FROM records WHERE kind=? AND key=?", (kind, key)
        ).fetchone()
        if row is None:
            return None
        try:
            value = strict_json(row[0])
        except (ValueError, TypeError, RecursionError):
            return {}
        return value if isinstance(value, dict) else {}

    def get(self, kind: str, key: str):
        with self.connect() as conn:
            row = conn.execute(
                "SELECT value FROM records WHERE kind=? AND key=?", (kind, key)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def put(self, kind: str, key: str, value):
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO records VALUES(?,?,?) ON CONFLICT(kind,key) "
                "DO UPDATE SET value=excluded.value",
                (kind, key, canonical(value)),
            )

    def finish_analysis(self, key, record):
        with self.connect() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO records VALUES(?,?,?)", ("llm", key, canonical(record))
            )
            conn.execute(
                "DELETE FROM records WHERE kind='analysis_pending' AND key=?",
                (record["attempt_id"],),
            )

    def start_analysis(self, key, record, contract, tokens):
        with self.connect() as conn:
            conn.executemany(
                "INSERT OR REPLACE INTO records VALUES(?,?,?)",
                [
                    ("llm", key, canonical(record)),
                    ("analysis_contract", contract, canonical({"key": key, "tokens": tokens})),
                    (
                        "analysis_pending",
                        record["attempt_id"],
                        canonical(
                            {
                                "cache_key": key,
                                "attempts": record["attempts"],
                                "model": record["model"],
                                "analysis_kind": record["analysis_kind"],
                                "members": record["members"],
                                "source_thread": record["source_thread"],
                                "in_flight": True,
                            }
                        ),
                    ),
                ],
            )

    def sparse_history(self):
        """Only unindexed historical attempts need offline attribution."""
        with self.connect() as conn:
            rows = conn.execute("""
                SELECT key,value FROM records WHERE kind='llm'
                AND json_extract(value,'$.attempts')>0
                AND json_type(value,'$.result') IS NULL
                AND (coalesce(json_extract(value,'$.analysis_kind'),'') NOT IN ('text','visual')
                     OR (json_type(value,'$.members') IS NULL
                      AND json_type(value,'$.image_ids') IS NULL)
                     OR NOT EXISTS (SELECT 1 FROM records AS c
                         WHERE c.kind='analysis_contract'
                         AND json_extract(c.value,'$.key')=records.key))
            """).fetchall()
        return [(k, json.loads(v)) for k, v in rows]

    def legacy_intents(self, kind):
        # New attempts are indexed transactionally. Avoid decoding every past transcription.
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT key,value FROM records WHERE kind='llm'
                AND json_extract(value,'$.analysis_kind')=?
                AND json_type(value,'$.result') IS NULL
            """,
                (kind,),
            ).fetchall()
        return [(key, json.loads(value)) for key, value in rows]

    def records(self, kind: str):
        with self.connect() as conn:
            rows = conn.execute("SELECT key,value FROM records WHERE kind=?", (kind,)).fetchall()
        return [(key, json.loads(value)) for key, value in rows]
