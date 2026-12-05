from __future__ import annotations

import json
import logging
import os
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from .emotes import EMOTE_KEYS, emote_summary_for_prompt
from .mailbox import Mailbox
from .memes import query_game_memes
from .music import control_music
from .theme import BUBBLE_SKIN_KEYS, build_reply_with_directives, mood_summary, normalize_skin


PORT = 17642
NAME = "Hakimi Desktop"
PROTOCOLS = {"2025-03-26", "2025-06-18", "2025-11-25"}
CODE = {"type": "string", "description": "The 32-character session code supplied by the desktop pet."}
TOOLS = [
    {
        "name": "read_desktop_message",
        "description": "Read the first unanswered message in the paired Hakimi desktop pet chat. Empty means the desktop mailbox is ready and has no new message.",
        "inputSchema": {
            "type": "object", "properties": {"session_code": CODE},
            "required": ["session_code"], "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "send_desktop_reply",
        "description": (
            "Deliver an answer to the paired Hakimi desktop pet chat. Use the ID of a message read by the current session. "
            "Proactively choose fitting bubble appearance parameters (bubble_skin, bubble_style, bubble_layout, tone, expr, fx, title, color, pin) "
            "to match the current emotion, topic, and atmosphere instead of repeating the same default bubble every time. "
            "You may actively use Hakimi emotes by embedding `[emote:<name>]` or `[表情包:<中文名>]` inline inside `reply_text` "
            "(standalone on its own line renders a larger sticker; inline renders a compact sticker). "
            "Do NOT spam the same emote (like `laugh`) on every short reply; in longer replies (explanations, multi-sentence chats, analyses, guides), "
            "you are encouraged to sprinkle 1-3 varied `[emote:...]` tags naturally as visual embellishment."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_code": CODE,
                "message_id": {"type": "string"},
                "reply_text": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": 24000,
                    "description": (
                        "Reply Markdown text. Supports inline Hakimi emote tags `[emote:<key>]` or `[表情包:<中文名>]` "
                        f"({emote_summary_for_prompt()}). Encouraged to sprinkle 1-3 emotes naturally in longer replies as embellishment."
                    ),
                },
                "bubble_skin": {
                    "type": "string",
                    "enum": list(BUBBLE_SKIN_KEYS),
                    "description": (
                        "Bubble theme skin for this reply: "
                        "aurora (星芒琉璃·浅色紫粉), cyber_night (赛博星夜·深色紫粉), dreamy (粉金梦境·柔粉香槟), "
                        "mint_soda (薄荷气泡·清透冰青), sunset_peach (落日蜜桃·暖橘晚霞), sakura_mist (樱雾奶霜·樱粉丁香), "
                        "obsidian_gold (黑金星冕·曜石鎏金深色), ocean_abyss (深海极光·靛蓝霓虹深色)."
                    ),
                },
                "bubble_style": {
                    "type": "string",
                    "enum": ["card", "thought", "highlight", "cyber"],
                    "description": "Bubble visual style: card (标准卡片), thought (思考云泡泡), highlight (星芒高亮流光条), cyber (赛博霓虹深色).",
                },
                "bubble_layout": {
                    "type": "string",
                    "enum": ["compact", "card", "wide"],
                    "description": "Bubble layout & size: compact (1~15字短句/弹幕紧致大字居中胶囊), card (标准卡片), wide (代码/长分析宽卡).",
                },
                "tone": {
                    "type": "string",
                    "enum": ["喜", "暖", "羞", "想", "码", "傲", "皮", "惊", "委屈", "困", "提醒"],
                    "description": "Emotion color theme for the bubble.",
                },
                "expr": {
                    "type": "string",
                    "description": "Pet expression/motion (e.g. 得意, 开心, 害羞, 贴贴, 委屈, 哭, 震惊, 眨眼, 困, 呆萌, 想, 专注, 晕, 躺平, 伸懒腰, 打哈欠, 蹭蹭, 好奇, 警觉).",
                },
                "fx": {
                    "type": "string",
                    "enum": ["stars", "hearts", "bolt", "tears", "zzz", "spark", "none"],
                    "description": "Overhead particle burst above the pet: stars (星芒), hearts (爱心), bolt (吐槽闪电), tears (委屈泪滴), zzz (摸鱼打盹), spark (赛博灵感火花), none (静默).",
                },
                "emote": {
                    "type": "string",
                    "enum": list(EMOTE_KEYS),
                    "description": (
                        "Optional fallback emote appended inline ONLY if reply_text has no `[emote:<key>]` tags: "
                        f"{emote_summary_for_prompt()}. "
                        "Leave unset by default — prefer embedding `[emote:<key>]` directly inside `reply_text` (especially 1-3 varied emotes in longer replies), and do NOT pass this on every short reply."
                    ),
                },
                "mood_delta": {
                    "type": "number",
                    "minimum": -0.35,
                    "maximum": 0.35,
                    "description": "Optional mood shift (-0.35 to +0.35) reflecting how this chat affects the pet's persistent mood.",
                },
                "title": {
                    "type": "string",
                    "maxLength": 18,
                    "description": "Optional short custom badge title on the bubble (up to 18 chars).",
                },
                "color": {
                    "type": "string",
                    "pattern": "^#[0-9a-fA-F]{6}$",
                    "description": "Optional custom #RRGGBB accent color overriding the tone palette.",
                },
                "pin": {
                    "type": "boolean",
                    "description": "Keep the bubble pinned on screen until manually closed.",
                },
                "persist_skin": {
                    "type": "boolean",
                    "description": "When true with bubble_skin, also switch the desktop pet's global default bubble skin.",
                },
            },
            "required": ["session_code", "message_id", "reply_text"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "query_game_memes",
        "description": "Query the local per-game Chinese danmu formula and slang library on demand. Omit game (or pass 'list') to list supported games; pass a game name/alias (e.g. '杀戮尖塔', '老头环', 'LOL') and optional scene keyword to fetch its formulas and slang.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "game": {"type": "string", "description": "Game name or Chinese alias (e.g. '爬塔', '以撒', '老头环', 'LOL'). Omit to list all available games."},
                "scene": {"type": "string", "description": "Optional scene keyword to filter formulas (e.g. '选牌', '残血', '卡手', '抽卡', '贪刀')."},
            },
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False},
    },
    {
        "name": "control_music",
        "description": (
            "Control local NetEase Cloud Music safely on master's PC: inspect status/queue, search songs or playlists, "
            "search and immediately play a song or playlist (e.g. play '雨爱' when spotting master at low HP or matching the vibe), "
            "toggle play/pause, skip next/prev, or adjust NetEase Cloud Music's independent volume (0-100) and mute state."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["status", "search", "play_song", "play_playlist", "play_pause", "next", "prev", "set_volume", "mute", "unmute", "toggle_mute"],
                    "description": "Music action to perform.",
                },
                "query": {"type": "string", "description": "Song, artist, or playlist name for search / play_song / play_playlist (e.g. '雨爱 杨丞琳')."},
                "target_id": {"type": "string", "description": "Optional exact NetEase Cloud Music song or playlist ID."},
                "volume": {"type": "integer", "minimum": 0, "maximum": 100, "description": "Target NetEase Cloud Music volume percentage (0-100) for set_volume."},
                "kind": {"type": "string", "enum": ["song", "playlist"], "description": "Search type for action='search' (default 'song')."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "description": "Max search results (default 5)."},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": False, "openWorldHint": True},
    },
]


