from __future__ import annotations

import ctypes
import logging
import re
import sys
import time
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QAbstractNativeEventFilter, QPoint, QRect
from PySide6.QtGui import QGuiApplication

IS_WIN = sys.platform == 'win32'
class _MemoryStatus(ctypes.Structure):
    _fields_ = [('length',wintypes.DWORD),('load',wintypes.DWORD)]+[(key,ctypes.c_ulonglong) for key in
        ('total','available','page_total','page_available','virtual_total','virtual_available','extended')]

def available_memory_mb():
    if not IS_WIN:return 99999
    status=_MemoryStatus();status.length=ctypes.sizeof(status)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return status.available//1048576
    return 99999


def input_idle_seconds():
    if not IS_WIN:
        return None
    class LastInput(ctypes.Structure):
        _fields_ = [('size', wintypes.UINT), ('tick', wintypes.DWORD)]
    info = LastInput();info.size = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return None
    # Both counters are DWORDs. Unsigned subtraction survives tick rollover.
    return ((ctypes.windll.kernel32.GetTickCount() - info.tick) & 0xffffffff) / 1000.0

if IS_WIN:
    user32 = ctypes.WinDLL('user32', use_last_error=True)
    dwm = ctypes.WinDLL('dwmapi')
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetWindow.restype = wintypes.HWND
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    dwm.DwmGetWindowAttribute.argtypes = [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD]


def click_through(widget, enabled):
    if not IS_WIN: return
    hwnd = int(widget.winId())
    ex = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, ex | 0x20 if enabled else ex & ~0x20)


def native_to_logical(rect):
    # Windows coordinates are physical. Qt's per-monitor windows use logical pixels.
    for screen in QGuiApplication.screens():
        g, ratio = screen.geometry(), screen.devicePixelRatio()
        # Match via Windows monitor geometry, rather than scaling the virtual origin.
        name = screen.name()
        info = monitor_rects().get(name)
        if info and info[0] <= rect.left < info[2] and info[1] <= rect.top < info[3]:
            return QRect(round(g.x() + (rect.left-info[0])/ratio),
                         round(g.y() + (rect.top-info[1])/ratio),
                         round((rect.right-rect.left)/ratio),
                         round((rect.bottom-rect.top)/ratio))
    screen = QGuiApplication.primaryScreen()
    ratio = screen.devicePixelRatio() if screen else 1
    return QRect(round(rect.left/ratio), round(rect.top/ratio),
                 round((rect.right-rect.left)/ratio), round((rect.bottom-rect.top)/ratio))


_monitor_cache={}
_monitor_until=0.0

def monitor_rects():
    global _monitor_cache,_monitor_until
    if not IS_WIN: return {}
    now=time.monotonic()
    if now<_monitor_until:return _monitor_cache
    class INFO(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('monitor', wintypes.RECT),
                    ('work', wintypes.RECT), ('flags', wintypes.DWORD),
                    ('device', wintypes.WCHAR * 32)]
    result = {}
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HANDLE, wintypes.HDC,
                                 ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
    def visit(handle, _dc, _rect, _data):
        info = INFO(); info.size = ctypes.sizeof(INFO)
        if user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            r = info.monitor
            result[info.device] = (r.left, r.top, r.right, r.bottom)
        return True
    user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    user32.EnumDisplayMonitors(None, None, callback(visit), 0)
    _monitor_cache=result;_monitor_until=now+2.0
    return result


def window_rect(hwnd, own_pid, *, allow_tool=False):
    if not IS_WIN or not user32.IsWindow(hwnd) or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
        return None
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == own_pid: return None
    cloaked = wintypes.DWORD()
    if dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0 and cloaked.value:
        return None
    # Tool and popup windows are unsuitable platforms. No titles are read.
    if not allow_tool and user32.GetWindowLongW(hwnd, -20) & 0x80: return None
    class_name = ctypes.create_unicode_buffer(128)
    user32.GetClassNameW(hwnd, class_name, 128)
    if class_name.value in ('Shell_TrayWnd', 'Shell_SecondaryTrayWnd', 'Progman', 'WorkerW'):
        return None
    rect = wintypes.RECT()
    if dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect)) != 0:
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)): return None
    logical = native_to_logical(rect)
    if allow_tool:return logical if not logical.isEmpty() else None
    return logical if logical.width() > 180 and logical.height() > 80 else None


_fullscreen_cache=set()
_fullscreen_until=0.0
_SHELL_CLASSES = ('Shell_TrayWnd', 'Shell_SecondaryTrayWnd', 'Progman', 'WorkerW')


