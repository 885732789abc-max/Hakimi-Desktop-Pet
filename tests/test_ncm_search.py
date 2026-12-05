"""NetEase search regression checks: no real playback, accounts, or network."""
from __future__ import annotations

import json
import threading
import time
import unittest
from unittest.mock import patch
from urllib.error import URLError

from hakimi import music

SONG = {"id": "1234", "name": "Synthetic song", "artists": "Test Artist", "album": "", "duration_ms": 1000}
UPSTREAM_SONG = {"id": 1234, "name": "Synthetic song", "artists": [{"name": "Test Artist"}], "duration": 1000}


class SearchTests(unittest.TestCase):
    def setUp(self):
        for name, value in (
            ("_NCM_SEARCH_DEADLINE", .30), ("_NCM_SEARCH_HEDGE", .025),
            ("_NCM_SEARCH_SLOTS", threading.BoundedSemaphore(6)),
        ):
            installed = patch.object(music, name, value)
            installed.start()
            self.addCleanup(installed.stop)

    def test_well_formed_song_playlist_and_empty_shape(self):
        self.assertEqual(music._netease_search_rows(
            {"code": 200, "result": {"songCount": 1, "songs": [UPSTREAM_SONG]}}, "song", 3), [SONG])
        self.assertEqual(music._netease_search_rows(
            {"code": 200, "result": {"songCount": 0}}, "song", 3), [])
        rows = music._netease_search_rows({
            "code": 200, "result": {"playlistCount": 1, "playlists": [
                {"id": 321, "name": "Sample playlist", "creator": {"nickname": "Test"}, "trackCount": 2}
            ]}}, "playlist", 3)
        self.assertEqual(rows, [{"id": "321", "name": "Sample playlist", "creator": "Test", "track_count": 2}])

    def test_http_success_with_api_error_is_not_no_results(self):
        for value in ({"code": 503}, {"code": 200, "result": {}},
                      {"code": 200, "result": {"songs": [], "songCount": 1}},
                      {"code": 200, "result": {"songs": [{"id": "N/A", "name": "Not a result"}]}}):
            with self.subTest(value=value), self.assertRaises(music._NcmSearchError):
                music._netease_search_rows(value, "song", 5)

    def test_http_success_error_uses_existing_alternate_route(self):
        class Reply:
            def __init__(self, body): self.body = body
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self, n): return json.dumps(self.body).encode("utf-8")[:n]
        class Route:
            def __init__(self, response): self.response = response
            def open(self, req, timeout):
                self.query = req.data
                return Reply(self.response)
        direct = Route({"code": 503})
        system = Route({"code": 200, "result": {"songs": [UPSTREAM_SONG]}})
        with patch.object(music.urllib.request, "build_opener", side_effect=lambda *args: direct if args else system):
            result = music.search_netease("test song")
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["results"], [SONG])
        self.assertEqual(direct.query, system.query)

    def test_system_route_recovers_before_hung_first_route(self):
        unblock = threading.Event()
        ended = threading.Event()
        def route(name, *args):
            if name == "direct":
                unblock.wait(2)
                ended.set()
                raise TimeoutError
            return [SONG]
        try:
            with patch.object(music, "_netease_search_route", side_effect=route):
                result = music.search_netease("test song")
                self.assertEqual(result["results"], [SONG])
                self.assertFalse(ended.is_set())
        finally:
            unblock.set()
            ended.wait(1)

    def test_deadline_ends_both_slow_routes_without_saying_not_found(self):
        stop = threading.Event()
        def route(*args):
            stop.wait(2)
            raise TimeoutError
        try:
            with patch.object(music, "_netease_search_route", side_effect=route):
                with patch.object(music, "_NCM_SEARCH_DEADLINE", .065):
                    started = time.monotonic()
                    answer = music.search_netease("test song")
                    elapsed = time.monotonic() - started
            self.assertEqual((answer["status"], answer["error_code"]), ("error", "search_timeout"))
            self.assertLess(elapsed, .50)
        finally:
            stop.set()

    def test_empty_is_authoritative_only_after_valid_api_reply(self):
        def route(name, *args):
            if name == "direct": return []
            raise URLError("private connection data")
        with patch.object(music, "_netease_search_route", side_effect=route):
            self.assertEqual(music.search_netease("test song")["status"], "ok")

    def test_transport_failure_does_not_expose_url_or_cookie_or_play(self):
        reason = URLError("https://potential-private-proxy.example:1234")
        with patch.object(music, "_netease_search_route", side_effect=reason):
            with patch.object(music, "_launch_orpheus") as launch, self.assertLogs(level="WARNING") as logs:
                result = music.control_music("play_song", query="sample")
        launch.assert_not_called()
        self.assertEqual((result["status"], result["error_code"]), ("error", "search_unavailable"))
        self.assertNotIn("potential-private-proxy", json.dumps(result))
        self.assertNotIn("potential-private-proxy", str(logs.output))

    def test_no_results_never_launch_and_explicit_id_does_not_research(self):
        with patch.object(music, "search_netease", return_value={"status":"ok","results":[]}) as search:
            with patch.object(music, "_launch_orpheus", return_value={"method":"test"}) as launch:
                self.assertEqual(music.control_music("play_song", query="none")["status"], "not_found")
                launch.assert_not_called()
                self.assertEqual(music.control_music("play_song", target_id="1234")["status"], "ok")
                launch.assert_called_once_with("song","1234")
                self.assertEqual(search.call_count, 1)


if __name__ == "__main__":
    unittest.main()
