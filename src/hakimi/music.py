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
import queue
import subprocess
import sys
import threading
import time
import urllib.error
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


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    @classmethod
    def from_str(cls, text: str) -> "_GUID":
        import uuid

        u = uuid.UUID(text)
        g = cls()
        g.Data1, g.Data2, g.Data3 = u.fields[0], u.fields[1], u.fields[2]
        g.Data4 = (ctypes.c_ubyte * 8)(*u.bytes[8:])
        return g


def _com_vcall(ptr, index: int, restype, *argspecs):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    argtypes = [ctypes.c_void_p] + [a for a, _ in argspecs]
    values = [ptr] + [v for _, v in argspecs]
    fn = ctypes.WINFUNCTYPE(restype, *argtypes)(vtbl[index])
    return fn(*values)


def _com_release(ptr) -> None:
    if ptr and getattr(ptr, "value", None):
        try:
            _com_vcall(ptr, 2, ctypes.c_ulong)
        except Exception:
            pass


def _get_ncm_window_track() -> tuple[str, str]:
    """Read current song title and artist from NetEase Cloud Music main window title."""
    if not IS_WIN:
        return ("", "")
    try:
        user32 = ctypes.windll.user32
        hwnd = int(user32.FindWindowW(_NCM_MAIN_CLASS, None) or 0)
        if not hwnd:
            return ("", "")
        buf = ctypes.create_unicode_buffer(512)
        n = int(user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, 512) or 0)
        raw = buf.value[:n].strip() if n > 0 else ""
        if not raw or raw.lower() in ("网易云音乐", "netease cloud music", "cloudmusic"):
            return ("", "")
        if " - " in raw:
            title, artist = raw.rsplit(" - ", 1)
            return (title.strip(), artist.strip())
        return (raw, "")
    except Exception:
        return ("", "")