def result_content(value, error=False):
    return {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False, separators=(",", ":"))}],
            "isError": error}


def respond(request, mailbox, *, on_skin_change=None, on_mood_delta=None, get_skin=None, get_mood=None):
    if not isinstance(request, dict) or request.get("jsonrpc") != "2.0":
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if "id" not in request:
        return None
    envelope = {"jsonrpc": "2.0", "id": request["id"]}
    method = request.get("method")
    params = request.get("params", {})
    if not isinstance(params, dict):
        return dict(envelope, error={"code": -32602, "message": "Invalid params"})
    if method == "initialize":
        version = params.get("protocolVersion")
        result = {
            "protocolVersion": version if isinstance(version, str) and version in PROTOCOLS else "2025-11-25",
            "capabilities": {"tools": {}}, "serverInfo": {"name": NAME, "version": "1.0.0"},
        }
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "ping":
        result = {}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments", {})
        if not isinstance(args, dict):
            return dict(envelope, error={"code": -32602, "message": "Invalid arguments"})
        try:
            if name == "read_desktop_message":
                value = mailbox.receive(args.get("session_code"))
                if callable(get_skin):
                    current_skin = normalize_skin(get_skin())
                    if current_skin:
                        value["current_bubble_skin"] = current_skin
                if callable(get_mood):
                    try:
                        mood_val, touch_count = get_mood()
                        label, _ = mood_summary(float(mood_val), int(touch_count))
                        value["current_mood"] = label
                    except Exception:
                        pass
            elif name == "send_desktop_reply":
                raw_reply = args.get("reply_text")
                if not isinstance(raw_reply, str) or not raw_reply.strip():
                    raise ValueError("A message ID and reply text are required")
                formatted_reply, bubble_meta = build_reply_with_directives(
                    raw_reply,
                    tone=args.get("tone"),
                    bubble_skin=args.get("bubble_skin"),
                    bubble_style=args.get("bubble_style"),
                    bubble_layout=args.get("bubble_layout"),
                    expr=args.get("expr"),
                    fx=args.get("fx"),
                    emote=args.get("emote"),
                    mood_delta=args.get("mood_delta"),
                    title=args.get("title"),
                    color=args.get("color"),
                    pin=bool(args.get("pin", False)),
                )
                value = mailbox.reply(args.get("session_code"), args.get("message_id"), formatted_reply)
                value["bubble"] = bubble_meta
                if value["status"] == "delivered" and args.get("persist_skin") is True and callable(on_skin_change):
                    target_skin = normalize_skin(args.get("bubble_skin"))
                    if target_skin:
                        on_skin_change(target_skin)
                        value["persisted_skin"] = target_skin
                if value["status"] == "delivered" and callable(on_mood_delta) and abs(bubble_meta.get("mood_delta", 0.0)) >= 1e-4:
                    on_mood_delta(float(bubble_meta["mood_delta"]))
            elif name == "query_game_memes":
                value = query_game_memes(args.get("game"), args.get("scene"))
            elif name == "control_music":
                value = control_music(
                    args.get("action"),
                    query=args.get("query"),
                    target_id=args.get("target_id"),
                    volume=args.get("volume"),
                    kind=args.get("kind") or "song",
                    limit=args.get("limit") or 5,
                )
            else:
                return dict(envelope, error={"code": -32602, "message": "Unknown tool"})
            result = result_content(value)
            logging.info("Gemini MCP %s %s; chars=%d; screenshot=%s",
                         name, value["status"], len(value.get("text", args.get("reply_text") or "")),
                         bool(value.get("screenshot")))
        except (ValueError, TypeError, UnicodeError) as exc:
            result = result_content({"status": "error", "message": str(exc)}, True)
    else:
        return dict(envelope, error={"code": -32601, "message": "Method not found"})
    return dict(envelope, result=result)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    if os.name == "nt":
        allow_reuse_address = False

        def server_bind(self):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

    def __init__(self, mailbox, *, port=PORT, on_skin_change=None, on_mood_delta=None, get_skin=None, get_mood=None):
        self.mailbox = mailbox
        self.on_skin_change = on_skin_change
        self.on_mood_delta = on_mood_delta
        self.get_skin = get_skin
        self.get_mood = get_mood
        self.slots = threading.BoundedSemaphore(12)
        super().__init__(("127.0.0.1", port), Handler)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(8)
        super().setup()

    def log_message(self, *args):
        pass

    def reply(self, status, value=None):
        data = json.dumps(value, ensure_ascii=False).encode("utf-8") if value is not None else b""
        self.send_response(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        if data:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.end_headers()
        if data:
            self.wfile.write(data)

    def do_GET(self):
        path = urlsplit(self.path).path
        self.reply(405 if path == "/hakimi-mcp" else 404)

    def do_POST(self):
        url = urlsplit(self.path)
        if url.path != "/hakimi-mcp" or url.query:
            self.reply(404)
            return
        origin = self.headers.get("Origin")
        if origin and origin != "https://gemini.google.com":
            self.reply(403)
            return
        if not self.server.slots.acquire(blocking=False):
            self.reply(429)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 4 * 1024 * 1024:
                self.reply(413)
                return
            request = json.loads(self.rfile.read(length))
            response = respond(
                request,
                self.server.mailbox,
                on_skin_change=self.server.on_skin_change,
                on_mood_delta=self.server.on_mood_delta,
                get_skin=self.server.get_skin,
                get_mood=self.server.get_mood,
            )
            self.reply(202 if response is None else 200, response)
        except (ValueError, UnicodeError):
            self.reply(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
        except (OSError, TimeoutError):
            return
        except Exception:
            logging.exception("Gemini MCP request failed")
            self.reply(500, {"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": "Internal error"}})
        finally:
            self.server.slots.release()


if __name__ == "__main__":
    from .config import DATA, setup_logging

    setup_logging()
    with Server(Mailbox(DATA / "mailbox.sqlite3")) as server:
        server.serve_forever()
