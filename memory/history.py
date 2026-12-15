"""Local searchable transcripts. Audio and tool payloads are never recorded here."""
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from uuid import uuid4

from memory.memory_manager import BASE_DIR

DATABASE = BASE_DIR / "memory" / "conversations.db"
SESSION = uuid4().hex


@contextmanager
def _database():
    with closing(sqlite3.connect(DATABASE, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute("""CREATE VIRTUAL TABLE IF NOT EXISTS messages USING fts5(
                body, author UNINDEXED, stamp UNINDEXED, session UNINDEXED,
                tokenize='unicode61 remove_diacritics 2')""")
            yield db


def record(author, text):
    if not text.strip():
        return
    stamp = datetime.now().isoformat(timespec="seconds")
    with _database() as db:
        db.execute("INSERT INTO messages(body, author, stamp, session) VALUES (?, ?, ?, ?)",
                   (text, author, stamp, SESSION))


def search(query="", day="", limit=30, offset=0, *, previous=False):
    clauses, values = [], []
    words = re.findall(r"[^\W_]+", query or "")
    if query and query.strip() and not words:
        clauses.append("instr(body, ?) > 0")
        values.append(query.strip())
    elif words:
        clauses.append("messages MATCH ?")
        values.append(" AND ".join(f'"{word}"' for word in words[:20]))
    if day:
        clauses.append("substr(stamp,1,10) = ?")
        values.append(day)
    if previous:
        clauses.append("session != ?")
        values.append(SESSION)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    with _database() as db:
        return db.execute("SELECT rowid, * FROM messages" + where +
                          " ORDER BY rowid DESC LIMIT ? OFFSET ?",
                          [*values, limit, offset]).fetchall()


def recall(query="", day=""):
    """Give the model bounded excerpts plus adjacent replies in the same session."""
    hits = search(query, day, limit=5, previous=not (query or day))
    if not hits:
        return ""
    excerpts = {}
    with _database() as db:
        for hit in hits:
            index = hit["rowid"]
            for row in db.execute(
                "SELECT rowid, * FROM messages WHERE rowid BETWEEN ? AND ? AND session = ?",
                (index - 1, index + 1, hit["session"]),
            ):
                if day and not row["stamp"].startswith(day):
                    continue
                excerpts[row["rowid"]] = f'{row["stamp"]} {row["author"]}: {row["body"][:600]}'
    recent = []
    remaining = 4500
    for index in sorted(excerpts, reverse=True):
        line = excerpts[index]
        if len(line) > remaining:
            break
        recent.append(line)
        remaining -= len(line) + 1
    return "\n".join(reversed(recent))


def delete(row):
    with _database() as db:
        db.execute("DELETE FROM messages WHERE rowid = ? AND session = ? AND stamp = ? AND body = ?",
                   (row["rowid"], row["session"], row["stamp"], row["body"]))