def _wasapi_cloudmusic_status() -> dict:
    """Fast pure-ctypes WASAPI check for cloudmusic.exe audio session state and peak level."""
    if not IS_WIN:
        return {"found": False, "sessions": 0, "active": False, "peak": 0.0}
    import ctypes.wintypes as wt

    ole32 = ctypes.windll.ole32
    kernel32 = ctypes.windll.kernel32
    co_hr = int(ole32.CoInitializeEx(None, 0))
    co_inited = co_hr in (0, 1)

    clsid_enum = _GUID.from_str("BCDE0395-E52F-467C-8E3D-C4579291692E")
    iid_enum = _GUID.from_str("A95664D2-9614-4F35-A746-DE8DB63617E6")
    iid_mgr2 = _GUID.from_str("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
    iid_ctl2 = _GUID.from_str("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
    iid_meter = _GUID.from_str("C02216F6-8C67-4B5B-9D00-D008E73E0064")

    sessions_found = 0
    any_active = False
    max_peak = 0.0
    enum_ptr = ctypes.c_void_p()
    coll_ptr = ctypes.c_void_p()
    devices: list[ctypes.c_void_p] = []

    try:
        hr = int(
            ole32.CoCreateInstance(
                ctypes.byref(clsid_enum),
                None,
                23,
                ctypes.byref(iid_enum),
                ctypes.byref(enum_ptr),
            )
        )
        if hr != 0 or not enum_ptr.value:
            return {"found": False, "sessions": 0, "active": False, "peak": 0.0}

        hr_coll = int(
            _com_vcall(
                enum_ptr,
                3,
                ctypes.c_long,
                (ctypes.c_int, 0),  # eRender
                (wt.DWORD, 1),  # DEVICE_STATE_ACTIVE
                (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(coll_ptr)),
            )
        )
        if hr_coll == 0 and coll_ptr.value:
            dev_count = ctypes.c_uint(0)
            if int(_com_vcall(coll_ptr, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_uint), ctypes.byref(dev_count)))) == 0:
                for idx in range(dev_count.value):
                    dev_ptr = ctypes.c_void_p()
                    if (
                        int(
                            _com_vcall(
                                coll_ptr,
                                4,
                                ctypes.c_long,
                                (ctypes.c_uint, idx),
                                (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(dev_ptr)),
                            )
                        )
                        == 0
                        and dev_ptr.value
                    ):
                        devices.append(dev_ptr)

        if not devices:
            dev_ptr = ctypes.c_void_p()
            if (
                int(
                    _com_vcall(
                        enum_ptr,
                        4,
                        ctypes.c_long,
                        (ctypes.c_int, 0),
                        (ctypes.c_int, 1),
                        (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(dev_ptr)),
                    )
                )
                == 0
                and dev_ptr.value
            ):
                devices.append(dev_ptr)

        for dev_ptr in devices:
            mgr_ptr = ctypes.c_void_p()
            senum_ptr = ctypes.c_void_p()
            try:
                if (
                    int(
                        _com_vcall(
                            dev_ptr,
                            3,
                            ctypes.c_long,
                            (ctypes.POINTER(_GUID), ctypes.byref(iid_mgr2)),
                            (wt.DWORD, 23),
                            (ctypes.c_void_p, None),
                            (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(mgr_ptr)),
                        )
                    )
                    != 0
                    or not mgr_ptr.value
                ):
                    continue
                if (
                    int(_com_vcall(mgr_ptr, 5, ctypes.c_long, (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(senum_ptr))))
                    != 0
                    or not senum_ptr.value
                ):
                    continue
                count = ctypes.c_int(0)
                if int(_com_vcall(senum_ptr, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_int), ctypes.byref(count)))) != 0:
                    continue
                for i in range(count.value):
                    ctl_ptr = ctypes.c_void_p()
                    ctl2_ptr = ctypes.c_void_p()
                    meter_ptr = ctypes.c_void_p()
                    try:
                        if (
                            int(
                                _com_vcall(
                                    senum_ptr,
                                    4,
                                    ctypes.c_long,
                                    (ctypes.c_int, i),
                                    (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(ctl_ptr)),
                                )
                            )
                            != 0
                            or not ctl_ptr.value
                        ):
                            continue
                        if (
                            int(
                                _com_vcall(
                                    ctl_ptr,
                                    0,
                                    ctypes.c_long,
                                    (ctypes.POINTER(_GUID), ctypes.byref(iid_ctl2)),
                                    (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(ctl2_ptr)),
                                )
                            )
                            != 0
                            or not ctl2_ptr.value
                        ):
                            continue
                        pid = wt.DWORD(0)
                        _com_vcall(ctl2_ptr, 14, ctypes.c_long, (ctypes.POINTER(wt.DWORD), ctypes.byref(pid)))
                        if not pid.value:
                            continue
                        hproc = kernel32.OpenProcess(0x1000, False, pid.value)
                        if not hproc:
                            continue
                        exe_name = ""
                        try:
                            buf = ctypes.create_unicode_buffer(512)
                            sz = wt.DWORD(512)
                            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(sz)):
                                exe_name = buf.value.rsplit("\\", 1)[-1].lower()
                        finally:
                            kernel32.CloseHandle(hproc)
                        if exe_name != "cloudmusic.exe":
                            continue
                        sessions_found += 1
                        state = ctypes.c_int(0)
                        if int(_com_vcall(ctl_ptr, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_int), ctypes.byref(state)))) == 0:
                            if state.value == 1:
                                any_active = True
                        if (
                            int(
                                _com_vcall(
                                    ctl_ptr,
                                    0,
                                    ctypes.c_long,
                                    (ctypes.POINTER(_GUID), ctypes.byref(iid_meter)),
                                    (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(meter_ptr)),
                                )
                            )
                            == 0
                            and meter_ptr.value
                        ):
                            peak = ctypes.c_float(0.0)
                            if int(_com_vcall(meter_ptr, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_float), ctypes.byref(peak)))) == 0:
                                if peak.value > max_peak:
                                    max_peak = float(peak.value)
                    finally:
                        _com_release(meter_ptr)
                        _com_release(ctl2_ptr)
                        _com_release(ctl_ptr)
            finally:
                _com_release(senum_ptr)
                _com_release(mgr_ptr)
    except Exception:
        logging.debug("WASAPI cloudmusic status check failed", exc_info=True)
    finally:
        for dev_ptr in devices:
            _com_release(dev_ptr)
        _com_release(coll_ptr)
        _com_release(enum_ptr)
        if co_inited:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass

    return {
        "found": sessions_found > 0,
        "sessions": sessions_found,
        "active": any_active,
        "peak": round(max_peak, 6),
    }


