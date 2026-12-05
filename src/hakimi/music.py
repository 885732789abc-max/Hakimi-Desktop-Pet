"""Safe local NetEase Cloud Music controller for Hakimi desktop pet.

Uses only Python stdlib + Windows native interfaces (WASAPI Core Audio,
WinRT SMTC, virtual media keys, and the registered orpheus:// protocol).
No client patching or memory injection is ever performed.
"""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import subprocess
import sys
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path

IS_WIN = sys.platform == "win32"

_CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0

_SW_HIDE = 0
_SW_SHOWMINNOACTIVE = 7
_GWL_EXSTYLE = -20
_WS_EX_TOOLWINDOW = 0x00000080
_WS_EX_APPWINDOW = 0x00040000
_WS_EX_NOACTIVATE = 0x08000000
_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020
_SWP_ASYNCWINDOWPOS = 0x4000
_HWND_BOTTOM = 1
_LSFW_LOCK = 1
_LSFW_UNLOCK = 2
_NCM_MAIN_CLASS = "OrpheusBrowserHost"

_fg_guard_lock = threading.Lock()
_fg_guard_seq = 0
_cloaked_ncm: dict | None = None

_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002

_NCM_SEARCH_URL = "https://music.163.com/api/search/get"
_NCM_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://music.163.com/",
    "Content-Type": "application/x-www-form-urlencoded",
    "Cookie": "appver=2.0.2",
}

_AUDIO_CS = r"""
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;

public class HakimiAudioCtrl {
    [ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]
    internal class MMDeviceEnumerator {}

    [Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDeviceEnumerator {
        int NotImpl1();
        [PreserveSig] int GetDefaultAudioEndpoint(int dataFlow, int role, out IMMDevice ppDevice);
    }

    [Guid("D666063F-1587-4E43-81F1-B948E807363F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IMMDevice {
        [PreserveSig] int Activate(ref Guid iid, int dwClsCtx, IntPtr pActivationParams, [MarshalAs(UnmanagedType.IUnknown)] out object ppInterface);
    }

    [Guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionManager2 {
        int NotImpl1(); int NotImpl2();
        [PreserveSig] int GetSessionEnumerator(out IAudioSessionEnumerator SessionEnum);
    }

    [Guid("E2F5BB11-0570-40CA-ACDD-3AA01277DEE8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionEnumerator {
        [PreserveSig] int GetCount(out int SessionCount);
        [PreserveSig] int GetSession(int SessionCount, out IAudioSessionControl2 Session);
    }

    [Guid("bfb7ff88-7239-4fc9-8fa2-07c950be9c6d"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface IAudioSessionControl2 {
        int NotImpl0(); int NotImpl1(); int NotImpl2(); int NotImpl3();
        int NotImpl4(); int NotImpl5(); int NotImpl6(); int NotImpl7();
        int NotImpl8(); int NotImpl9(); int NotImpl10();
        [PreserveSig] int GetProcessId(out uint pRetVal);
    }

    [Guid("87CE5498-68D6-44E5-9215-6DA47EF883D8"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    internal interface ISimpleAudioVolume {
        [PreserveSig] int SetMasterVolume(float fLevel, ref Guid EventContext);
        [PreserveSig] int GetMasterVolume(out float pfLevel);
        [PreserveSig] int SetMute(bool bMute, ref Guid EventContext);
        [PreserveSig] int GetMute(out bool pbMute);
    }

    public static string Run(string procName, string op, float val) {
        var enumerator = (IMMDeviceEnumerator)(new MMDeviceEnumerator());
        IMMDevice device;
        enumerator.GetDefaultAudioEndpoint(0, 1, out device);
        Guid iid = typeof(IAudioSessionManager2).GUID;
        object o;
        device.Activate(ref iid, 0, IntPtr.Zero, out o);
        var mgr = (IAudioSessionManager2)o;
        IAudioSessionEnumerator sessionEnum;
        mgr.GetSessionEnumerator(out sessionEnum);
        int count;
        sessionEnum.GetCount(out count);
        int matched = 0;
        float lastVol = -1f;
        bool lastMute = false;
        Guid ctx = Guid.Empty;
        for (int i = 0; i < count; i++) {
            IAudioSessionControl2 ctl;
            sessionEnum.GetSession(i, out ctl);
            uint pid;
            ctl.GetProcessId(out pid);
            if (pid == 0) continue;
            try {
                var p = Process.GetProcessById((int)pid);
                if (!p.ProcessName.Equals(procName, StringComparison.OrdinalIgnoreCase)) continue;
                var vol = ctl as ISimpleAudioVolume;
                if (vol == null) continue;
                matched++;
                if (op == "set") {
                    float clamped = Math.Max(0f, Math.Min(1f, val));
                    vol.SetMasterVolume(clamped, ref ctx);
                    if (clamped > 0f) vol.SetMute(false, ref ctx);
                } else if (op == "mute") {
                    vol.SetMute(true, ref ctx);
                } else if (op == "unmute") {
                    vol.SetMute(false, ref ctx);
                } else if (op == "toggle_mute") {
                    bool cur;
                    vol.GetMute(out cur);
                    vol.SetMute(!cur, ref ctx);
                }
                vol.GetMasterVolume(out lastVol);
                vol.GetMute(out lastMute);
            } catch {}
        }
        if (matched == 0) return "{\"found\":false}";
        int pct = (int)Math.Round(lastVol * 100.0);
        return string.Format("{{\"found\":true,\"sessions\":{0},\"volume\":{1},\"muted\":{2}}}",
            matched, pct, lastMute ? "true" : "false");
    }
}
"""


