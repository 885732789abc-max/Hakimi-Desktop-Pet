"""Offline backend regression tests. No real user config, servers, or provider requests."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from hakimi.mailbox import Mailbox


class MailboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.box = Mailbox(Path(self.tmp.name) / 'test.db')
        self.code = self.box.rotate()

    def test_routes_keep_fifo_and_separate_images(self):
        b = self.box
        a = b.enqueue("private API", image=b"api screenshot", backend="api")
        m1 = b.enqueue("browser image", image=b"browser screenshot")
        m2 = b.enqueue("browser text")
        self.assertEqual((b.pending("api"), b.pending()), (a, m1))
        self.assertIsNone(b.pending_image(a))
        with closing(b.connect()) as db:
            self.assertIsNone(db.execute("SELECT image FROM messages WHERE id=?", (a,)).fetchone()[0])
        self.assertFalse(b.prepare_image(self.code, a))
        self.assertEqual(b.receive(self.code)["status"], "empty")
        self.assertTrue(b.prepare_image(self.code, m1))
        self.assertEqual(b.receive(self.code)["message_id"], m1)
        b.reply(self.code, m1, "first")
        self.assertEqual(b.receive(self.code)["message_id"], m2)
        self.assertIsNone(b.pending_image(m1))
        self.assertEqual(b.pending("api"), a)

    def test_direct_first_writer_wins(self):
        b = self.box
        a = b.enqueue("api", backend="api")
        gate = threading.Barrier(5)
        def write(i):
            gate.wait(5)
            return (str(i), b.deliver_direct(a, str(i))["status"])
        with ThreadPoolExecutor(5) as pool:
            results = list(pool.map(write, range(5)))
        winners = [s for s, status in results if status == "delivered"]
        self.assertEqual(winners, [b.history()[0]["reply"]])
        self.assertEqual(sum(status == "already_delivered" for _, status in results), 4)
        for unrelated in ("unknown", b.enqueue("browser")):
            with self.assertRaises(ValueError):
                b.deliver_direct(unrelated, "ignored")

    def test_recovery_keeps_mcp_drops_only_interrupted_api(self):
        b = self.box
        m = b.enqueue("MCP")
        a = b.enqueue("API", backend="api")
        self.assertEqual(b.recover_interrupted_api(), 1)
        self.assertEqual(b.recover_interrupted_api(), 0)
        self.assertEqual(b.pending(), m)
        self.assertIsNone(b.pending("api"))
        old = b.history()[-1]["reply"]
        self.assertIn("未自动重发", old)
        self.assertEqual(b.deliver_direct(a, "late")["status"], "already_delivered")
        self.assertEqual(b.history()[-1]["reply"], old)

    def test_consistent_retry_ids(self):
        b = self.box
        a = b.enqueue("api", "stable", image=b"pic", backend="api")
        self.assertEqual(a, b.enqueue("api", a, image=b"pic", backend="api"))
        for image, route in ((b"pic", "gemini_mcp"), (b"changed", "api")):
            with self.assertRaises(ValueError):
                b.enqueue("api", a, image=image, backend=route)

    def test_migration_retains_history_and_known_browser_turns(self):
        path = Path(self.tmp.name) / "old.db"
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("CREATE TABLE messages(seq INTEGER PRIMARY KEY,id TEXT UNIQUE NOT NULL,body TEXT NOT NULL,created REAL NOT NULL,claim TEXT,reply TEXT,answered REAL,image BLOB,image_digest TEXT,read_at REAL,image_session TEXT)")
            db.executemany("INSERT INTO messages(id,body,created,claim,reply,answered,image,image_session) VALUES(?,?,1,?,?,?,?,?)", [
                ("completed", "done", None, "original", 1, None, None),
                ("unknown", "unassigned", None, None, None, b"private", None),
                ("claimed", "claimed", "old-session", None, None, None, None),
                ("prepared", "image", None, None, None, b"mcp", "old-session"),
            ])
        b = Mailbox(path)
        last = {r["id"]:r["reply"] for r in b.history()}
        self.assertEqual(last["completed"], "original")
        self.assertIn("重新发送", last["unknown"])
        self.assertIsNone(b.pending_image("unknown"))
        c = b.rotate()
        self.assertEqual(b.receive(c)["message_id"], "claimed")
        b.reply(c, "claimed", "ok")
        self.assertTrue(b.prepare_image(c, "prepared"))
        self.assertEqual(b.receive(c)["message_id"], "prepared")
        # Reopening (including in the standalone MCP process) does not repeat migration.
        self.assertEqual(Mailbox(path).history(), b.history())

    def test_pending_index(self):
        with closing(self.box.connect()) as db:
            q = "SELECT id FROM messages WHERE backend=? AND answered IS NULL ORDER BY seq LIMIT 1"
            plan = [r[3] for r in db.execute("EXPLAIN QUERY PLAN " + q, ("api",))]
        self.assertTrue(any("ix_messages_pending_backend" in step for step in plan), plan)

    def test_mcp_retry_and_expiry_do_not_repeat_effects(self):
        from hakimi.mcp import respond
        b = self.box
        a = b.enqueue("【自动读屏】API", backend="api")
        m = b.enqueue("【自动读屏】MCP")
        self.assertEqual(b.receive(self.code)["message_id"], m)
        effects = []
        def deliver(turn):
            req = {"jsonrpc":"2.0","id":1,"method":"tools/call","params":{
                "name":"send_desktop_reply","arguments":{"session_code":self.code,"message_id":turn,
                "reply_text":"hello","bubble_skin":"mint_soda","persist_skin":True,"mood_delta":0.1}}}
            result = respond(req, b, on_skin_change=effects.append, on_mood_delta=effects.append)
            entry = result["result"]
            self.assertFalse(entry["isError"], entry)
            return json.loads(entry["content"][0]["text"])["status"]
        self.assertEqual(b.expire_stale_auto(-1), 1)
        self.assertEqual(b.pending("api"), a)
        self.assertEqual(deliver(m), "expired")
        self.assertEqual(effects, [])
        m = b.enqueue("normal")
        b.receive(self.code)
        self.assertEqual(deliver(m), "delivered")
        self.assertEqual(deliver(m), "already_delivered")
        self.assertEqual(effects, ["mint_soda", 0.1])

    def test_actual_bridge_does_not_dispatch_direct_turn_to_mcp(self):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QApplication
        from hakimi import bridge
        from hakimi.config import DEFAULTS
        app = QApplication.instance() or QApplication([])
        config = dict(DEFAULTS, backend_mode="api")
        entered, release, done = threading.Event(), threading.Event(), threading.Event()
        with patch.object(bridge, "DATA", Path(self.tmp.name)):
            br = bridge.DesktopConversationBridge(config)
            moods = []
            notified = threading.Event()
            def on_mood(delta):
                moods.append(delta)
                notified.set()
            br.mood_delta_requested.connect(on_mood, Qt.ConnectionType.DirectConnection)
            def fake_chat(text, *, image):
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("offline test timed out")
                return "[心情:+0.16]ok"
            br.llm.chat = fake_chat
            deliver = br.mailbox.deliver_direct
            def record(*args):
                try:
                    return deliver(*args)
                finally:
                    done.set()
            br.mailbox.deliver_direct = record
            try:
                self.assertTrue(br.send("synthetic screenshot", image=b"sample"))
                self.assertTrue(entered.wait(5))
                direct = br.pending_message()
                self.assertIsNotNone(direct)
                self.assertFalse(br.send("busy"))
                config["backend_mode"] = "gemini_mcp"
                self.assertIsNone(br.pending_message())
                self.assertTrue(br.send("local synthetic browser item"))
                m = br.pending_message()
                self.assertNotEqual(direct, m)
                self.assertEqual(br.mailbox.receive(br.mailbox.rotate())["message_id"], m)
            finally:
                release.set()
                self.assertTrue(done.wait(5))
            self.assertEqual(br.mailbox.pending(), m)
            self.assertEqual(br.mailbox.history()[0]["reply"], "[心情:+0.16]ok")
            self.assertTrue(notified.wait(5))
            self.assertEqual(moods, [0.16])
            for worker in threading.enumerate():
                if worker.name == "hakimi-api-chat":
                    worker.join(5)
                    self.assertFalse(worker.is_alive())


if __name__ == "__main__":
    unittest.main()
