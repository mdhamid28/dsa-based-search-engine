"""
Storage layer: JSON flat-file + optional SQLite for the search index.
Handles deduplication, merging, and incremental updates.
"""

import json
import sqlite3
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

DATA_DIR = Path(__file__).parent / "data"
DATA_DIR.mkdir(exist_ok=True)

JSON_PATH = DATA_DIR / "problems.json"
DB_PATH = DATA_DIR / "problems.db"


# ─── JSON flat-file storage ───────────────────────────────────────────────────

def load_json() -> dict[str, dict]:
    """Load existing problems keyed by their unique ID."""
    if not JSON_PATH.exists():
        return {}
    with open(JSON_PATH, "r", encoding="utf-8") as f:
        problems = json.load(f)
    # Support both list and dict formats
    if isinstance(problems, list):
        return {p["id"]: p for p in problems}
    return problems


def save_json(problems: dict[str, dict]) -> None:
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(list(problems.values()), f, ensure_ascii=False, indent=2)
    logger.info(f"Saved {len(problems)} problems to {JSON_PATH}")


def merge_problems(existing: dict[str, dict],
                   new_problems: list[dict]) -> tuple[dict[str, dict], int, int]:
    """
    Merge new problems into existing dict.
    Returns (merged_dict, new_count, updated_count).
    """
    new_count = updated_count = 0
    for p in new_problems:
        pid = p["id"]
        if pid not in existing:
            p["scraped_at"] = datetime.utcnow().isoformat()
            existing[pid] = p
            new_count += 1
        else:
            # Update fields that may have changed (stats, statement)
            old = existing[pid]
            changed = False
            for field in ("solved_count", "ac_rate", "statement", "rating"):
                if field in p and p[field] is not None and p[field] != old.get(field):
                    old[field] = p[field]
                    changed = True
            if changed:
                old["updated_at"] = datetime.utcnow().isoformat()
                updated_count += 1

    return existing, new_count, updated_count


# ─── SQLite FTS5 index ────────────────────────────────────────────────────────

def init_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS problems (
            id          TEXT PRIMARY KEY,
            platform    TEXT,
            title       TEXT,
            url         TEXT,
            difficulty  TEXT,
            rating      INTEGER,
            tags        TEXT,       -- JSON array string
            solved_count INTEGER,
            ac_rate     REAL,
            statement   TEXT,
            scraped_at  TEXT
        )
    """)
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS problems_fts USING fts5(
            id,
            title,
            tags,
            statement,
            content=problems,
            content_rowid=rowid
        )
    """)
    conn.commit()
    return conn


def upsert_to_db(conn: sqlite3.Connection, problems: list[dict]) -> None:
    rows = []
    for p in problems:
        rows.append((
            p["id"],
            p.get("platform", ""),
            p.get("title", ""),
            p.get("url", ""),
            p.get("difficulty", ""),
            p.get("rating"),
            json.dumps(p.get("tags", [])),
            p.get("solved_count"),
            p.get("ac_rate"),
            p.get("statement", ""),
            p.get("scraped_at", datetime.utcnow().isoformat()),
        ))

    conn.executemany("""
        INSERT INTO problems
            (id, platform, title, url, difficulty, rating, tags,
             solved_count, ac_rate, statement, scraped_at)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET
            title        = excluded.title,
            difficulty   = excluded.difficulty,
            rating       = excluded.rating,
            tags         = excluded.tags,
            solved_count = excluded.solved_count,
            ac_rate      = excluded.ac_rate,
            statement    = COALESCE(excluded.statement, problems.statement)
    """, rows)

    # Rebuild FTS index
    conn.execute("INSERT INTO problems_fts(problems_fts) VALUES('rebuild')")
    conn.commit()
    logger.info(f"Upserted {len(rows)} problems into SQLite")


def search_db(conn: sqlite3.Connection,
              query: str,
              platform: Optional[str] = None,
              difficulty: Optional[str] = None,
              limit: int = 20) -> list[dict]:
    """
    Full-text search with optional filters.
    """
    sql = """
        SELECT p.id, p.platform, p.title, p.url, p.difficulty,
               p.rating, p.tags, p.solved_count, p.ac_rate
        FROM problems_fts f
        JOIN problems p ON p.rowid = f.rowid
        WHERE problems_fts MATCH ?
    """
    params: list = [query]

    if platform:
        sql += " AND p.platform = ?"
        params.append(platform)
    if difficulty:
        sql += " AND p.difficulty = ?"
        params.append(difficulty)

    sql += " LIMIT ?"
    params.append(limit)

    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    rows = cur.fetchall()
    results = []
    for row in rows:
        d = dict(zip(cols, row))
        d["tags"] = json.loads(d.get("tags") or "[]")
        results.append(d)
    return results