def _run_ps(script: str, timeout: float = 8.0) -> str:
    if not IS_WIN:
        return ""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        creationflags=_CREATE_NO_WINDOW,
    )
    return (proc.stdout or "").strip()


def _audio_op(op: str, value: float = 0.0) -> dict:
    if not IS_WIN:
        return {"found": False, "error": "Windows only"}
    ps = (
        "$cs = @'\n"
        + _AUDIO_CS
        + "\n'@\n"
        + "Add-Type -TypeDefinition $cs -Language CSharp\n"
        + f'[HakimiAudioCtrl]::Run("cloudmusic", "{op}", [float]{value:.4f})\n'
    )
    try:
        out = _run_ps(ps, timeout=8.0)
        line = out.splitlines()[-1].strip() if out else ""
        if line.startswith("{"):
            return json.loads(line)
        return {"found": False, "raw": out}
    except Exception as exc:
        logging.warning("Hakimi music audio op %s failed: %s", op, exc)
        return {"found": False, "error": str(exc)}


def _smtc_op(action: str = "status") -> dict:
    """Query or control NetEase Cloud Music via Windows SMTC if registered."""
    if not IS_WIN:
        return {"available": False}
    ps = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
Function Await($WinRtTask, $ResultType) {
    $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
    $netTask = $asTask.Invoke($null, @($WinRtTask))
    $netTask.Wait(-1) | Out-Null
    $netTask.Result
}
[Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager,Windows.Media.Control,ContentType=WindowsRuntime] | Out-Null
$mgr = Await ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager]::RequestAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionManager])
$sessions = @($mgr.GetSessions())
$target = $null
foreach ($s in $sessions) {
    if ($s.SourceAppUserModelId -match 'cloudmusic|netease') { $target = $s; break }
}
if (-not $target) {
    Write-Output '{"available":false}'
    exit 0
}
$act = '__ACTION__'
if ($act -eq 'play_pause') { [void](Await ($target.TryTogglePlayPauseAsync()) ([bool])) }
elseif ($act -eq 'next') { [void](Await ($target.TrySkipNextAsync()) ([bool])) }
elseif ($act -eq 'prev') { [void](Await ($target.TrySkipPreviousAsync()) ([bool])) }
elseif ($act -eq 'play') { [void](Await ($target.TryPlayAsync()) ([bool])) }
elseif ($act -eq 'pause') { [void](Await ($target.TryPauseAsync()) ([bool])) }
$info = $target.GetPlaybackInfo()
$media = Await ($target.TryGetMediaPropertiesAsync()) ([Windows.Media.Control.GlobalSystemMediaTransportControlsSessionMediaProperties])
$obj = [ordered]@{
    available = $true
    app_id = [string]$target.SourceAppUserModelId
    playback_status = [string]$info.PlaybackStatus
    title = [string]$media.Title
    artist = [string]$media.Artist
    album = [string]$media.AlbumTitle
}
$obj | ConvertTo-Json -Compress
""".replace("__ACTION__", action)
    try:
        out = _run_ps(ps, timeout=6.0)
        line = out.splitlines()[-1].strip() if out else ""
        if line.startswith("{"):
            return json.loads(line)
    except Exception as exc:
        logging.debug("SMTC %s unavailable: %s", action, exc)
    return {"available": False}


def _send_media_key(vk: int) -> bool:
    if not IS_WIN:
        return False
    user32 = ctypes.windll.user32
    user32.keybd_event(vk, 0, _KEYEVENTF_EXTENDEDKEY, 0)
    user32.keybd_event(vk, 0, _KEYEVENTF_EXTENDEDKEY | _KEYEVENTF_KEYUP, 0)
    return True


_CUSTOM_CLOUDMUSIC_EXE: str = ""


def set_custom_cloudmusic_exe(path: str | None) -> None:
    global _CUSTOM_CLOUDMUSIC_EXE
    _CUSTOM_CLOUDMUSIC_EXE = str(path or "").strip()


def _detect_running_cloudmusic_exe() -> str | None:
    if not IS_WIN:
        return None
    try:
        out = _run_ps(
            "(Get-Process -Name cloudmusic -ErrorAction SilentlyContinue | Select-Object -First 1 -ExpandProperty Path)",
            timeout=3.0,
        )
        if out and Path(out).is_file():
            return out
    except Exception:
        pass
    return None


def _find_cloudmusic_exe() -> str | None:
    if not IS_WIN:
        return None
    if _CUSTOM_CLOUDMUSIC_EXE and Path(_CUSTOM_CLOUDMUSIC_EXE).is_file():
        return _CUSTOM_CLOUDMUSIC_EXE
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"orpheus\shell\open\command") as k:
            cmd, _ = winreg.QueryValueEx(k, "")
            if cmd:
                parts = cmd.strip()
                if parts.startswith('"'):
                    exe = parts.split('"', 2)[1]
                    if Path(exe).exists():
                        return exe
    except OSError:
        pass
    running_exe = _detect_running_cloudmusic_exe()
    if running_exe:
        return running_exe
    for cand in (
        r"C:\Program Files (x86)\Netease\CloudMusic\cloudmusic.exe",
        r"C:\Program Files\Netease\CloudMusic\cloudmusic.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Netease\CloudMusic\cloudmusic.exe"),
    ):
        if Path(cand).exists():
            return cand
    return None


def _is_cloudmusic_running() -> bool:
    if not IS_WIN:
        return False
    try:
        proc = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq cloudmusic.exe", "/NH"],
            capture_output=True,
            text=True,
            encoding="gbk",
            errors="replace",
            timeout=3.0,
            creationflags=_CREATE_NO_WINDOW,
        )
        return "cloudmusic.exe" in (proc.stdout or "").lower()
    except Exception:
        return False


def _read_playing_queue(limit: int = 8) -> dict:
    path = Path(os.path.expandvars(r"%LOCALAPPDATA%\Netease\CloudMusic\webdata\file\playingList"))
    if not path.exists():
        return {"count": 0, "items": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        raw = data.get("list", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        items = []
        for entry in raw[: max(1, min(20, limit))]:
            track = entry.get("track", entry) if isinstance(entry, dict) else {}
            if not isinstance(track, dict):
                continue
            artists = [a.get("name", "") for a in (track.get("artists") or []) if isinstance(a, dict) and a.get("name")]
            items.append({
                "id": str(track.get("id", "")),
                "name": str(track.get("name", "")),
                "artists": ", ".join(artists),
            })
        return {"count": len(raw), "items": items}
    except (OSError, ValueError):
        return {"count": 0, "items": []}


def search_netease(query: str, *, kind: str = "song", limit: int = 5) -> dict:
    """Search NetEase Cloud Music catalog for songs or playlists."""
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required for search")
    limit = max(1, min(10, int(limit or 5)))
    search_type = "1000" if kind == "playlist" else "1"
    payload = urllib.parse.urlencode({"s": q, "type": search_type, "offset": "0", "limit": str(limit)}).encode("utf-8")

    last_err = None
    endpoints = (
        _NCM_SEARCH_URL,
        "https://music.163.com/api/cloudsearch/pc",
    )
    for url in endpoints:
        for direct in (True, False):
            try:
                opener = (
                    urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    if direct
                    else urllib.request.build_opener()
                )
                req = urllib.request.Request(url, data=payload, headers=_NCM_HEADERS)
                with opener.open(req, timeout=6) as resp:
                    body = json.loads(resp.read().decode("utf-8", errors="replace"))
                result = body.get("result") or {}
                if kind == "playlist":
                    playlists = []
                    for pl in (result.get("playlists") or [])[:limit]:
                        playlists.append({
                            "id": str(pl.get("id", "")),
                            "name": str(pl.get("name", "")),
                            "creator": str((pl.get("creator") or {}).get("nickname", "")),
                            "track_count": int(pl.get("trackCount") or 0),
                        })
                    return {"status": "ok", "kind": "playlist", "query": q, "results": playlists}
                songs = []
                for s in (result.get("songs") or [])[:limit]:
                    ar_list = s.get("artists") or s.get("ar") or []
                    artists = [a.get("name", "") for a in ar_list if isinstance(a, dict) and a.get("name")]
                    al_obj = s.get("album") or s.get("al") or {}
                    songs.append({
                        "id": str(s.get("id", "")),
                        "name": str(s.get("name", "")),
                        "artists": ", ".join(artists),
                        "album": str(al_obj.get("name", "")) if isinstance(al_obj, dict) else "",
                        "duration_ms": int(s.get("duration") or s.get("dt") or 0),
                    })
                return {"status": "ok", "kind": "song", "query": q, "results": songs}
            except Exception as exc:
                last_err = exc
    return {"status": "error", "message": f"网易云搜索失败: {last_err}", "query": q, "results": []}


def _get_exstyle(hwnd: int) -> int:
    user32 = ctypes.windll.user32
    fn = user32.GetWindowLongPtrW
    fn.argtypes = [ctypes.c_void_p, ctypes.c_int]
    fn.restype = ctypes.c_ssize_t
    return int(fn(ctypes.c_void_p(hwnd), _GWL_EXSTYLE))


def _set_exstyle(hwnd: int, value: int) -> None:
    user32 = ctypes.windll.user32
    fn = user32.SetWindowLongPtrW
    fn.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_ssize_t]
    fn.restype = ctypes.c_ssize_t
    fn(ctypes.c_void_p(hwnd), _GWL_EXSTYLE, value)


def _get_rect(hwnd: int) -> tuple[int, int, int, int]:
    import ctypes.wintypes as wt
    rect = wt.RECT()
    ctypes.windll.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect))
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def _cloak_ncm_before_launch(snap: dict) -> None:
    """Apply offscreen + WS_EX_NOACTIVATE cloak BEFORE --webcmd so NetEase never flashes or steals focus."""
    global _cloaked_ncm
    if not IS_WIN or snap.get("skip") or not snap.get("was_running"):
        return
    hwnd = int(snap.get("ncm_hwnd") or 0)
    if not hwnd:
        return
    user32 = ctypes.windll.user32
    with _fg_guard_lock:
        if _cloaked_ncm is not None and _cloaked_ncm.get("hwnd") == hwnd:
            return
        try:
            orig_ex = _get_exstyle(hwnd)
            orig_rect = _get_rect(hwnd)
            hidden_tray = not snap.get("was_visible")
            moved = False
            if hidden_tray:
                new_ex = (orig_ex & ~_WS_EX_APPWINDOW) | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW
                _set_exstyle(hwnd, new_ex)
                if orig_rect[0] > -10000 and orig_rect[1] > -10000:
                    user32.SetWindowPos(
                        ctypes.c_void_p(hwnd), ctypes.c_void_p(0),
                        -32000, -32000, 0, 0,
                        _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
                    )
                    moved = True
            else:
                new_ex = orig_ex | _WS_EX_NOACTIVATE
                _set_exstyle(hwnd, new_ex)
            _cloaked_ncm = {
                "hwnd": hwnd,
                "orig_ex": orig_ex,
                "orig_rect": orig_rect,
                "moved": moved,
                "hidden_tray": hidden_tray,
            }
        except Exception as exc:
            logging.debug("Hakimi music pre-cloak failed: %s", exc)


def _uncloak_ncm_after_guard() -> None:
    """Restore exact original style and coordinates while NetEase is safely back in background/tray."""
    global _cloaked_ncm
    if not IS_WIN:
        return
    user32 = ctypes.windll.user32
    with _fg_guard_lock:
        state = _cloaked_ncm
        _cloaked_ncm = None
    if not state:
        return
    hwnd = int(state["hwnd"])
    if not user32.IsWindow(ctypes.c_void_p(hwnd)):
        return
    try:
        if state.get("hidden_tray"):
            user32.ShowWindowAsync(ctypes.c_void_p(hwnd), _SW_HIDE)
            time.sleep(0.04)
        _set_exstyle(hwnd, int(state["orig_ex"]))
        if state.get("moved"):
            left, top = state["orig_rect"][0], state["orig_rect"][1]
            user32.SetWindowPos(
                ctypes.c_void_p(hwnd), ctypes.c_void_p(0),
                left, top, 0, 0,
                _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
            )
    except Exception as exc:
        logging.debug("Hakimi music uncloak failed: %s", exc)


def _snapshot_ncm_window() -> dict:
    """Capture foreground & NetEase main window state right before --webcmd."""
    if not IS_WIN:
        return {"skip": True}
    user32 = ctypes.windll.user32
    prev_fg = int(user32.GetForegroundWindow() or 0)
    ncm_hwnd = int(user32.FindWindowW(_NCM_MAIN_CLASS, None) or 0)
    if not ncm_hwnd:
        return {
            "skip": False,
            "prev_fg": prev_fg,
            "ncm_hwnd": 0,
            "was_running": False,
            "was_visible": False,
            "was_iconic": False,
        }
    if prev_fg and prev_fg == ncm_hwnd:
        return {"skip": True}
    with _fg_guard_lock:
        already_cloaked = _cloaked_ncm is not None and _cloaked_ncm.get("hwnd") == ncm_hwnd
        cloaked_hidden = bool(_cloaked_ncm.get("hidden_tray")) if already_cloaked else False
    return {
        "skip": False,
        "prev_fg": prev_fg,
        "ncm_hwnd": ncm_hwnd,
        "was_running": True,
        "was_visible": (not cloaked_hidden) if already_cloaked else bool(user32.IsWindowVisible(ncm_hwnd)),
        "was_iconic": bool(user32.IsIconic(ncm_hwnd)),
    }


def _start_bg_restore_guard(snap: dict) -> None:
    """Temporarily keep NetEase in its prior background/tray state after orpheus://."""
    global _fg_guard_seq
    if not IS_WIN or snap.get("skip"):
        return
    _cloak_ncm_before_launch(snap)
    with _fg_guard_lock:
        _fg_guard_seq += 1
        my_seq = _fg_guard_seq

    user32 = ctypes.windll.user32
    try:
        user32.LockSetForegroundWindow(_LSFW_LOCK)
    except Exception:
        pass

    def _guard() -> None:
        prev_fg = int(snap.get("prev_fg") or 0)
        ncm_hwnd = int(snap.get("ncm_hwnd") or 0)
        was_running = bool(snap.get("was_running"))
        was_visible = bool(snap.get("was_visible"))
        was_iconic = bool(snap.get("was_iconic"))

        max_wait = 3.0 if was_running else 6.0
        settle_after_catch = 0.6
        deadline = time.monotonic() + max_wait
        caught_at: float | None = None

        try:
            while time.monotonic() < deadline:
                if _fg_guard_seq != my_seq:
                    return
                if not ncm_hwnd or not user32.IsWindow(ncm_hwnd):
                    ncm_hwnd = int(user32.FindWindowW(_NCM_MAIN_CLASS, None) or 0)
                if ncm_hwnd:
                    vis = bool(user32.IsWindowVisible(ncm_hwnd))
                    iconic = bool(user32.IsIconic(ncm_hwnd))
                    cur_fg = int(user32.GetForegroundWindow() or 0)
                    acted = False

                    if was_running and not was_visible:
                        if vis or cur_fg == ncm_hwnd:
                            user32.ShowWindowAsync(ncm_hwnd, _SW_HIDE)
                            acted = True
                    elif (was_running and was_iconic) or not was_running:
                        if (vis and not iconic) or cur_fg == ncm_hwnd:
                            user32.ShowWindowAsync(ncm_hwnd, _SW_SHOWMINNOACTIVE)
                            acted = True
                    else:
                        if cur_fg == ncm_hwnd:
                            insert_after = prev_fg if (prev_fg and user32.IsWindow(prev_fg)) else _HWND_BOTTOM
                            user32.SetWindowPos(
                                ncm_hwnd,
                                insert_after,
                                0,
                                0,
                                0,
                                0,
                                _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE | _SWP_ASYNCWINDOWPOS,
                            )
                            acted = True

                    if acted:
                        if prev_fg and prev_fg != ncm_hwnd and user32.IsWindow(prev_fg):
                            if int(user32.GetForegroundWindow() or 0) != prev_fg:
                                try:
                                    user32.SetForegroundWindow(prev_fg)
                                except Exception:
                                    pass
                        if caught_at is None:
                            caught_at = time.monotonic()

                if caught_at is not None and (time.monotonic() - caught_at) >= settle_after_catch:
                    break
                time.sleep(0.008)
        except Exception as exc:
            logging.debug("Hakimi music bg guard error: %s", exc)
        finally:
            if _fg_guard_seq == my_seq:
                _uncloak_ncm_after_guard()
                try:
                    user32.LockSetForegroundWindow(_LSFW_UNLOCK)
                except Exception:
                    pass

    threading.Thread(target=_guard, name="hakimi-ncm-bg-guard", daemon=True).start()


