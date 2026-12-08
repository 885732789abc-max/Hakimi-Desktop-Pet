from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path

from .personas import DEFAULT_PERSONA, compose_style_rule, get_persona
from .special_modes import DEFAULT_SPECIAL_MODE, get_special_mode


DEFAULT_STYLE_RULE = compose_style_rule(DEFAULT_PERSONA)


class Mailbox:
    """One persistent desktop queue, with one active Gemini session at a time."""

    def current_persona(self):
        key = None
        if callable(self._get_persona):
            try:
                key = self._get_persona()
            except Exception:
                key = None
        return get_persona(key)

    def current_special_mode(self):
        key = None
        if callable(self._get_special_mode):
            try:
                key = self._get_special_mode()
            except Exception:
                key = None
        return get_special_mode(key)

    def style_rule(self) -> str:
        persona = self.current_persona()
        extra_path = Path(self.path).parent / "style-rule-extra.txt"
        return compose_style_rule(persona.key, extra_path=extra_path).strip()

    def __init__(self, path, *, get_persona=None, get_special_mode=None):
        self.path = path
        self._get_persona = get_persona
        self._get_special_mode = get_special_mode
        with closing(self.connect()) as db, db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS messages (
                    seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
                    body TEXT NOT NULL, created REAL NOT NULL,
                    claim TEXT, reply TEXT, answered REAL,
                    image BLOB, image_digest TEXT, read_at REAL, image_session TEXT,
                    backend TEXT NOT NULL DEFAULT 'gemini_mcp'
                );
                CREATE TABLE IF NOT EXISTS session (
                    slot INTEGER PRIMARY KEY CHECK (slot=1),
                    code TEXT NOT NULL, started REAL NOT NULL,
                    seen REAL, chat TEXT
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
            for name, kind in (("image", "BLOB"), ("image_digest", "TEXT"), ("read_at", "REAL"),
                               ("image_session", "TEXT")):
                if name not in columns:
                    db.execute(f"ALTER TABLE messages ADD COLUMN {name} {kind}")

            if "backend" not in columns:
                db.execute("ALTER TABLE messages ADD COLUMN backend TEXT NOT NULL DEFAULT 'gemini_mcp'")
                # Old builds did not record which backend owned a turn. Never replay an
                # unclaimed private API prompt or screenshot to a browser after upgrade.
                db.execute("""UPDATE messages SET answered=?, reply=?, image=NULL
                              WHERE answered IS NULL AND claim IS NULL AND image_session IS NULL""",
                           (time.time(), "[提醒]升级前的未完成消息无法确认原连接，请按需重新发送。"))
            db.execute("""CREATE INDEX IF NOT EXISTS ix_messages_pending_backend
                          ON messages(backend, seq) WHERE answered IS NULL""")

    def recover_interrupted_api(self):
        """Called by the single-instance desktop app before starting its first worker."""
        with closing(self.connect()) as db, db:
            cur = db.execute("""UPDATE messages SET answered=?, reply=?, image=NULL
                                WHERE backend='api' AND answered IS NULL""",
                             (time.time(), "[提醒]上次运行时 API 请求中断，未自动重发。"))
            return cur.rowcount

    def connect(self):
        db = sqlite3.connect(self.path, timeout=4)
        db.row_factory = sqlite3.Row
        return db

    def rotate(self):
        code = secrets.token_hex(16)
        with closing(self.connect()) as db, db:
            db.execute("REPLACE INTO session(slot, code, started) VALUES(1, ?, ?)", (code, time.time()))
        return code

    def status(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM session WHERE slot=1").fetchone()
            return dict(row) if row else {}

    def bind(self, code, chat):
        with closing(self.connect()) as db, db:
            return db.execute("UPDATE session SET chat=? WHERE code=?", (chat, code)).rowcount == 1

    def enqueue(self, text, request_id=None, *, image=None, backend="gemini_mcp"):
        if backend not in ("api", "gemini_mcp"):
            raise ValueError("Unknown message backend")
        request_id = request_id or uuid.uuid4().hex
        digest = hashlib.sha256(image).hexdigest() if image else None
        with closing(self.connect()) as db, db:
            db.execute("INSERT OR IGNORE INTO messages(id, body, created, image, image_digest, backend) VALUES(?,?,?,?,?,?)",
                       (request_id, text, time.time(), image if backend == "gemini_mcp" else None, digest, backend))
            row = db.execute("SELECT id, body, image_digest, backend FROM messages WHERE id=?", (request_id,)).fetchone()
            if row["body"] != text or row["image_digest"] != digest or row["backend"] != backend:
                raise ValueError("The message ID is already assigned to different content")
            return row["id"]

    def pending(self, backend="gemini_mcp"):
        with closing(self.connect()) as db:
            row = db.execute("SELECT id FROM messages WHERE backend=? AND answered IS NULL ORDER BY seq LIMIT 1",
                             (backend,)).fetchone()
            return row["id"] if row else None

    def expire_stale_auto(self, max_age=90.0):
        cutoff = time.time() - max_age
        with closing(self.connect()) as db, db:
            cur = db.execute(
                """
                UPDATE messages
                   SET answered=?, image=NULL, image_session=NULL
                 WHERE backend='gemini_mcp' AND answered IS NULL
                   AND body LIKE '【自动读屏】%'
                   AND created < ?
                """,
                (time.time(), cutoff),
            )
            return cur.rowcount

    def drop_pending_auto(self, min_age=15.0):
        cutoff = time.time() - min_age
        with closing(self.connect()) as db, db:
            cur = db.execute(
                """
                UPDATE messages
                   SET answered=?, image=NULL, image_session=NULL
                 WHERE backend='gemini_mcp' AND answered IS NULL
                   AND body LIKE '【自动读屏】%'
                   AND created < ?
                """,
                (time.time(), cutoff),
            )
            return cur.rowcount

    def history(self):
        with closing(self.connect()) as db:
            return [dict(row) for row in reversed(db.execute(
                "SELECT id,body,reply FROM messages ORDER BY seq DESC LIMIT 40").fetchall())]

    def pending_image(self, request_id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT image FROM messages WHERE id=? AND backend='gemini_mcp' AND answered IS NULL", (request_id,)).fetchone()
            return row["image"] if row else None

    def prepare_image(self, code, request_id):
        with closing(self.connect()) as db, db:
            return db.execute("""
                UPDATE messages SET image_session=? WHERE id=? AND image IS NOT NULL
                    AND id=(SELECT id FROM messages WHERE backend='gemini_mcp' AND answered IS NULL ORDER BY seq LIMIT 1)
                    AND EXISTS (SELECT 1 FROM session WHERE code=?)
            """, (code, request_id, code)).rowcount == 1

    def _session(self, db, code):
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT code FROM session WHERE slot=1").fetchone()
        if not isinstance(code, str) or row is None or not secrets.compare_digest(row["code"], code):
            raise ValueError("Inactive desktop session")
        db.execute("UPDATE session SET seen=? WHERE slot=1", (time.time(),))

    def receive(self, code):
        with closing(self.connect()) as db, db:
            self._session(db, code)
            row = db.execute("""
                SELECT id,body,image IS NOT NULL AS has_image,image_session
                FROM messages WHERE backend='gemini_mcp' AND answered IS NULL ORDER BY seq LIMIT 1
            """).fetchone()
            persona = self.current_persona()
            special = self.current_special_mode()
            special_meta = {
                "special_mode": special.key,
                "special_mode_name": special.name,
            }
            if special.key != DEFAULT_SPECIAL_MODE and special.skill_prompt:
                special_meta["special_skill_prompt"] = special.skill_prompt
            if row is None:
                return {
                    "status": "empty",
                    "persona_mode": persona.key,
                    "persona_name": persona.name,
                    "style_rule": self.style_rule(),
                    **special_meta,
                }
            if row["has_image"] and row["image_session"] != code:
                return {
                    "status": "empty",
                    "persona_mode": persona.key,
                    "persona_name": persona.name,
                    "style_rule": self.style_rule(),
                    **special_meta,
                }
            db.execute("UPDATE messages SET claim=?,read_at=COALESCE(read_at,?) WHERE id=?",
                       (code, time.time(), row["id"]))
            message = {
                "status": "message",
                "message_id": row["id"],
                "text": row["body"],
                "persona_mode": persona.key,
                "persona_name": persona.name,
                "style_rule": self.style_rule(),
                **special_meta,
            }
            if row["has_image"]:
                message["screenshot"] = True
            return message

    def reply(self, code, request_id, text):
        if not isinstance(request_id, str) or not isinstance(text, str) or not 1 <= len(text.strip()) <= 24000:
            raise ValueError("A message ID and reply text are required")
        with closing(self.connect()) as db, db:
            self._session(db, code)
            row = db.execute("SELECT claim,answered,reply FROM messages WHERE id=? AND backend='gemini_mcp'", (request_id,)).fetchone()
            if row is None or row["claim"] != code:
                raise ValueError("This message was not read by the active session")
            if row["answered"] is not None:
                return {"status": "already_delivered" if row["reply"] is not None else "expired",
                        "message_id": request_id}
            db.execute("UPDATE messages SET reply=?,answered=?,image=NULL,image_session=NULL WHERE id=?",
                       (text, time.time(), request_id))
            return {"status": "delivered"}

    def deliver_direct(self, request_id, text):
        if not isinstance(request_id, str) or not isinstance(text, str) or not text.strip():
            raise ValueError("A message ID and reply text are required")
        with closing(self.connect()) as db, db:
            cur = db.execute(
                """UPDATE messages SET reply=?,answered=?,image=NULL,image_session=NULL
                   WHERE id=? AND backend='api' AND answered IS NULL""",
                (text.strip()[:24000], time.time(), request_id),
            )
            if cur.rowcount == 1:
                return {"status": "delivered"}
            if db.execute("SELECT 1 FROM messages WHERE id=? AND backend='api'", (request_id,)).fetchone():
                return {"status": "already_delivered", "message_id": request_id}
            raise ValueError("Unknown API message ID")
