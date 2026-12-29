"""SQLite storage for MockMate.

Tables:
    sessions   one row per mock interview
    questions  one row per question asked (including follow-ups and re-asks)
    answers    one row per graded answer, linked to its question
    topics     running statistics per topic, used to pick weak areas

Everything lives in one file: data/mockmate.db (config.DB_PATH).
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS profiles (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    name           TEXT NOT NULL COLLATE NOCASE UNIQUE,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    structured_json TEXT NOT NULL DEFAULT '{}',
    resume_text    TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    role       TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    avg_score  REAL,
    profile_id INTEGER REFERENCES profiles(id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS questions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    topic       TEXT,
    asked_at    TEXT NOT NULL,
    is_follow_up INTEGER NOT NULL DEFAULT 0,
    review_of   INTEGER REFERENCES questions(id) ON DELETE SET NULL,
    retrieved_chunks TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_questions_session ON questions(session_id);

CREATE TABLE IF NOT EXISTS answers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    question_id   INTEGER NOT NULL UNIQUE REFERENCES questions(id) ON DELETE CASCADE,
    answer        TEXT NOT NULL,
    score         INTEGER NOT NULL,
    strengths     TEXT NOT NULL DEFAULT '[]',
    improvements  TEXT NOT NULL DEFAULT '[]',
    model_answer  TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    next_review   TEXT
);
CREATE INDEX IF NOT EXISTS idx_answers_next_review ON answers(next_review);

-- Legacy global topic stats (kept untouched for unprofiled sessions).
CREATE TABLE IF NOT EXISTS topics (
    topic       TEXT PRIMARY KEY,
    attempts    INTEGER NOT NULL DEFAULT 0,
    total_score INTEGER NOT NULL DEFAULT 0,
    last_score  INTEGER,
    last_seen   TEXT
);

-- Per-profile weak-topic stats (schema v2).
CREATE TABLE IF NOT EXISTS profile_topics (
    profile_id  INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    topic       TEXT NOT NULL,
    attempts    INTEGER NOT NULL DEFAULT 0,
    total_score INTEGER NOT NULL DEFAULT 0,
    last_score  INTEGER,
    last_seen   TEXT,
    PRIMARY KEY (profile_id, topic)
);

-- Resume / JD chunks and their embeddings (schema v2).
CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    profile_id  INTEGER NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    source      TEXT NOT NULL CHECK (source IN ('resume', 'jd')),
    chunk_index INTEGER NOT NULL,
    text        TEXT NOT NULL,
    embedding   BLOB NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_profile_source ON chunks(profile_id, source);
"""

_SCHEMA_VERSION = 3


@contextmanager
def _connect() -> Iterator[sqlite3.Connection]:
    """Open a short-lived connection and commit on success."""
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(config.DB_PATH)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


# --- sessions ----------------------------------------------------------

def init_db() -> None:
    with _connect() as conn:
        conn.executescript(_SCHEMA)
        _migrate(conn)


def _migrate(conn: sqlite3.Connection) -> None:
    """Additive, idempotent schema migration that keeps existing history."""
    session_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()
    }
    if "profile_id" not in session_columns:
        conn.execute(
            "ALTER TABLE sessions ADD COLUMN profile_id INTEGER "
            "REFERENCES profiles(id) ON DELETE SET NULL"
        )
    question_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(questions)").fetchall()
    }
    if "retrieved_chunks" not in question_columns:
        conn.execute(
            "ALTER TABLE questions ADD COLUMN retrieved_chunks TEXT NOT NULL DEFAULT '[]'"
        )
    profile_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(profiles)").fetchall()
    }
    if "facts_source_hash" not in profile_columns:
        conn.execute(
            "ALTER TABLE profiles ADD COLUMN facts_source_hash TEXT NOT NULL DEFAULT ''"
        )
    conn.execute(f"PRAGMA user_version = {_SCHEMA_VERSION}")


def start_session(role: str, difficulty: str, profile_id: int | None = None) -> int:
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO sessions (started_at, role, difficulty, profile_id) VALUES (?, ?, ?, ?)",
            (_now(), role, difficulty, profile_id),
        )
        return int(cursor.lastrowid)


def finish_session(session_id: int, avg_score: float | None) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE sessions SET ended_at = ?, avg_score = ? WHERE id = ?",
            (_now(), avg_score, session_id),
        )