def _launch_orpheus(item_type: str, item_id: str) -> dict:
    clean_id = str(item_id or "").strip()
    if not clean_id.isdigit():
        raise ValueError(f"Invalid NetEase {item_type} id: {item_id!r}")
    cmd_obj = {"type": item_type, "id": clean_id, "cmd": "play"}
    b64 = base64.b64encode(json.dumps(cmd_obj, separators=(",", ":")).encode("utf-8")).decode("ascii")
    uri = f"orpheus://{b64}"
    snap = _snapshot_ncm_window()
    exe = _find_cloudmusic_exe()
    if exe:
        _start_bg_restore_guard(snap)
        startupinfo = None
        if IS_WIN and not snap.get("was_running"):
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startupinfo.wShowWindow = _SW_SHOWMINNOACTIVE
        subprocess.Popen([exe, f"--webcmd={uri}"], creationflags=_CREATE_NO_WINDOW, startupinfo=startupinfo)
        return {"uri": uri, "method": "cloudmusic_webcmd", "exe": exe, "bg_guard": not snap.get("skip")}
    if IS_WIN:
        _start_bg_restore_guard(snap)
        os.startfile(uri)
        return {"uri": uri, "method": "startfile", "bg_guard": not snap.get("skip")}
    raise RuntimeError("Windows only")


