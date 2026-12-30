"""Meetings, people and the items found in them, in one SQLite file."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS people(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT, phone TEXT,
  aliases TEXT NOT NULL DEFAULT '[]');
CREATE TABLE IF NOT EXISTS meetings(id INTEGER PRIMARY KEY, title TEXT NOT NULL, day TEXT NOT NULL, source TEXT,
  language TEXT, segments TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'new', extractor TEXT,
  created TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, title TEXT NOT NULL, owner_id INTEGER REFERENCES people(id) ON DELETE SET NULL, deadline TEXT,
  priority TEXT NOT NULL DEFAULT 'normal', evidence TEXT, at REAL, status TEXT NOT NULL DEFAULT 'proposed',
  tool TEXT, remote_id TEXT, remote_url TEXT, last_followup TEXT, followups INTEGER NOT NULL DEFAULT 0, done_on TEXT);
CREATE TABLE IF NOT EXISTS followups(id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
  sent TEXT NOT NULL, channel TEXT NOT NULL, message TEXT NOT NULL, ok INTEGER NOT NULL);
"""
STATUSES = ("proposed", "approved", "pushed", "done", "dismissed")
_LOCK = threading.RLock()


class InputError(ValueError):
    pass


@contextmanager
def connect():
    config.ensure_dirs()
    with _LOCK:
        con = sqlite3.connect(config.db_file(), timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        try:
            yield con
            con.commit()
        finally:
            con.close()


def init():
    with connect() as con:
        con.execute("PRAGMA journal_mode=WAL")
        con.executescript(SCHEMA)


def check_day(text):
    try:
        return date.fromisoformat(str(text).strip()[:10]).isoformat()
    except ValueError:
        raise InputError(f"'{text}' is not a date, use YYYY-MM-DD") from None


# ------------------------------------------------------------------ people

def people():
    with connect() as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM people ORDER BY name")]
    for r in rows:
        r["aliases"] = json.loads(r["aliases"] or "[]")
    return rows


def add_person(name, email="", phone="", aliases=()):
    name = str(name or "").strip()
    if not name:
        raise InputError("a person needs a name")
    if email and "@" not in email:
        raise InputError(f"'{email}' is not an email address")
    with connect() as con:
        old = con.execute("SELECT id FROM people WHERE lower(name)=lower(?)", (name,)).fetchone()
        if old:
            con.execute("UPDATE people SET email=COALESCE(NULLIF(?, ''), email), phone=COALESCE(NULLIF(?, ''), phone), "
                        "aliases=? WHERE id=?", (email, phone, json.dumps(list(aliases), ensure_ascii=False), old["id"]))
            return old["id"]
        return con.execute("INSERT INTO people(name, email, phone, aliases) VALUES(?,?,?,?)",
                           (name[:60], email or "", phone or "", json.dumps(list(aliases), ensure_ascii=False))).lastrowid


def delete_person(pid):
    with connect() as con:
        con.execute("DELETE FROM people WHERE id=?", (int(pid),))


# ------------------------------------------------------------------ meetings

def add_meeting(title, day, segments, source="text", language=""):
    if not segments:
        raise InputError("the meeting has no transcript")
    with connect() as con:
        return con.execute("INSERT INTO meetings(title, day, source, language, segments, created) VALUES(?,?,?,?,?,?)",
                           (str(title or "Meeting")[:120], check_day(day), source, language,
                            json.dumps(segments, ensure_ascii=False), datetime.now().isoformat(timespec="seconds"))).lastrowid


def meeting(mid):
    with connect() as con:
        row = con.execute("SELECT * FROM meetings WHERE id=?", (int(mid),)).fetchone()
    if not row:
        raise InputError(f"no meeting {mid}")
    m = dict(row)
    m["segments"] = json.loads(m["segments"])
    return m


def meetings():
    with connect() as con:
        rows = con.execute("""SELECT m.id, m.title, m.day, m.source, m.language, m.status, m.extractor,
            SUM(i.kind='action' AND i.status!='dismissed') AS actions, SUM(i.kind='decision' AND i.status!='dismissed') AS decisions,
            SUM(i.kind='action' AND i.status IN ('approved','pushed') AND i.deadline < date('now','localtime')) AS overdue
            FROM meetings m LEFT JOIN items i ON i.meeting_id=m.id GROUP BY m.id ORDER BY m.day DESC, m.id DESC""")
        return [dict(r) for r in rows]


def set_meeting(mid, **fields):
    allowed = {k: v for k, v in fields.items() if k in ("status", "extractor", "title", "segments", "language")}
    if "segments" in allowed:
        allowed["segments"] = json.dumps(allowed["segments"], ensure_ascii=False)
    if allowed:
        with connect() as con:
            con.execute(f"UPDATE meetings SET {', '.join(k + '=?' for k in allowed)} WHERE id=?", (*allowed.values(), int(mid)))


def delete_meeting(mid):
    with connect() as con:
        con.execute("DELETE FROM meetings WHERE id=?", (int(mid),))


# ------------------------------------------------------------------ items

def replace_items(mid, found):
    """New extraction results replace the proposals of this meeting; approved or pushed items stay."""
    with connect() as con:
        con.execute("DELETE FROM items WHERE meeting_id=? AND status IN ('proposed','dismissed')", (int(mid),))
        kept = {r["title"].lower() for r in con.execute("SELECT title FROM items WHERE meeting_id=?", (int(mid),))}
        for it in found:
            if it["title"].lower() in kept:
                continue
            con.execute("INSERT INTO items(meeting_id, kind, title, owner_id, deadline, priority, evidence, at) "
                        "VALUES(?,?,?,?,?,?,?,?)", (int(mid), it["kind"], it["title"][:300], it.get("owner_id"),
                                                    it.get("deadline"), it.get("priority", "normal"), it.get("evidence"),
                                                    it.get("at")))


def items(meeting_id=None, kinds=("action", "decision", "question"), statuses=None):
    sql = ("SELECT i.*, p.name AS owner, p.email AS owner_email, p.phone AS owner_phone, m.title AS meeting, m.day AS meeting_day "
           "FROM items i JOIN meetings m ON m.id=i.meeting_id LEFT JOIN people p ON p.id=i.owner_id WHERE i.kind IN (%s)"
           % ",".join("?" * len(kinds)))
    args = list(kinds)
    if meeting_id is not None:
        sql += " AND i.meeting_id=?"
        args.append(int(meeting_id))
    if statuses:
        sql += " AND i.status IN (%s)" % ",".join("?" * len(statuses))
        args += list(statuses)
    with connect() as con:
        return [dict(r) for r in con.execute(sql + " ORDER BY i.deadline IS NULL, i.deadline, i.id", args)]


def item(iid):
    found = [i for i in items() if i["id"] == int(iid)]
    if not found:
        raise InputError(f"no item {iid}")
    return found[0]


def update_item(iid, **fields):
    allowed = {}
    for k, v in fields.items():
        if k == "title":
            v = str(v or "").strip()
            if not v:
                raise InputError("the task needs a title")
        elif k == "deadline":
            v = check_day(v) if v else None
        elif k == "owner_id":
            v = int(v) if v not in (None, "", 0, "0") else None
        elif k == "status":
            if v not in STATUSES:
                raise InputError(f"unknown status {v}")
        elif k == "priority":
            if v not in ("low", "normal", "high"):
                raise InputError("priority must be low, normal or high")
        elif k not in ("tool", "remote_id", "remote_url", "last_followup", "followups", "done_on", "kind"):
            continue
        allowed[k] = v
    if allowed.get("status") == "done":
        allowed.setdefault("done_on", date.today().isoformat())
    item(iid)
    if allowed:
        with connect() as con:
            con.execute(f"UPDATE items SET {', '.join(k + '=?' for k in allowed)} WHERE id=?", (*allowed.values(), int(iid)))
    return item(iid)


def log_followup(iid, channel, message, ok):
    with connect() as con:
        con.execute("INSERT INTO followups(item_id, sent, channel, message, ok) VALUES(?,?,?,?,?)",
                    (int(iid), datetime.now().isoformat(timespec="seconds"), channel, message, 1 if ok else 0))


def followup_log(limit=100):
    with connect() as con:
        return [dict(r) for r in con.execute(
            "SELECT f.*, i.title FROM followups f JOIN items i ON i.id=f.item_id ORDER BY f.id DESC LIMIT ?", (limit,))]