# --- answers -----------------------------------------------------------

def save_exchange(
    *,
    session_id: int,
    question: str,
    answer: str,
    result: dict,
    is_follow_up: bool = False,
    review_of: int | None = None,
    profile_id: int | None = None,
    retrieved_chunks: list[dict] | None = None,
) -> None:
    """Save one question, its answer and the score; update topic stats."""
    topics: list[str] = result.get("topics") or ["general"]
    retrieved = json.dumps(retrieved_chunks or [], ensure_ascii=False)
    with _connect() as conn:
        cursor = conn.execute(
            """INSERT INTO questions
                   (session_id, question, topic, asked_at, is_follow_up, review_of, retrieved_chunks)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (session_id, question, topics[0], _now(), int(is_follow_up), review_of, retrieved),
        )
        question_id = int(cursor.lastrowid)
        conn.execute(
            """INSERT INTO answers
                   (question_id, answer, score, strengths, improvements, model_answer, created_at, next_review)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                question_id,
                answer,
                result["score"],
                json.dumps(result["strengths"]),
                json.dumps(result["improvements"]),
                result["model_answer"],
                _now(),
                _next_review(result["score"]),
            ),
        )
        for topic in topics:
            if profile_id is not None:
                conn.execute(
                    """INSERT INTO profile_topics
                           (profile_id, topic, attempts, total_score, last_score, last_seen)
                       VALUES (?, ?, 1, ?, ?, ?)
                       ON CONFLICT(profile_id, topic) DO UPDATE SET
                           attempts    = attempts + 1,
                           total_score = total_score + excluded.total_score,
                           last_score  = excluded.last_score,
                           last_seen   = excluded.last_seen""",
                    (profile_id, topic, result["score"], result["score"], _now()),
                )
            else:
                conn.execute(
                    """INSERT INTO topics (topic, attempts, total_score, last_score, last_seen)
                       VALUES (?, 1, ?, ?, ?)
                       ON CONFLICT(topic) DO UPDATE SET
                           attempts    = attempts + 1,
                           total_score = total_score + excluded.total_score,
                           last_score  = excluded.last_score,
                           last_seen   = excluded.last_seen""",
                    (topic, result["score"], result["score"], _now()),
                )


# --- learning between sessions -----------------------------------------

def get_weakest_topics(limit: int = 3, profile_id: int | None = None) -> list[str]:
    """Topics with the lowest average score first (per profile when given)."""
    with _connect() as conn:
        if profile_id is None:
            rows = conn.execute(
                """SELECT topic FROM topics
                   WHERE attempts > 0
                   ORDER BY (total_score * 1.0 / attempts) ASC, attempts DESC, last_seen DESC
                   LIMIT ?""",
                (limit,),
            ).fetchall()
        else:
            rows = conn.execute(
                """SELECT topic FROM profile_topics
                   WHERE profile_id = ? AND attempts > 0
                   ORDER BY (total_score * 1.0 / attempts) ASC, attempts DESC, last_seen DESC
                   LIMIT ?""",
                (profile_id, limit),
            ).fetchall()
    return [row["topic"] for row in rows]


def get_due_review_questions(
    limit: int = 1, profile_id: int | None = None
) -> list[sqlite3.Row]:
    """Low-scoring questions whose spaced-repetition interval has passed.

    A question that was already re-asked (a newer question points at it via
    review_of) is not returned again. Rows are scoped to the profile of the
    session they came from; profile_id=None means legacy unprofiled sessions.
    """
    with _connect() as conn:
        if profile_id is None:
            profile_clause = "s.profile_id IS NULL"
            params: tuple = (_now(), limit)
        else:
            profile_clause = "s.profile_id = ?"
            params = (_now(), profile_id, limit)
        rows = conn.execute(
            f"""SELECT q.id, q.question, q.topic, a.score, a.next_review
                FROM questions q
                JOIN answers a ON a.question_id = q.id
                JOIN sessions s ON s.id = q.session_id
                WHERE a.score <= 6
                  AND a.next_review IS NOT NULL
                  AND a.next_review <= ?
                  AND {profile_clause}
                  AND NOT EXISTS (SELECT 1 FROM questions q2 WHERE q2.review_of = q.id)
                ORDER BY a.score ASC, a.next_review ASC
                LIMIT ?""",
            params,
        ).fetchall()
    return list(rows)


