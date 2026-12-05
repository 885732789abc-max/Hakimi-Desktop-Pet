"""Run desktop integration regressions without browser, playback or user data."""
import ctypes
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication

from hakimi import bridge, host, music, ui


class ChatMenuTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_menu_filters_gemini_actions_by_current_mode(self):
        cfg = {"backend_mode": "api"}
        with TemporaryDirectory() as directory, patch.object(bridge, "DATA", Path(directory)):
            conn = bridge.DesktopConversationBridge(cfg)
            menu_panel = ui.ChatPanel(conn, Mock())
            try:
                for mode, expect_gemini in (("api", False), ("gemini_mcp", True), ("api", False)):
                    with self.subTest(mode=mode):
                        cfg["backend_mode"] = mode
                        self.assertEqual(conn.mode, mode)
                        menu = Mock()
                        with patch.object(menu_panel.input, "createStandardContextMenu", return_value=menu):
                            menu_panel.input.customContextMenuRequested.emit(QPoint())
                        handlers = [call.args[1].__name__ for call in menu.addAction.call_args_list if hasattr(call.args[1], "__name__")]
                        self.assertIn("new_chat", handlers)
                        self.assertEqual("open_conversation" in handlers, expect_gemini)
                        self.assertEqual("open_connector" in handlers, expect_gemini)
                        menu.exec.assert_called_once()
            finally:
                menu_panel.close()
                menu_panel.answers.close()


@unittest.skipUnless(sys.platform == "win32", "Windows procedural callbacks")
class ManagedBrowserWindowTests(unittest.TestCase):
    def test_browser_lookup_ignores_other_browser_processes(self):
        windows = [(101, 81, "Chrome_WidgetWin_1"), (202, 82, "Chrome_WidgetWin_1")]
        user32 = Mock()

        def enumerate_windows(callback, _param):
            for handle, _, _ in windows:
                if not callback(handle, 0):
                    break

        def process_id(hwnd, output):
            wanted = next(pid for hwnd_id, pid, _ in windows if hwnd_id == hwnd.value)
            ctypes.cast(output, ctypes.POINTER(ctypes.c_ulong)).contents.value = wanted

        def class_name(hwnd, out, _length):
            out.value = next(cls for hwnd_id, _, cls in windows if hwnd_id == hwnd.value)

        user32.EnumWindows.side_effect = enumerate_windows
        user32.GetWindowThreadProcessId.side_effect = process_id
        user32.GetClassNameW.side_effect = class_name
        user32.GetWindowTextLengthW.return_value = 10
        user32.GetPropW.return_value = 1
        user32.SetPropW.return_value = 1
        user32.IsWindow.return_value = 1

        with TemporaryDirectory() as directory:
            identity = Path(directory) / "managed-window.txt"
            with patch.object(host, "HWND_FILE", identity), patch.object(host.ctypes, "windll", SimpleNamespace(user32=user32)):
                self.assertEqual(host._read_hidden_hwnd(), 0)
                self.assertEqual(host._read_hidden_hwnd(82), 202)
                self.assertEqual(identity.read_text(), "202")
                self.assertEqual(user32.SetPropW.call_args.args[0].value, 202)
                self.assertEqual(host._read_hidden_hwnd(999), 0)
                self.assertEqual(host._read_hidden_hwnd(82), 202)
                self.assertEqual(user32.SetPropW.call_count, 1)


class PlaybackDetectionTests(unittest.TestCase):
    def test_wasapi_first_and_smtc_fallback(self):
        fake_win = SimpleNamespace(user32=SimpleNamespace(FindWindowW=Mock(return_value=11)))
        smtc = {"available": True, "playback_status": "paused", "title": "SMTC title", "artist": ""}
        with patch.object(music, "IS_WIN", True), patch.object(music.ctypes, "windll", fake_win, create=True):
            with patch.object(music, "_get_ncm_window_track", return_value=("Window title", "Artist")):
                with patch.object(music, "_smtc_op", return_value=smtc) as media:
                    with patch.object(music, "_wasapi_cloudmusic_status", return_value={"found": True, "active": False, "peak": .02}):
                        playback = music.get_playback_status()
                    self.assertEqual((playback["source"], playback["playing"], playback["title"]), ("wasapi", True, "Window title"))
                    media.assert_not_called()
                    with patch.object(music, "_wasapi_cloudmusic_status", return_value={"found": False}):
                        playback = music.get_playback_status()
                    self.assertEqual((playback["source"], playback["playing"], playback["title"], playback["artist"]), ("smtc", False, "SMTC title", "Artist"))