def fullscreen_monitors(own_pid):
    """Return set of monitor device names currently covered by a fullscreen foreground app."""
    global _fullscreen_cache, _fullscreen_until
    if not IS_WIN:
        return set()
    now = time.monotonic()
    if now < _fullscreen_until:
        return _fullscreen_cache
    result = set()
    monitors = monitor_rects()
    if monitors:
        hwnd = user32.GetForegroundWindow()
        steps = 0
        target = None
        while hwnd and steps < 20:
            steps += 1
            if user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd) and not user32.IsIconic(hwnd):
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                ex = user32.GetWindowLongW(hwnd, -20)
                if pid.value != own_pid and not (ex & 0x80):
                    cloaked = wintypes.DWORD()
                    is_cloaked = (dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0
                                  and cloaked.value)
                    if not is_cloaked:
                        class_name = ctypes.create_unicode_buffer(128)
                        user32.GetClassNameW(hwnd, class_name, 128)
                        if class_name.value not in _SHELL_CLASSES:
                            target = hwnd
                        break
            hwnd = user32.GetWindow(hwnd, 2)  # GW_HWNDNEXT
        if target:
            rect = wintypes.RECT()
            if user32.GetWindowRect(target, ctypes.byref(rect)):
                for device, (ml, mt, mr, mb) in monitors.items():
                    if (rect.left <= ml + 2 and rect.top <= mt + 2
                            and rect.right >= mr - 2 and rect.bottom >= mb - 2):
                        result.add(device)
    _fullscreen_cache = result
    _fullscreen_until = now + 0.4
    return result


def is_screen_fullscreen(screen_name, own_pid):
    return bool(screen_name and screen_name in fullscreen_monitors(own_pid))


def neighbor_pet_rect(own_pid):
    return None


def platforms(own_pid):
    if not IS_WIN: return []
    result = []
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        rect = window_rect(hwnd, own_pid)
        if rect: result.append((hwnd, rect))
        return len(result) < 64
    user32.EnumWindows(callback(visit), 0)
    return result


def startup(enabled, executable):
    if not IS_WIN: return
    import winreg
    path = r'Software\Microsoft\Windows\CurrentVersion\Run'
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, path) as key:
        if enabled:
            winreg.SetValueEx(key, 'HakimiCompanion', 0, winreg.REG_SZ,
                             f'"{Path(executable).resolve()}"')
        else:
            try: winreg.DeleteValue(key, 'HakimiCompanion')
            except FileNotFoundError: pass


class Hotkeys(QAbstractNativeEventFilter):
    def __init__(self, callbacks):
        super().__init__()
        self.callbacks = callbacks
        self.registered = []

    def configure(self, *shortcuts):
        self.close()
        errors = []
        for i, text in enumerate(shortcuts, 4101):
            if not text.strip():
                continue
            parts = text.upper().replace(' ', '').split('+')
            mods = 0x4000
            codes = {'ALT':1, 'CTRL':2, 'SHIFT':4, 'WIN':8}
            for part in parts[:-1]: mods |= codes.get(part, 0)
            last = parts[-1]
            vk = ord(last) if len(last) == 1 and last.isalnum() else (111+int(last[1:]) if re.fullmatch(r'F([1-9]|1[0-2])',last) else 0)
            if not vk or (IS_WIN and not user32.RegisterHotKey(None, i, mods, vk)):
                errors.append(text)
            else: self.registered.append(i)
        return errors

    def nativeEventFilter(self, _type, message):
        if IS_WIN:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam in self.registered:
                self.callbacks[msg.wParam-4101]()
                return True, 0
        return False, 0

    def close(self):
        if IS_WIN:
            for ident in self.registered: user32.UnregisterHotKey(None, ident)
        self.registered.clear()


def _is_nearly_black(img) -> bool:
    try:
        from PIL import Image
        thumb = img.resize((64, 36), Image.Resampling.NEAREST).convert('RGB')
        raw = thumb.tobytes()
        n = len(raw) // 3
        if not n:
            return True
        total = sum(raw)
        mean_v = total / (n * 3)
        if mean_v < 10.0:
            return True
        dark = sum(1 for i in range(0, len(raw), 3) if raw[i] < 16 and raw[i + 1] < 16 and raw[i + 2] < 16)
        return (dark / n) > 0.92
    except Exception:
        return False