def get_recent_sessions(limit: int = 5) -> list[sqlite3.Row]:
    """Most recent sessions first, for the home screen and history table."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT s.id, s.started_at, s.ended_at, s.role, s.difficulty,
                      s.avg_score, s.profile_id, p.name AS profile_name
               FROM sessions s
               LEFT JOIN profiles p ON p.id = s.profile_id
               ORDER BY s.id DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    return list(rows)


def get_session_details(session_id: int) -> list[sqlite3.Row]:
    """Every question of a session with its answer and feedback (if graded)."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT q.question, q.topic, q.is_follow_up, q.retrieved_chunks,
                      a.answer, a.score, a.strengths, a.improvements, a.model_answer
               FROM questions q
               LEFT JOIN answers a ON a.question_id = q.id
               WHERE q.session_id = ?
               ORDER BY q.id""",
            (session_id,),
        ).fetchall()
    return list(rows)


def session_stats(session_id: int) -> dict[str, Any]:
    """Aggregates for the end-of-session summary."""
    with _connect() as conn:
        row = conn.execute(
            """SELECT COUNT(*) AS answered,
                      AVG(a.score) AS avg_score,
                      MIN(a.score) AS min_score,
                      MAX(a.score) AS max_score
               FROM answers a
               JOIN questions q ON q.id = a.question_id
               WHERE q.session_id = ?""",
            (session_id,),
        ).fetchone()
        topic_rows = conn.execute(
            """SELECT q.topic, AVG(a.score) AS avg_score
               FROM answers a
               JOIN questions q ON q.id = a.question_id
               WHERE q.session_id = ? AND q.topic IS NOT NULL
               GROUP BY q.topic
               ORDER BY avg_score ASC""",
            (session_id,),
        ).fetchall()
    return {
        "answered": row["answered"] or 0,
        "avg_score": row["avg_score"],
        "min_score": row["min_score"],
        "max_score": row["max_score"],
        "topics": [(topic_row["topic"], topic_row["avg_score"]) for topic_row in topic_rows],
    }


# --- profiles ----------------------------------------------------------

def list_profiles() -> list[sqlite3.Row]:
    """All profiles, alphabetically, with their structured JSON text."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT id, name, created_at, updated_at, structured_json
               FROM profiles ORDER BY name COLLATE NOCASE"""
        ).fetchall()
    return list(rows)


def get_profile(profile_id: int) -> sqlite3.Row | None:
    with _connect() as conn:
        row = conn.execute(
            """SELECT id, name, created_at, updated_at, structured_json, resume_text
               FROM profiles WHERE id = ?""",
            (profile_id,),
        ).fetchone()
    return row


def create_profile(name: str) -> int:
    clean = " ".join(str(name).split()).strip()
    if not clean:
        raise ValueError("Profile name cannot be empty.")
    if len(clean) > 60:
        raise ValueError("Profile name is too long (maximum 60 characters).")
    now = _now()
    try:
        with _connect() as conn:
            cursor = conn.execute(
                "INSERT INTO profiles (name, created_at, updated_at) VALUES (?, ?, ?)",
                (clean, now, now),
            )
            return int(cursor.lastrowid)
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"A profile named '{clean}' already exists.") from exc


def rename_profile(profile_id: int, name: str) -> None:
    clean = " ".join(str(name).split()).strip()
    if not clean:
        raise ValueError("Profile name cannot be empty.")
    if len(clean) > 60:
        raise ValueError("Profile name is too long (maximum 60 characters).")
    try:
        with _connect() as conn:
            cursor = conn.execute(
                "UPDATE profiles SET name = ?, updated_at = ? WHERE id = ?",
                (clean, _now(), profile_id),
            )
            if cursor.rowcount == 0:
                raise ValueError("That profile no longer exists.")
    except sqlite3.IntegrityError as exc:
        raise ValueError(f"A profile named '{clean}' already exists.") from exc


def delete_profile(profile_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))


def get_structured_json(profile_id: int) -> dict:
    row = get_profile(profile_id)
    if row is None:
        return {}
    try:
        data = json.loads(row["structured_json"] or "{}")
    except (TypeError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_structured_json(profile_id: int, data: dict | str) -> None:
    if isinstance(data, str):
        try:
            parsed = json.loads(data)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON: {exc}") from exc
    else:
        parsed = data
    if not isinstance(parsed, dict):
        raise ValueError("Structured profile data must be a JSON object.")
    with _connect() as conn:
        conn.execute(
            "UPDATE profiles SET structured_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(parsed, ensure_ascii=False), _now(), profile_id),
        )


def set_resume_text(profile_id: int, text: str) -> None:
    with _connect() as conn:
        conn.execute(
            "UPDATE profiles SET resume_text = ?, updated_at = ? WHERE id = ?",
            (text, _now(), profile_id),
        )


def get_resume_text(profile_id: int) -> str:
    row = get_profile(profile_id)
    return str(row["resume_text"] or "") if row is not None else ""


def text_fingerprint(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def set_facts_source_hash(profile_id: int, digest: str) -> None:
    """Remember which resume text the stored structured facts were extracted from."""
    with _connect() as conn:
        conn.execute(
            "UPDATE profiles SET facts_source_hash = ? WHERE id = ?",
            (digest, profile_id),
        )


def get_profile_snapshot(profile_id: int) -> dict | None:
    """Everything the profile screen needs, read on one connection."""
    with _connect() as conn:
        row = conn.execute(
            """SELECT id, name, structured_json, resume_text, facts_source_hash
               FROM profiles WHERE id = ?""",
            (profile_id,),
        ).fetchone()
        if row is None:
            return None
        count_rows = conn.execute(
            """SELECT source, COUNT(*) AS n FROM chunks
               WHERE profile_id = ? GROUP BY source""",
            (profile_id,),
        ).fetchall()
    counts = {"resume": 0, "jd": 0}
    for count_row in count_rows:
        counts[str(count_row["source"])] = int(count_row["n"])
    try:
        facts = json.loads(row["structured_json"] or "{}")
    except (TypeError, json.JSONDecodeError):
        facts = {}
    return {
        "id": int(row["id"]),
        "name": str(row["name"]),
        "facts": facts if isinstance(facts, dict) else {},
        "counts": counts,
        "has_resume_text": bool(str(row["resume_text"] or "").strip()),
        "facts_source_hash": str(row["facts_source_hash"] or ""),
    }


# --- chunks (resume / JD chunks and embeddings) ------------------------

def replace_chunks(
    profile_id: int, source: str, rows: list[tuple[int, str, bytes]]
) -> int:
    """Replace one source's chunks for a profile (index, text, embedding blob)."""
    if source not in ("resume", "jd"):
        raise ValueError("source must be 'resume' or 'jd'")
    now = _now()
    with _connect() as conn:
        conn.execute(
            "DELETE FROM chunks WHERE profile_id = ? AND source = ?",
            (profile_id, source),
        )
        conn.executemany(
            """INSERT INTO chunks
                   (profile_id, source, chunk_index, text, embedding, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            [
                (profile_id, source, index, text, blob, now)
                for index, text, blob in rows
            ],
        )
        conn.execute(
            "UPDATE profiles SET updated_at = ? WHERE id = ?", (now, profile_id)
        )
    return len(rows)


def get_chunks(profile_id: int) -> list[sqlite3.Row]:
    with _connect() as conn:
        rows = conn.execute(
            """SELECT id, source, chunk_index, text, embedding
               FROM chunks WHERE profile_id = ?
               ORDER BY source, chunk_index""",
            (profile_id,),
        ).fetchall()
    return list(rows)


def chunk_signature(profile_id: int) -> tuple[int, int]:
    """Changes whenever a profile's chunks are replaced (ids are never reused)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(MAX(id), 0) AS top FROM chunks WHERE profile_id = ?",
            (profile_id,),
        ).fetchone()
    return int(row["n"]), int(row["top"])


def chunk_counts(profile_id: int) -> dict[str, int]:
    with _connect() as conn:
        rows = conn.execute(
            """SELECT source, COUNT(*) AS n FROM chunks
               WHERE profile_id = ? GROUP BY source""",
            (profile_id,),
        ).fetchall()
    counts = {"resume": 0, "jd": 0}
    for row in rows:
        counts[str(row["source"])] = int(row["n"])
    return counts


# --- helpers ------------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _next_review(score: int) -> str:
    """Simple spaced repetition: weaker answers come back sooner."""
    if score <= 4:
        days = 1
    elif score <= 6:
        days = 3
    elif score <= 8:
        days = 7
    else:
        days = 14
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat(timespec="seconds")