def control_music(
    action: str,
    *,
    query: str | None = None,
    target_id: str | None = None,
    volume: int | None = None,
    kind: str = "song",
    limit: int = 5,
) -> dict:
    """Unified safe controller for NetEase Cloud Music."""
    act = (action or "").strip().lower()
    if not act:
        raise ValueError("action is required")

    if act == "status":
        running = _is_cloudmusic_running()
        audio = _audio_op("get") if running else {"found": False}
        smtc = _smtc_op("status") if running else {"available": False}
        queue = _read_playing_queue(limit=8)
        return {
            "status": "ok",
            "action": "status",
            "running": running,
            "exe": _find_cloudmusic_exe(),
            "audio": audio,
            "smtc": smtc,
            "queue_count": queue["count"],
            "queue_preview": queue["items"],
        }

    if act == "search":
        return search_netease(query or "", kind=kind or "song", limit=limit or 5)

    if act in ("play_song", "play_playlist"):
        item_type = "playlist" if act == "play_playlist" else "song"
        chosen = None
        cid = str(target_id or "").strip()
        if not cid:
            if not (query or "").strip():
                raise ValueError(f"query or target_id is required for {act}")
            found = search_netease(query or "", kind=item_type, limit=limit or 5)
            results = found.get("results") or []
            if not results:
                return {"status": "not_found", "action": act, "query": query, "message": "网易云没搜到匹配的曲目/歌单"}
            chosen = results[0]
            cid = chosen["id"]
        launch = _launch_orpheus(item_type, cid)
        return {
            "status": "ok",
            "action": act,
            "item_type": item_type,
            "id": cid,
            "chosen": chosen,
            "launch": launch,
        }

    if act in ("play_pause", "next", "prev"):
        smtc = _smtc_op(act)
        if smtc.get("available"):
            return {"status": "ok", "action": act, "method": "smtc", "smtc": smtc}
        vk_map = {
            "play_pause": _VK_MEDIA_PLAY_PAUSE,
            "next": _VK_MEDIA_NEXT_TRACK,
            "prev": _VK_MEDIA_PREV_TRACK,
        }
        _send_media_key(vk_map[act])
        return {"status": "ok", "action": act, "method": "media_key"}

    if act == "set_volume":
        if volume is None:
            raise ValueError("volume (0-100) is required for set_volume")
        pct = max(0, min(100, int(round(float(volume)))))
        audio = _audio_op("set", pct / 100.0)
        return {"status": "ok" if audio.get("found") else "no_audio_session", "action": act, "audio": audio}

    if act in ("mute", "unmute", "toggle_mute"):
        audio = _audio_op(act)
        return {"status": "ok" if audio.get("found") else "no_audio_session", "action": act, "audio": audio}

    raise ValueError(f"Unsupported action: {action}")
