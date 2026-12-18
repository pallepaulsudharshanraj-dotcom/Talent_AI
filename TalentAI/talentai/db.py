"""SQLite persistence layer and repository helpers for TalentAI."""

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any, Dict, List, Optional

from flask import current_app, g
from werkzeug.security import generate_password_hash


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('admin', 'user')) DEFAULT 'user',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS resumes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    original_filename TEXT NOT NULL,
    stored_filename TEXT NOT NULL,
    file_format TEXT NOT NULL,
    page_count INTEGER NOT NULL DEFAULT 1,
    word_count INTEGER NOT NULL DEFAULT 0,
    raw_text TEXT NOT NULL,
    candidate_name TEXT NOT NULL,
    candidate_email TEXT,
    candidate_phone TEXT,
    skills_json TEXT NOT NULL DEFAULT '[]',
    soft_skills_json TEXT NOT NULL DEFAULT '[]',
    sections_json TEXT NOT NULL DEFAULT '[]',
    impact_score REAL NOT NULL DEFAULT 0.0,
    brevity_score REAL NOT NULL DEFAULT 0.0,
    style_score REAL NOT NULL DEFAULT 0.0,
    soft_skills_score REAL NOT NULL DEFAULT 0.0,
    overall_score REAL NOT NULL DEFAULT 0.0,
    feedback_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'completed',
    processing_ms REAL NOT NULL DEFAULT 0.0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS pipeline_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    resume_id INTEGER,
    correlation_id TEXT NOT NULL,
    event_type TEXT NOT NULL,
    stage TEXT NOT NULL,
    status TEXT NOT NULL,
    duration_ms REAL NOT NULL DEFAULT 0.0,
    details_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    FOREIGN KEY (resume_id) REFERENCES resumes (id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS activity_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER,
    action TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id INTEGER,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_resumes_user_id ON resumes(user_id);
CREATE INDEX IF NOT EXISTS idx_resumes_overall_score ON resumes(overall_score DESC);
CREATE INDEX IF NOT EXISTS idx_pipeline_events_resume_id ON pipeline_events(resume_id);
CREATE INDEX IF NOT EXISTS idx_activity_logs_created_at ON activity_logs(created_at DESC);
"""


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection configured with Row factory and foreign keys."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    """Return the request-scoped database connection inside a Flask request."""
    if "db" not in g:
        g.db = get_connection(current_app.config["DATABASE_PATH"])
    return g.db


def close_db(_error: Optional[BaseException] = None) -> None:
    """Close the request-scoped database connection if open."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(db_path: str, seed_demo: bool = True) -> None:
    """Create database tables and optionally seed demo HR admin and standard user."""
    conn = get_connection(db_path)
    try:
        conn.executescript(SCHEMA_SQL)
        if seed_demo:
            _seed_demo_accounts(conn)
        conn.commit()
    finally:
        conn.close()


def _seed_demo_accounts(conn: sqlite3.Connection) -> None:
    now = utc_now_iso()
    demo_users = [
        ("hr_admin", "admin@talentai.local", generate_password_hash("Admin@123"), "admin", now),
        ("jane_user", "user@talentai.local", generate_password_hash("User@123"), "user", now),
    ]
    for username, email, pw_hash, role, created_at in demo_users:
        conn.execute(
            """
            INSERT OR IGNORE INTO users (username, email, password_hash, role, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (username, email, pw_hash, role, created_at),
        )


def create_user(
    conn: sqlite3.Connection,
    username: str,
    email: str,
    password: str,
    role: str = "user",
) -> int:
    """Insert a new user with hashed password and return the user ID."""
    cur = conn.execute(
        """
        INSERT INTO users (username, email, password_hash, role, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        (username.strip(), email.strip().lower(), generate_password_hash(password), role, utc_now_iso()),
    )
    conn.commit()
    return int(cur.lastrowid)


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    return dict(row) if row else None


def get_user_by_email(conn: sqlite3.Connection, email: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM users WHERE email = ?", (email.strip().lower(),)).fetchone()
    return dict(row) if row else None


def get_user_by_username(conn: sqlite3.Connection, username: str) -> Optional[Dict[str, Any]]:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username.strip(),)).fetchone()
    return dict(row) if row else None


def log_activity(
    conn: sqlite3.Connection,
    user_id: Optional[int],
    action: str,
    resource_type: str,
    resource_id: Optional[int] = None,
    details: str = "",
) -> None:
    """Record an auditable user or system activity entry."""
    conn.execute(
        """
        INSERT INTO activity_logs (user_id, action, resource_type, resource_id, details, created_at)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (user_id, action, resource_type, resource_id, details, utc_now_iso()),
    )
    conn.commit()


def _deserialize_resume(row: sqlite3.Row) -> Dict[str, Any]:
    data = dict(row)
    data["skills"] = json.loads(data.pop("skills_json", "[]"))
    data["soft_skills"] = json.loads(data.pop("soft_skills_json", "[]"))
    data["sections"] = json.loads(data.pop("sections_json", "[]"))
    data["feedback"] = json.loads(data.pop("feedback_json", "[]"))
    return data


def save_resume_record(conn: sqlite3.Connection, record: Dict[str, Any]) -> int:
    """Persist a processed resume record and return its ID."""
    cur = conn.execute(
        """
        INSERT INTO resumes (
            user_id, original_filename, stored_filename, file_format,
            page_count, word_count, raw_text,
            candidate_name, candidate_email, candidate_phone,
            skills_json, soft_skills_json, sections_json,
            impact_score, brevity_score, style_score, soft_skills_score, overall_score,
            feedback_json, status, processing_ms, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record["user_id"],
            record["original_filename"],
            record["stored_filename"],
            record["file_format"],
            record["page_count"],
            record["word_count"],
            record["raw_text"],
            record["candidate_name"],
            record.get("candidate_email"),
            record.get("candidate_phone"),
            json.dumps(record.get("skills", [])),
            json.dumps(record.get("soft_skills", [])),
            json.dumps(record.get("sections", [])),
            record["impact_score"],
            record["brevity_score"],
            record["style_score"],
            record["soft_skills_score"],
            record["overall_score"],
            json.dumps(record.get("feedback", [])),
            record.get("status", "completed"),
            record.get("processing_ms", 0.0),
            record.get("created_at", utc_now_iso()),
        ),
    )
    conn.commit()
    return int(cur.lastrowid)


def save_pipeline_events(
    conn: sqlite3.Connection,
    resume_id: Optional[int],
    events: List[Dict[str, Any]],
) -> None:
    """Persist pipeline stage events linked to a resume."""
    for ev in events:
        conn.execute(
            """
            INSERT INTO pipeline_events (
                resume_id, correlation_id, event_type, stage, status, duration_ms, details_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                resume_id,
                ev["correlation_id"],
                ev["event_type"],
                ev["stage"],
                ev["status"],
                ev.get("duration_ms", 0.0),
                json.dumps(ev.get("details", {})),
                ev.get("timestamp", utc_now_iso()),
            ),
        )
    conn.commit()


def get_resumes_for_user(conn: sqlite3.Connection, user_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT r.*, u.username AS uploader_username
        FROM resumes r
        JOIN users u ON u.id = r.user_id
        WHERE r.user_id = ?
        ORDER BY r.created_at DESC, r.id DESC
        """,
        (user_id,),
    ).fetchall()
    return [_deserialize_resume(row) for row in rows]


def get_all_resumes(
    conn: sqlite3.Connection,
    search: str = "",
    skill: str = "",
    min_score: Optional[float] = None,
    sort_by: str = "created_at",
) -> List[Dict[str, Any]]:
    """Query all candidate resumes with optional filtering and sorting (Admin view)."""
    query = """
        SELECT r.*, u.username AS uploader_username, u.email AS uploader_email
        FROM resumes r
        JOIN users u ON u.id = r.user_id
        WHERE 1=1
    """
    params: List[Any] = []

    if search.strip():
        like = f"%{search.strip()}%"
        query += " AND (r.candidate_name LIKE ? OR r.candidate_email LIKE ? OR r.original_filename LIKE ? OR r.skills_json LIKE ?)"
        params.extend([like, like, like, like])

    if skill.strip():
        query += " AND r.skills_json LIKE ?"
        params.append(f'%"{skill.strip()}"%')

    if min_score is not None:
        query += " AND r.overall_score >= ?"
        params.append(min_score)

    sort_map = {
        "overall_score": "r.overall_score DESC, r.id DESC",
        "impact_score": "r.impact_score DESC, r.id DESC",
        "name": "r.candidate_name ASC, r.id DESC",
        "created_at": "r.created_at DESC, r.id DESC",
    }
    order_clause = sort_map.get(sort_by, sort_map["created_at"])
    query += f" ORDER BY {order_clause}"

    rows = conn.execute(query, params).fetchall()
    return [_deserialize_resume(row) for row in rows]


def get_resume_by_id(conn: sqlite3.Connection, resume_id: int) -> Optional[Dict[str, Any]]:
    row = conn.execute(
        """
        SELECT r.*, u.username AS uploader_username, u.email AS uploader_email
        FROM resumes r
        JOIN users u ON u.id = r.user_id
        WHERE r.id = ?
        """,
        (resume_id,),
    ).fetchone()
    return _deserialize_resume(row) if row else None


def delete_resume_by_id(conn: sqlite3.Connection, resume_id: int) -> bool:
    cur = conn.execute("DELETE FROM resumes WHERE id = ?", (resume_id,))
    conn.commit()
    return cur.rowcount > 0


def get_pipeline_events_for_resume(conn: sqlite3.Connection, resume_id: int) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT * FROM pipeline_events
        WHERE resume_id = ?
        ORDER BY id ASC
        """,
        (resume_id,),
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["details"] = json.loads(item.pop("details_json", "{}"))
        result.append(item)
    return result


def get_recent_activity_logs(conn: sqlite3.Connection, limit: int = 40) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT a.*, u.username
        FROM activity_logs a
        LEFT JOIN users u ON u.id = a.user_id
        ORDER BY a.id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(row) for row in rows]


def get_recent_pipeline_events(conn: sqlite3.Connection, limit: int = 40) -> List[Dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT e.*, r.candidate_name, r.original_filename
        FROM pipeline_events e
        LEFT JOIN resumes r ON r.id = e.resume_id
        ORDER BY e.id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["details"] = json.loads(item.pop("details_json", "{}"))
        result.append(item)
    return result
