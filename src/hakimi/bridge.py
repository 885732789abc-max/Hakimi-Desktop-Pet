from __future__ import annotations

import logging
import sqlite3
import threading
import time
import webbrowser
from enum import Enum

from PySide6.QtCore import QObject, QTimer, Signal

from .config import DATA, atomic_json
from .host import Host
from .ingress import DEFAULT_MCP_PORT
from .llm_client import LLMClient
from .mailbox import Mailbox
from .mcp import Server
from .personas import sync_style_rule_file
from .special_modes import sync_special_mode_file
from .theme import parse_reply_directives


class ChatState(str, Enum):
    DISCONNECTED = "未连接"
    IDLE = "待机"
    SENDING = "发送中"
    GENERATING = "生成中"
    COMPLETED = "已完成"
    FAILED = "失败"


class DesktopConversationBridge(QObject):
    state_changed = Signal(str, str)
    history = Signal(list)
    skin_change_requested = Signal(str)
    mood_delta_requested = Signal(float)

    def __init__(self, config, *, on_stage_action=None):
        super().__init__()
        self.config = config
        self.stage_handler = on_stage_action

        def _cfg_get(key: str, default=None):
            try:
                return self.config[key]
            except (KeyError, TypeError):
                return default

        self.mailbox = Mailbox(
            DATA / "mailbox.sqlite3",
            get_persona=lambda: _cfg_get("persona_mode", "normal"),
            get_special_mode=lambda: _cfg_get("special_mode", "none"),
        )
        sync_style_rule_file(DATA / "style-rule.txt", _cfg_get("persona_mode", "normal"))
        sync_special_mode_file(DATA / "special-mode.txt", _cfg_get("special_mode", "none"))
        self._stage_cb = lambda action, payload: (
            self.stage_handler(action, payload)
            if callable(self.stage_handler)
            else {"status": "unavailable"}
        )
        self.llm = LLMClient(
            config,
            self.mailbox.style_rule,
            special_mode_getter=self.mailbox.current_special_mode,
            on_stage_action=self._stage_cb,
        )
        self.server = None
        self.host = None
        self.ready = False
        self.pending = None
        self.state = ChatState.DISCONNECTED
        self.detail = "正在初始化哈基米连接。"
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.snapshot = None
        self._api_busy = False
        self._api_lock = threading.Lock()
        self._active_mode = None
        self._active_port = None

    def _mode(self) -> str:
        return "gemini_mcp" if self.config["backend_mode"] == "gemini_mcp" else "api"

    @property
    def mode(self) -> str:
        """Configured conversation mode for the desktop UI."""
        return self._mode()

    def _start_mcp_stack(self):
        port = int(self.config["mcp_port"] or DEFAULT_MCP_PORT)
        get_skin = lambda: self.config["bubble_skin"]
        get_mood = lambda: (self.config["mood"], self.config["touch_count"])
        try:
            self.server = Server(
                self.mailbox,
                port=port,
                on_skin_change=self.skin_change_requested.emit,
                on_mood_delta=self.mood_delta_requested.emit,
                on_stage_action=self._stage_cb,
                get_skin=get_skin,
                get_mood=get_mood,
            )
            threading.Thread(target=self.server.serve_forever, name="hakimi-mcp-pet", daemon=True).start()
            self._active_port = port
        except OSError:
            logging.exception("Could not bind local MCP server on port %s", port)
            self.server = None
        try:
            self.host = Host(self.mailbox, config=self.config)
            self.host.start()
        except Exception:
            logging.exception("Could not start Gemini MCP browser host")
            self.host = None

    def _stop_mcp_stack(self):
        if self.host:
            try:
                self.host.stop()
            except Exception:
                logging.debug("Host stop error", exc_info=True)
            self.host = None
        if self.server:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                logging.debug("MCP server stop error", exc_info=True)
            self.server = None
        self._active_port = None

    def start(self):
        self.mailbox.recover_interrupted_api()
        self._active_mode = self._mode()
        if self._active_mode == "gemini_mcp":
            self._start_mcp_stack()
        self.timer.start(1000)
        self.poll()

    def reload_backend(self):
        target_mode = self._mode()
        target_port = int(self.config["mcp_port"] or DEFAULT_MCP_PORT)
        if target_mode != self._active_mode or (target_mode == "gemini_mcp" and target_port != self._active_port):
            self._stop_mcp_stack()
            self._active_mode = target_mode
            if target_mode == "gemini_mcp":
                self._start_mcp_stack()
        self.poll()

    def stop(self):
        self.timer.stop()
        self._stop_mcp_stack()

    def open_conversation(self):
        if self._mode() == "gemini_mcp" and self.host:
            return self.host.open()
        return webbrowser.open("https://gemini.google.com/app")

    def hide_conversation(self):
        return self.host.hide_window() if self.host else False

    def open_connector(self):
        if self._mode() == "gemini_mcp" and self.host:
            return self.host.open(settings=True)
        return webbrowser.open("https://gemini.google.com/customize/connectors")

    def new_chat(self):
        if self._mode() == "api":
            self.llm.reset()
            return
        if self.host:
            self.host.new_chat()

    def send(self, text, *, image=None):
        text = text.strip()
        if not text or len(text) > 20000 or (image and len(image) > 2400000):
            return False
        if self._mode() == "api":
            return self._send_api(text, image=image)
        try:
            self.mailbox.enqueue(text, image=image)
        except (OSError, ValueError, sqlite3.Error):
            logging.exception("Hakimi message could not be queued")
            return False
        return True

    def _send_api(self, text: str, *, image: bytes | None = None) -> bool:
        with self._api_lock:
            if self._api_busy:
                return False
            self._api_busy = True
        try:
            req_id = self.mailbox.enqueue(text, image=image, backend="api")
        except (OSError, ValueError, sqlite3.Error):
            with self._api_lock:
                self._api_busy = False
            logging.exception("Hakimi API message could not be queued")
            return False

        def worker():
            try:
                reply = self.llm.chat(text, image=image)
            except Exception as exc:
                logging.exception("Hakimi API request failed")
                reply = f"[委屈][形态:card]API 请求翻车啦喵：{exc}"
            try:
                delivery = self.mailbox.deliver_direct(req_id, reply)
                if delivery["status"] == "delivered":
                    mood_delta = parse_reply_directives(reply)["mood_delta"]
                    if abs(mood_delta) >= 1e-4:
                        self.mood_delta_requested.emit(float(mood_delta))
            except Exception:
                logging.exception("Could not finish API reply")
            finally:
                with self._api_lock:
                    self._api_busy = False

        threading.Thread(target=worker, name="hakimi-api-chat", daemon=True).start()
        return True

    def pending_message(self):
        return self.mailbox.pending(self._mode())

    def poll(self):
        try:
            if self._mode() == "gemini_mcp":
                if self.host:
                    self.host.poll()
                    self.ready = self.host.ready
                else:
                    self.ready = False
            else:
                ok, _detail = self.llm.is_configured()
                self.ready = ok
            self.pending = self.pending_message()
            rows = self.mailbox.history()
            if rows != self.snapshot:
                self.snapshot = rows
                messages = []
                for row in rows:
                    messages.append({"id": row["id"], "role": "user", "text": row["body"]})
                    if row["reply"]:
                        messages.append({"id": f'{row["id"]}:reply', "role": "assistant", "text": row["reply"]})
                self.history.emit(messages)
            state, detail = self.status()
        except Exception:
            logging.exception("Hakimi bridge heartbeat failed")
            state, detail = ChatState.FAILED, "连接暂时中断，正在重试。"
        if (state, detail) != (self.state, self.detail):
            self.state, self.detail = state, detail
            self.state_changed.emit(state.value, detail)
            atomic_json(DATA / "chat-status.json", {
                "state": state.value, "detail": detail, "ready": self.ready,
                "mode": self._mode(), "pending": bool(self.pending), "updated": time.time(),
            })

    def status(self):
        if self._mode() == "api":
            ok, detail = self.llm.is_configured()
            if not ok:
                return ChatState.DISCONNECTED, detail
            if self._api_busy:
                return ChatState.GENERATING, "哈基米正在思考回复喵…"
            return ChatState.IDLE, detail
        if not self.host:
            return ChatState.DISCONNECTED, "MCP 浏览器桥未启动，请在设置中检查配置。"
        if self.host.blocked or not self.ready:
            return ChatState.DISCONNECTED, self.host.detail
        if self.pending:
            return ChatState.GENERATING, "哈基米正在回复。"
        return ChatState.IDLE, self.host.detail