class _BitmapInfo(ctypes.Structure):
    _fields_ = [
        ('size', wintypes.DWORD), ('width', wintypes.LONG), ('height', wintypes.LONG),
        ('planes', wintypes.WORD), ('bit_count', wintypes.WORD),
        ('compression', wintypes.DWORD), ('image_size', wintypes.DWORD),
        ('x_pixels_per_meter', wintypes.LONG), ('y_pixels_per_meter', wintypes.LONG),
        ('colors_used', wintypes.DWORD), ('colors_important', wintypes.DWORD),
        ('colors', wintypes.DWORD),
    ]


if IS_WIN:
    gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)
    user32.GetDC.argtypes = [wintypes.HWND]
    user32.GetDC.restype = wintypes.HDC
    user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    gdi32.CreateCompatibleDC.restype = wintypes.HDC
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.POINTER(_BitmapInfo), wintypes.UINT,
                                      ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD]
    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
    gdi32.SelectObject.restype = wintypes.HANDLE
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.DeleteDC.argtypes = [wintypes.HDC]
    gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.SetBrushOrgEx.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    gdi32.StretchBlt.argtypes = [wintypes.HDC, *([ctypes.c_int] * 4),
                                wintypes.HDC, *([ctypes.c_int] * 4), wintypes.DWORD]
    gdi32.GdiFlush.argtypes = []


def _capture_desktop_scaled(bbox, max_edge):
    from PIL import Image

    left, top, right, bottom = bbox
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        return None
    scale = min(1, max_edge / max(width, height))
    out_w, out_h = max(1, round(width * scale)), max(1, round(height * scale))
    screen_dc = user32.GetDC(None)
    if not screen_dc:
        return None
    dest_dc = bitmap = previous = None
    try:
        dest_dc = gdi32.CreateCompatibleDC(screen_dc)
        if not dest_dc:
            return None
        info = _BitmapInfo()
        info.size = _BitmapInfo.colors.offset
        info.width, info.height = out_w, -out_h
        info.planes, info.bit_count = 1, 32
        pixels = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(dest_dc, ctypes.byref(info), 0, ctypes.byref(pixels), None, 0)
        if not bitmap or not pixels.value:
            return None
        previous = gdi32.SelectObject(dest_dc, bitmap)
        if not previous or previous == ctypes.c_void_p(-1).value:
            previous = None
            return None
        gdi32.SetStretchBltMode(dest_dc, 4)  # HALFTONE
        gdi32.SetBrushOrgEx(dest_dc, 0, 0, None)
        args = (dest_dc, 0, 0, out_w, out_h, screen_dc, left, top, width, height)
        if not (gdi32.StretchBlt(*args, 0x40CC0020) or gdi32.StretchBlt(*args, 0x00CC0020)):
            return None
        gdi32.GdiFlush()
        data = ctypes.string_at(pixels, out_w * out_h * 4)
        return Image.frombytes('RGB', (out_w, out_h), data, 'raw', 'BGRX')
    finally:
        if previous:
            gdi32.SelectObject(dest_dc, previous)
        if bitmap:
            gdi32.DeleteObject(bitmap)
        if dest_dc:
            gdi32.DeleteDC(dest_dc)
        user32.ReleaseDC(None, screen_dc)


def capture_screen_fast(bbox=None, *, allow_black=False, max_edge=1280, max_bytes=240000):
    """Capture and encode a screen without asking the foreground application to paint."""
    import io
    try:
        from PIL import Image
    except ImportError:
        logging.warning('Pillow (PIL) is not installed; falling back to Qt screen capture')
        return b'', False

    try:
        img = _capture_desktop_scaled(bbox, max_edge) if IS_WIN and bbox else None
        if img is None:
            from PIL import ImageGrab

            img = ImageGrab.grab(bbox=bbox, all_screens=bbox is not None)
            img.thumbnail((max_edge, max_edge), Image.Resampling.BILINEAR)
    except (ImportError, OSError, ValueError):
        logging.exception('Desktop capture failed')
        return b'', False

    if not allow_black and _is_nearly_black(img):
        return b'', True
    if img.mode != 'RGB':
        img = img.convert('RGB')
    with io.BytesIO() as output:
        for edge, quality in ((max_edge, 76), (max_edge, 62), (max_edge, 50), (960, 52)):
            if max(img.size) > edge:
                img.thumbnail((edge, edge), Image.Resampling.BILINEAR)
            output.seek(0)
            output.truncate()
            img.save(output, format='JPEG', quality=quality)
            if output.tell() <= max_bytes:
                return output.getvalue(), False
    return b'', False
