from __future__ import annotations

import base64
import ctypes
import hashlib
import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .config import DATA, ROOT
from .mcp import Handler, Server


HWND_FILE = DATA / "hidden-window.txt"
WINDOW_MARK = "HakimiCompanion.ManagedWindow.2"
HOME_URL = "https://gemini.google.com/app"
CHAT_LINK = re.compile(r"https://gemini\.google\.com/(?:u/\d+/)?app/[a-zA-Z0-9_-]{6,80}")
CONTROL_PORT = 17643
INIT_TIMEOUT = 100
REPLY_TIMEOUT = 240
ACTIVE_REPLY_TIMEOUT = 1200
BROWSER_HEARTBEAT_TIMEOUT = 100
BROWSER_START_GRACE = 30
MAX_DELIVERY_ATTEMPTS = 2


def _find_chromium_browser(custom_path: str = "") -> Path | None:
    if custom_path:
        p = Path(custom_path.strip().strip('"'))
        if p.is_file():
            return p
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Microsoft/Edge/Application/msedge.exe",
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    for name in ("chrome", "google-chrome", "chromium", "chromium-browser", "msedge"):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def _same_chat(left, right):
    return bool(CHAT_LINK.fullmatch(left) and CHAT_LINK.fullmatch(right)
                and left.rsplit("/", 1)[-1] == right.rsplit("/", 1)[-1])


def _find_window_for_pid(pid: int) -> int:
    if sys.platform != "win32" or not pid:
        return 0
    user32 = ctypes.windll.user32
    found = []
    WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _enum_cb(hwnd, _lparam):
        proc_id = ctypes.c_ulong(0)
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(proc_id))
        if proc_id.value != pid:
            return True
        cls_buf = ctypes.create_unicode_buffer(128)
        user32.GetClassNameW(ctypes.c_void_p(hwnd), cls_buf, 128)
        if cls_buf.value.startswith("Chrome_WidgetWin"):
            title_len = user32.GetWindowTextLengthW(ctypes.c_void_p(hwnd))
            if title_len > 0:
                found.append(int(hwnd))
                return False
        return True

    try:
        user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
    except Exception:
        return 0
    if found:
        hwnd = found[0]
        try:
            set_prop = user32.SetPropW
            set_prop.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p]
            set_prop(ctypes.c_void_p(hwnd), WINDOW_MARK, ctypes.c_void_p(1))
            HWND_FILE.write_text(str(hwnd), encoding="utf-8")
        except OSError:
            pass
        return hwnd
    return 0


def _read_hidden_hwnd(pid: int = 0) -> int:
    try:
        raw = HWND_FILE.read_text(encoding="utf-8").strip()
        hwnd = int(raw)
        if hwnd and sys.platform == "win32":
            user32 = ctypes.windll.user32
            if user32.IsWindow(ctypes.c_void_p(hwnd)):
                owner = ctypes.c_ulong(0)
                user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(owner))
                if pid and owner.value != pid:
                    return _find_window_for_pid(pid)
                get_prop = user32.GetPropW
                get_prop.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
                get_prop.restype = ctypes.c_void_p
                if get_prop(ctypes.c_void_p(hwnd), WINDOW_MARK) == 1:
                    return hwnd
    except (OSError, ValueError):
        pass
    return _find_window_for_pid(pid) if pid else 0