def get_playback_status() -> dict:
    """Fast, reliable NetEase Cloud Music playback detection (WASAPI + window title + SMTC fallback)."""
    if not IS_WIN:
        return {"running": False, "playing": False, "title": "", "artist": "", "source": "none"}
    try:
        hwnd = int(ctypes.windll.user32.FindWindowW(_NCM_MAIN_CLASS, None) or 0)
    except Exception:
        hwnd = 0
    running = bool(hwnd) or _is_cloudmusic_running()
    if not running:
        return {"running": False, "playing": False, "title": "", "artist": "", "source": "none"}

    title, artist = _get_ncm_window_track()
    wasapi = _wasapi_cloudmusic_status()
    if wasapi.get("found"):
        playing = bool(wasapi.get("active") or float(wasapi.get("peak") or 0.0) > 0.0005)
        return {
            "running": True,
            "playing": playing,
            "title": title,
            "artist": artist,
            "active": bool(wasapi.get("active")),
            "peak": float(wasapi.get("peak") or 0.0),
            "source": "wasapi",
        }

    smtc = _smtc_op("status")
    if smtc.get("available"):
        status = str(smtc.get("playback_status") or "").lower()
        return {
            "running": True,
            "playing": status == "playing",
            "title": str(smtc.get("title") or "").strip() or title,
            "artist": str(smtc.get("artist") or "").strip() or artist,
            "source": "smtc",
        }

    return {"running": True, "playing": False, "title": title, "artist": artist, "source": "window"}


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


_NCM_SEARCH_DEADLINE = 12.0
_NCM_SOCKET_TIMEOUT = 6.0
_NCM_SEARCH_HEDGE = 0.45
_NCM_SEARCH_BODY_LIMIT = 1024 * 1024
_NCM_SEARCH_SLOTS = threading.BoundedSemaphore(6)


class _NcmSearchError(ValueError):
    """A privacy-safe machine-readable upstream failure reason."""


def _netease_search_rows(body: object, kind: str, limit: int) -> list[dict]:
    # NetEase can return HTTP 200 with an API error / login page and no results.
    # Only a well-formed, successful API response can establish "not found".
    if not isinstance(body, dict):
        raise _NcmSearchError("invalid_response")
    code = body.get("code")
    if code not in (200, "200"):
        number = str(code)
        raise _NcmSearchError("api_" + number if number.isascii() and number.isdigit() and len(number) == 3
                              else "invalid_api_status")
    result = body.get("result")
    if not isinstance(result, dict):
        raise _NcmSearchError("invalid_result")
    list_key, count_key = ("playlists", "playlistCount") if kind == "playlist" else ("songs", "songCount")
    rows = result.get(list_key)
    if rows is None and result.get(count_key) in (0, "0"):
        return []
    if not isinstance(rows, list) or (not rows and result.get(count_key, 0) not in (0, "0", None)):
        raise _NcmSearchError("invalid_result")
    out = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        ident = str(item.get("id", ""))
        name = str(item.get("name") or "").strip()
        if not ident.isascii() or not ident.isdigit() or not name:
            continue
        try:
            if kind == "playlist":
                creator = item.get("creator")
                out.append({
                    "id": ident, "name": name,
                    "creator": str(creator.get("nickname") or "") if isinstance(creator, dict) else "",
                    "track_count": int(item.get("trackCount") or 0),
                })
            else:
                people = item.get("artists")
                artists = [
                    str(artist.get("name")) for artist in people
                    if isinstance(artist, dict) and artist.get("name")
                ] if isinstance(people, list) else []
                album = item.get("album")
                out.append({
                    "id": ident, "name": name, "artists": ", ".join(artists),
                    "album": str(album.get("name") or "") if isinstance(album, dict) else "",
                    "duration_ms": int(item.get("duration") or 0),
                })
        except (TypeError, ValueError, OverflowError):
            continue
        if len(out) == limit:
            break
    if rows and not out:
        raise _NcmSearchError("invalid_result")
    return out


def _netease_search_route(route: str, payload: bytes, kind: str, limit: int) -> list[dict]:
    opener = (
        urllib.request.build_opener(urllib.request.ProxyHandler({}))
        if route == "direct" else urllib.request.build_opener()
    )
    request = urllib.request.Request(_NCM_SEARCH_URL, data=payload, headers=_NCM_HEADERS)
    with opener.open(request, timeout=_NCM_SOCKET_TIMEOUT) as response:
        raw = response.read(_NCM_SEARCH_BODY_LIMIT + 1)
    if len(raw) > _NCM_SEARCH_BODY_LIMIT:
        raise _NcmSearchError("oversized_response")
    try:
        data = json.loads(raw)
    except (UnicodeError, ValueError) as exc:
        raise _NcmSearchError("invalid_response") from exc
    return _netease_search_rows(data, kind, limit)


