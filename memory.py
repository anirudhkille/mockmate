"""SQLite storage for MockMate.

Tables:
    sessions   one row per mock interview
    questions  one row per question asked (including follow-ups and re-asks)
    answers    one row per graded answer, linked to its question
    topics     running statistics per topic, used to pick weak areas

Everything lives in one file: data/mockmate.db (config.DB_PATH).
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

import config

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    ended_at   TEXT,
    role       TEXT NOT NULL,
    difficulty TEXT NOT NULL,
    avg_score  REAL
);

CREATE TABLE IF NOT EXISTS questions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    question    TEXT NOT NULL,
    topic       TEXT,
    asked_at    TEXT NOT NULL,
    is_follow_up INTEGER NOT NULL DEFAULT 0,
    review_of   INTEGER REFERENCES questions(id) ON DELETE SET NULL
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

CREATE TABLE IF NOT EXISTS topics (
    topic       TEXT PRIMARY KEY,
    attempts    INTEGER NOT NULL DEFAULT 0,
    total_score INTEGER NOT NULL DEFAULT 0,
    last_score  INTEGER,
    last_seen   TEXT
);
"""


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


def start_session(role: str, difficulty: str) -> int:
    with _connect() as conn:
        cursor = conn.execute(
            "INSERT INTO sessions (started_at, role, difficulty) VALUES (?, ?, ?)",
            (_now(), role, difficulty),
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
) -> None:
    """Save one question, its answer and the score; update topic stats."""
    topics: list[str] = result.get("topics") or ["general"]
    with _connect() as conn:
        cursor = conn.execute(
            """INSERT INTO questions (session_id, question, topic, asked_at, is_follow_up, review_of)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (session_id, question, topics[0], _now(), int(is_follow_up), review_of),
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

def get_weakest_topics(limit: int = 3) -> list[str]:
    """Topics with the lowest average score first."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT topic FROM topics
               WHERE attempts > 0
               ORDER BY (total_score * 1.0 / attempts) ASC, attempts DESC, last_seen DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    return [row["topic"] for row in rows]


def get_due_review_questions(limit: int = 1) -> list[sqlite3.Row]:
    """Low-scoring questions whose spaced-repetition interval has passed.

    A question that was already re-asked (a newer question points at it via
    review_of) is not returned again.
    """
    with _connect() as conn:
        rows = conn.execute(
            """SELECT q.id, q.question, q.topic, a.score, a.next_review
               FROM questions q
               JOIN answers a ON a.question_id = q.id
               WHERE a.score <= 6
                 AND a.next_review IS NOT NULL
                 AND a.next_review <= ?
                 AND NOT EXISTS (SELECT 1 FROM questions q2 WHERE q2.review_of = q.id)
               ORDER BY a.score ASC, a.next_review ASC
               LIMIT ?""",
            (_now(), limit),
        ).fetchall()
    return list(rows)


def get_recent_sessions(limit: int = 5) -> list[sqlite3.Row]:
    """Most recent sessions first, for the home screen and history table."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT id, started_at, ended_at, role, difficulty, avg_score
               FROM sessions
               ORDER BY id DESC
               LIMIT ?""",
            (limit,),
        ).fetchall()
    return list(rows)


def get_session_details(session_id: int) -> list[sqlite3.Row]:
    """Every question of a session with its answer and feedback (if graded)."""
    with _connect() as conn:
        rows = conn.execute(
            """SELECT q.question, q.topic, q.is_follow_up,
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