def _set_hidden_window_visible(visible: bool, pid: int = 0) -> bool:
    if sys.platform != "win32":
        return False
    hwnd = _read_hidden_hwnd(pid)
    if not hwnd:
        return False
    user32 = ctypes.windll.user32
    GWL_EXSTYLE = -20
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_NOACTIVATE = 0x08000000
    SWP_NOZORDER = 0x0004
    SWP_NOACTIVATE = 0x0010
    SWP_FRAMECHANGED = 0x0020
    SWP_SHOWWINDOW = 0x0040
    SWP_ASYNCWINDOWPOS = 0x4000
    SW_RESTORE = 9
    h = ctypes.c_void_p(hwnd)
    get_ex = user32.GetWindowLongPtrW
    get_ex.restype = ctypes.c_ssize_t
    get_ex.argtypes = [ctypes.c_void_p, ctypes.c_int]
    set_ex = user32.SetWindowLongPtrW
    set_ex.restype = ctypes.c_ssize_t
    set_ex.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    ex = get_ex(h, GWL_EXSTYLE)
    if visible:
        new_ex = (ex & ~(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)) | WS_EX_APPWINDOW
        set_ex(h, GWL_EXSTYLE, new_ex)
        user32.ShowWindowAsync(h, SW_RESTORE)
        user32.SetWindowPos(h, ctypes.c_void_p(0), 140, 60, 1240, 820,
                            SWP_NOZORDER | SWP_FRAMECHANGED | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS)
        user32.SetForegroundWindow(h)
    else:
        new_ex = (ex & ~WS_EX_APPWINDOW) | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE
        set_ex(h, GWL_EXSTYLE, new_ex)
        if user32.IsIconic(h):
            user32.ShowWindowAsync(h, SW_RESTORE)
        user32.SetWindowPos(h, ctypes.c_void_p(0), -32000, -32000, 1024, 720,
                            SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
                            | SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS)
    return True


def _close_hidden_window(pid: int = 0):
    if sys.platform != "win32":
        return
    hwnd = _read_hidden_hwnd(pid)
    if hwnd:
        ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0010, 0, 0)
    try:
        HWND_FILE.unlink(missing_ok=True)
    except OSError:
        pass


class ControlServer(Server):
    def __init__(self, host):
        from http.server import ThreadingHTTPServer

        self.host = host
        ThreadingHTTPServer.__init__(self, ("127.0.0.1", CONTROL_PORT), ControlHandler)


class ControlHandler(Handler):
    def do_GET(self):
        self.reply(404)

    def do_POST(self):
        import json

        if self.path != "/session":
            self.reply(404)
            return
        host = self.server.host
        key = self.headers.get("X-Hakimi-Session", "")
        pet_key = secrets.compare_digest(key, host.browser_key)
        if not pet_key and not (host.workbench and host.workbench.matches_key(key)):
            self.reply(403)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= 3000:
                self.reply(413)
                return
            request = json.loads(self.rfile.read(length))
            if not isinstance(request, dict):
                self.reply(400)
                return
            if pet_key:
                response = host.browser_status(request, key)
            else:
                response = host.workbench.browser_status(key, request)
            if response is None:
                self.reply(403)
            else:
                self.reply(200, response)
        except (ValueError, OSError):
            self.reply(400)


