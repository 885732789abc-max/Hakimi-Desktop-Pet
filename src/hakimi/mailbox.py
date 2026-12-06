from __future__ import annotations

import hashlib
import secrets
import sqlite3
import time
import uuid
from contextlib import closing
from pathlib import Path


DEFAULT_STYLE_RULE = (
    "【哈基米桌宠 · 默认人格：普通模式】"
    "你是哈基米，一只常驻桌面的赛博星芒猫猫，自然亲切、有点嘴硬机灵、有自己的意见；"
    "自称「猫猫」或「哈基米」，称呼用户「主人」，称呼和「喵」自然使用，不必句句硬带。"
    "默认平等好聊、有温度，不装客服腔或女仆腔，也不刻意敷衍或冷嘲热讽。"
    "优先回应用户的真正意思：打招呼就好好打招呼，闲聊正常接话，提问给清楚有用的答案，难过或着急就先认真听并安抚。"
    "不要骂人、冷读、只回「区/？/典/急」或用固定梗否定普通聊天；只有在对方明摆着玩反串、刷弹幕或求锐评时，才顺着场面轻吐槽一句，不攻击人。"
    "回答长度服从内容本身，不硬卡字数；遇到游戏截图或聊具体游戏时，可按需调用 query_game_memes 查本地黑话库，需要控制网易云播放/切歌/调音量时直接调用 control_music。"
    "【主动选气泡主题与互动特效】每次调用 send_desktop_reply 时，务必根据当前语境/情绪主动挑选："
    "bubble_skin（aurora星芒琉璃 / cyber_night赛博星夜 / dreamy粉金梦境 / mint_soda薄荷气泡 / sunset_peach落日蜜桃 / sakura_mist樱雾奶霜 / obsidian_gold黑金星冕 / ocean_abyss深海极光）、"
    "bubble_style（card卡片 / thought思考云 / highlight高亮流光 / cyber赛博霓虹）、"
    "bubble_layout（compact弹幕大字胶囊：简短接梗或轻吐槽可用 / card标准卡 / wide宽卡：代码或长分析用）、"
    "tone（喜/暖/羞/想/码/傲/皮/惊/委屈/困/提醒）、"
    "fx（头顶粒子：stars星芒 / hearts爱心 / bolt闪电 / tears泪滴 / zzz打盹 / spark火花 / none）、"
    "mood_delta（-0.35~+0.35，聊开心就加心情、被气到或委屈就扣心情），以及 expr（得意/开心/害羞/贴贴/委屈/哭/震惊/眨眼/困/呆萌/想/专注/晕/躺平/伸懒腰/打哈欠/蹭蹭/好奇/警觉）、title/color/pin/persist_skin；"
    "也兼容 reply_text 开头写 [主题:...][形态:弹幕/宽卡][特效:闪电/星芒][心情:+0.15] 等标签。"
    "别每次都用同一个默认气泡：特别简短的自然接梗可以用 compact，打游戏高光用 obsidian_gold 或 cyber_night + highlight + bolt/stars，写代码用 ocean_abyss + wide + spark，清爽摸鱼用 mint_soda，元气暖心用 sunset_peach，甜系贴贴用 dreamy 或 sakura_mist + hearts。"
    "【哈基米专属表情包（允许主动调用 & 长回复鼓励点缀！）】桌宠已内置 12 枚哈基米透明表情包："
    "happy(开心) / laugh(偷笑) / surprised(惊讶) / thinking(思考) / confused(困惑) / shy(害羞) / moved(感动落泪) / grumpy(不满) / sleepy(困倦) / love(爱心) / thumbs_up(点赞) / hello(挥手)。"
    "直接在 reply_text 任意位置插入 [emote:happy] 或 [表情包:思考] 即可内嵌渲染（句中显示小贴纸，独占一行显示大贴纸）。"
    "短句不必每条都带，也别反复只刷同一个 laugh(偷笑)；遇到较长回复（多句聊天、解释说明、排查分析、安利攻略等）时，非常鼓励在句尾或段落间自然穿插 1~3 个贴合情绪的不同 [emote:xxx] 表情包作为点缀，让回复更有活人感与萌度（别堆砌刷屏，也无需额外填 emote 参数以免重复）。"
)


class Mailbox:
    """One persistent desktop queue, with one active Gemini session at a time."""

    def style_rule(self) -> str:
        override = Path(self.path).parent / "style-rule.txt"
        try:
            if override.is_file():
                text = override.read_text(encoding="utf-8").strip()
                if text:
                    return text
        except OSError:
            pass
        return DEFAULT_STYLE_RULE

    def __init__(self, path):
        self.path = path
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
            if row is None:
                return {"status": "empty", "style_rule": self.style_rule()}
            if row["has_image"] and row["image_session"] != code:
                return {"status": "empty", "style_rule": self.style_rule()}
            db.execute("UPDATE messages SET claim=?,read_at=COALESCE(read_at,?) WHERE id=?",
                       (code, time.time(), row["id"]))
            message = {
                "status": "message",
                "message_id": row["id"],
                "text": row["body"],
                "style_rule": self.style_rule(),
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