def _netease_search_failure(exc: Exception) -> str:
    if isinstance(exc, _NcmSearchError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        return f"http_{exc.code}"
    if isinstance(exc, TimeoutError) or (
        isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, TimeoutError)
    ):
        return "timeout"
    if isinstance(exc, (urllib.error.URLError, OSError)):
        return "connection_error"
    return "request_error"


def search_netease(query: str, *, kind: str = "song", limit: int = 5) -> dict:
    """Search using the existing unauthenticated endpoint, with a bounded fallback."""
    q = (query or "").strip()
    if not q:
        raise ValueError("query is required for search")
    kind = "playlist" if kind == "playlist" else "song"
    limit = max(1, min(10, int(limit or 5)))
    search_type = "1000" if kind == "playlist" else "1"
    payload = urllib.parse.urlencode(
        {"s": q, "type": search_type, "offset": "0", "limit": str(limit)}
    ).encode("utf-8")
    started = time.monotonic()
    deadline = started + _NCM_SEARCH_DEADLINE
    hedge_at = started + min(_NCM_SEARCH_HEDGE, _NCM_SEARCH_DEADLINE)
    replies: queue.Queue = queue.Queue()
    running: set[str] = set()
    failures: dict[str, str] = {}
    slot_gate = _NCM_SEARCH_SLOTS

    def start(route: str) -> None:
        if not slot_gate.acquire(blocking=False):
            failures[route] = "busy"
            return

        def worker() -> None:
            try:
                rows = _netease_search_route(route, payload, kind, limit)
                replies.put((route, rows, None))
            except Exception as exc:
                replies.put((route, None, _netease_search_failure(exc)))
            finally:
                slot_gate.release()

        try:
            threading.Thread(target=worker, name=f"hakimi-ncm-search-{route}", daemon=True).start()
        except RuntimeError:
            slot_gate.release()
            failures[route] = "busy"
        else:
            running.add(route)

    def success(rows: list[dict]) -> dict:
        return {"status": "ok", "kind": kind, "query": q, "results": rows}

    start("direct")
    fallback_started = False
    confirmed_empty = False
    while True:
        now = time.monotonic()
        if now >= deadline:
            break
        if not fallback_started and (not running or now >= hedge_at):
            # Give direct HTTPS a short head start, but don't wait through its
            # entire socket timeout before trying the existing system route.
            start("system")
            fallback_started = True
        if not running:
            break
        wake = deadline if fallback_started else min(deadline, hedge_at)
        try:
            route, rows, failure = replies.get(timeout=max(0.0, wake - time.monotonic()))
        except queue.Empty:
            continue
        running.discard(route)
        if failure is not None:
            failures[route] = failure
        elif rows:
            return success(rows)
        else:
            confirmed_empty = True

    if confirmed_empty:
        return success([])
    for route in running:
        failures[route] = "deadline"
    values = set(failures.values())
    code = "search_timeout" if values.intersection({"timeout", "deadline"}) else "search_unavailable"
    if values == {"busy"}:
        code = "search_busy"
    logging.warning("NetEase search unavailable (%s, direct=%s, system=%s, elapsed_ms=%d)",
                    code, failures.get("direct", "n/a"), failures.get("system", "n/a"),
                    round((time.monotonic() - started) * 1000))
    return {
        "status": "error", "kind": kind, "query": q, "results": [], "error_code": code,
        "message": "网易云搜索服务暂时没有正常返回，请稍后重试",
    }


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
        playback = get_playback_status()
        running = bool(playback.get("running"))
        audio = _audio_op("get") if running else {"found": False}
        smtc = _smtc_op("status") if running else {"available": False}
        queue = _read_playing_queue(limit=8)
        return {
            "status": "ok",
            "action": "status",
            "running": running,
            "playing": bool(playback.get("playing")),
            "title": str(playback.get("title") or ""),
            "artist": str(playback.get("artist") or ""),
            "playback": playback,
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
            if found.get("status") != "ok":
                return {
                    "status": "error", "action": act, "query": query, "error_code": found.get("error_code", "search_unavailable"),
                    "message": "点歌未发出：网易云搜索暂时失败，请稍后重试",
                }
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