class Host:
    def __init__(self, mailbox, config=None):
        self.mailbox = mailbox
        self.config = config
        self.workbench = None
        self.lock = threading.RLock()
        self.browser_key = secrets.token_urlsafe(24)
        self.browser_tab = None
        self.browser_url = ""
        self.last_browser = 0.0
        self.last_launch = -300.0
        # 每次新开桌宠默认开启全新 Gemini 会话（不死绑上次残留旧会话）
        self.target = ""
        self.mailbox.rotate()
        self.command = None
        self.dispatched = None
        self.blocked = ""
        self.last_attachment_diagnostic = ""
        self.last_mode_diagnostic = ""
        self.ready = False
        self.editor_ready = False
        self.generating = False
        self.retry_after = 0.0
        self.failures = 0
        self.browser_retries = 0
        self.delivery_request = None
        self.delivery_attempts = 0
        self.active = False
        self.launcher = None
        self.show_when_ready = False
        self.parked = False
        self.detail = "正在连接 Gemini 猫猫。"
        self.server = ControlServer(self)

    def start(self):
        self.active = True
        threading.Thread(target=self.server.serve_forever, name="hakimi-browser", daemon=True).start()

    def stop(self):
        self.active = False
        pid = self.launcher.pid if self.launcher and self.launcher.poll() is None else 0
        _close_hidden_window(pid)
        if self.launcher is not None and self.launcher.poll() is None:
            try:
                self.launcher.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                try:
                    self.launcher.terminate()
                except OSError:
                    pass
        self.launcher = None
        self.server.shutdown()
        self.server.server_close()

    def powershell(self, url, *, hidden=False, managed=False):
        ext_dir = ROOT / "browser"
        if not (ext_dir / "manifest.json").is_file():
            raise OSError("哈基米浏览器扩展目录（browser/）缺失")
        custom_exe = self.config["mcp_browser_exe"] if self.config else ""
        browser = _find_chromium_browser(custom_exe)
        if not browser:
            raise OSError("未检测到 Chrome / Edge，请在设置中指定浏览器路径或先使用自接 API 模式")
        profile_dir = DATA / "browser-profile"
        profile_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            str(browser),
            f"--user-data-dir={profile_dir}",
            f"--load-extension={ext_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            f"--app={url}",
        ]
        if hidden:
            cmd.append("--window-position=-32000,-32000")
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _launch_browser(self, *, hidden=True):
        if self.launcher is not None and self.launcher.poll() is None:
            if not hidden:
                if _set_hidden_window_visible(True, pid=self.launcher.pid):
                    self.parked = False
                    self.show_when_ready = False
                else:
                    self.show_when_ready = True
            return True
        # 避免重启后残留旧隐藏浏览器窗口越开越多
        if self.browser_tab is None:
            _close_hidden_window()
        self.last_launch = time.monotonic()
        self.parked = hidden
        self.browser_tab = None
        self.browser_url = ""
        self.ready = False
        self.editor_ready = False
        self.generating = False
        self.blocked = ""
        self.browser_key = secrets.token_urlsafe(24)
        self.command = None
        self.dispatched = None
        self.failures = 0
        self.retry_after = 0.0
        session = self.mailbox.status()
        if not session.get("seen") or not self.target:
            code = session.get("code") or self.mailbox.rotate()
            self._bootstrap(code, reconnect=bool(self.target))
        self.detail = "正在连接原来的哈基米会话。" if self.target else "正在建立哈基米会话。"
        launch_url = f"{self.target or HOME_URL}#hakimi-{self.browser_key}"
        try:
            self.launcher = self.powershell(launch_url, hidden=hidden, managed=True)
            return True
        except OSError as exc:
            self.launcher = None
            logging.exception("Could not start Gemini desktop client")
            msg = str(exc).strip()
            self.detail = msg or "Gemini 猫猫客户端暂时打不开。"
            return False

    def hide_window(self):
        with self.lock:
            pid = self.launcher.pid if self.launcher and self.launcher.poll() is None else 0
            if not _set_hidden_window_visible(False, pid=pid):
                return False
            self.parked = True
            return True

    def open(self, settings=False):
        if settings:
            try:
                self.powershell("https://gemini.google.com/customize/connectors", hidden=False)
                return True
            except OSError:
                logging.exception("Could not open Gemini desktop client")
                return False
        with self.lock:
            pid = self.launcher.pid if self.launcher and self.launcher.poll() is None else 0
            if _set_hidden_window_visible(True, pid=pid):
                self.parked = False
                self.show_when_ready = False
                return True
            if self.launcher is not None and self.launcher.poll() is None:
                self.show_when_ready = True
                return True
            return self._launch_browser(hidden=False)

    def new_chat(self):
        with self.lock:
            self.browser_retries = 0
            self.delivery_attempts = 0
            self.target = ""
            self.ready = False
            self.editor_ready = False
            self.blocked = ""
            self.failures = 0
            self.retry_after = 0.0
            code = self.mailbox.rotate()
            now = time.monotonic()
            # 优先在当前已连接的浏览器标签页内直接切到新会话，不另开新浏览器窗口
            if self.browser_tab is not None and now - self.last_browser < BROWSER_HEARTBEAT_TIMEOUT:
                self.dispatched = None
                self.command = {
                    "id": secrets.token_hex(10), "kind": "new_chat",
                    "code": code, "request": None,
                }
                self.detail = "正在当前窗口开启新的哈基米会话。"
                return
            self._launch_browser(hidden=self.parked or not _read_hidden_hwnd())

    def _bootstrap(self, code, *, reconnect):
        self.dispatched = None
        self.command = {
            "id": secrets.token_hex(10), "kind": "bootstrap",
            "code": code, "request": None, "reconnect": reconnect,
        }

    def browser_status(self, request, key):
        now = time.monotonic()
        tab = request.get("tab")
        if not isinstance(tab, int):
            return {}
        with self.lock:
            if not self.active or not secrets.compare_digest(key, self.browser_key):
                return None
            if self.browser_tab is not None and self.browser_tab != tab and now - self.last_browser < 95:
                return {}
            self.browser_tab, self.last_browser = tab, now
            self.browser_retries = 0
            self.generating = request.get("generating") is True
            self.editor_ready = bool(request.get("editor_ready", True))
            status = request.get("status")
            self.blocked = status if status in ("sign_in", "permission", "connector_missing", "editor_busy",
                                                "outside_chat", "attachment_failed", "task_mode_unavailable",
                                                "neon_unavailable", "send_failed", "page_loading") else ""
            diagnostic = request.get("attachment_status", "")
            if diagnostic and diagnostic != self.last_attachment_diagnostic:
                self.last_attachment_diagnostic = diagnostic
                logging.info("Gemini screenshot browser status: %s", diagnostic)
            mode_diag = request.get("mode_status", "")
            if isinstance(mode_diag, str) and mode_diag and mode_diag != self.last_mode_diagnostic:
                self.last_mode_diagnostic = mode_diag
                logging.info("Gemini mode status: %s", mode_diag)
            url = request.get("url")
            self.browser_url = url if isinstance(url, str) else ""
            if self.command and self.command["kind"] == "new_chat":
                if request.get("new") == self.command["id"] and not CHAT_LINK.fullmatch(self.browser_url):
                    code = self.mailbox.status().get("code") or self.mailbox.rotate()
                    self._bootstrap(code, reconnect=False)
                else:
                    return {"command": self.command, "background": self.parked}
            if not self.target and CHAT_LINK.fullmatch(self.browser_url):
                code = self.mailbox.status().get("code")
                if code and self.mailbox.bind(code, self.browser_url):
                    self.target = self.browser_url
            same_chat = _same_chat(self.target, self.browser_url)
            if self.command and request.get("sent") == self.command["id"] and self.dispatched is None:
                self.dispatched = now
            can_dispatch = ((same_chat or not self.target) and self.editor_ready and not self.blocked
                            and self.dispatched is None and now >= self.retry_after)
            command = self.command if can_dispatch else None
            if "prepared" in request:
                accepted = bool(command and command["kind"] == "wake" and command["id"] == request["prepared"]
                                and same_chat
                                and self.mailbox.prepare_image(command["code"], command["request"]))
                if accepted:
                    logging.info("Gemini screenshot attached in composer; command=%s", command["id"])
                return {"attachment_accepted": accepted}
            if request.get("busy") is True:
                command = None
            if command and command["kind"] == "wake":
                if not same_chat:
                    return {"command": None, "background": self.parked}
                image = self.mailbox.pending_image(command["request"])
                if image:
                    suffix = hashlib.sha256(command["request"].encode()).hexdigest()[:12]
                    command = dict(command, attachment={"name": f"desktop-{suffix}.jpg",
                                                        "data": base64.b64encode(image).decode("ascii")})
            return {"command": command, "background": self.parked}

    def poll(self):
        with self.lock:
            now = time.monotonic()
            pid = self.launcher.pid if self.launcher is not None and self.launcher.poll() is None else 0
            launching = bool(pid and (now - self.last_launch < BROWSER_START_GRACE))
            if self.parked and not self.show_when_ready and pid and not _read_hidden_hwnd():
                _set_hidden_window_visible(False, pid=pid)
            if self.show_when_ready and _set_hidden_window_visible(True, pid=pid):
                self.show_when_ready = False
                self.parked = False
            if self.browser_tab is None or now - self.last_browser > BROWSER_HEARTBEAT_TIMEOUT:
                self.ready = False
                self.editor_ready = False
                if launching:
                    return
                if self.launcher and self.launcher.poll() == 42:
                    self.detail = "Gemini 猫猫的桌宠扩展未加载。"
                    return
                wait = min(120, BROWSER_START_GRACE * 2 ** min(self.browser_retries, 2))
                if now - self.last_launch >= wait:
                    if self.browser_tab is not None or self.browser_retries:
                        logging.info("Desktop browser heartbeat expired; reconnecting to the bound conversation")
                    if self.last_launch >= 0:
                        self.browser_retries += 1
                    self._launch_browser()
                return

            session = self.mailbox.status()
            if not session:
                self._bootstrap(self.mailbox.rotate(), reconnect=bool(self.target))
                return
            seen = session.get("seen")
            if not self.generating:
                expired = self.mailbox.expire_stale_auto(90.0)
                if expired:
                    logging.info("Expired %d stale auto screen read message(s)", expired)
            pending = self.mailbox.pending()
            if self.delivery_request != pending:
                self.delivery_request = pending
                self.delivery_attempts = 0
            self.ready = bool(seen and _same_chat(self.target, self.browser_url) and self.editor_ready and not self.blocked)
            blocks = {
                "sign_in": "Gemini 需要重新登录。",
                "permission": "Gemini 正在等待工具调用确认。",
                "connector_missing": "Gemini 找不到 Hakimi Desktop 关联应用。",
                "editor_busy": "Gemini 会话中有未发送的草稿。",
                "attachment_failed": "Gemini 未确认截图上传，截图仍在队列里。",
                "outside_chat": "原窗口已离开桌宠会话，右键可重新打开。",
                "page_loading": "Gemini 页面正在渲染，等待输入框就绪...",
                "task_mode_unavailable": "桌宠会话正在等待 Gemini 任务模式。",
                "neon_unavailable": "桌宠会话正在等待 Gemini 的 4N (Neon) 模型。",
                "send_failed": "Gemini 暂未接收发送请求，正在重试。",
            }
            if self.blocked:
                self.detail = blocks[self.blocked]
                return
            if not self.editor_ready:
                self.detail = blocks["page_loading"]
                return
            if self.target and not _same_chat(self.target, self.browser_url):
                self.detail = "桌宠窗口已离开原对话，正在重新连接。"
                self.ready = False
                if not launching and now - self.last_launch >= BROWSER_START_GRACE:
                    self._launch_browser()
                return
            if self.command and self.command["kind"] == "bootstrap" and self.dispatched is not None:
                if self.ready:
                    self.command = None
                    self.dispatched = None
                    self.failures = 0
                elif now - self.dispatched > (ACTIVE_REPLY_TIMEOUT if self.generating else INIT_TIMEOUT):
                    if self.failures:
                        self.detail = "Gemini 没有响应 MCP 初始化。可从桌宠菜单打开 Gemini 查看。"
                        return
                    self.failures += 1
                    self.retry_after = now + 5
                    self._bootstrap(session["code"], reconnect=True)
            if self.command and self.command["kind"] == "wake" and self.dispatched is not None:
                request = self.command["request"]
                if pending != request:
                    self.command = None
                    self.dispatched = None
                    self.failures = 0
                elif now - self.dispatched > (ACTIVE_REPLY_TIMEOUT if self.generating else REPLY_TIMEOUT):
                    self.command = None
                    self.dispatched = None
                    self.detail = "Gemini 回传较慢，可在窗口查看或右键「重建哈基米会话」。"
                    return
            if not self.command and pending and self.target and not self.blocked:
                if self.ready or seen:
                    if self.delivery_attempts >= MAX_DELIVERY_ATTEMPTS:
                        self.ready = False
                        self.detail = "Gemini 没有回传这条消息，原消息仍在队列。可重建桌宠会话重试。"
                        return
                    self.delivery_attempts += 1
                    self.command = {
                        "id": secrets.token_hex(10), "kind": "wake", "request": pending,
                        "code": session["code"],
                    }
            self.detail = "已连接 Gemini · 原生 MCP" if self.ready else "正在等待 Gemini 的 MCP 响应。"
