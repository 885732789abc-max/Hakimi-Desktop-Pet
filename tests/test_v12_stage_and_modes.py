from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from hakimi.llm_client import LLMClient, OPENAI_STAGE_TOOLS  # noqa: E402
from hakimi.mailbox import Mailbox  # noqa: E402
from hakimi.mcp import TOOLS, respond  # noqa: E402
from hakimi.special_modes import (  # noqa: E402
    DEFAULT_SPECIAL_MODE,
    get_special_mode,
    list_special_modes,
    normalize_special_mode,
)
from hakimi.stage_history import StageHistoryStore  # noqa: E402
from hakimi.stage_presets import PRESET_NAMES, build_preset  # noqa: E402
from hakimi.stage_protocol import MeterStateStore, normalize_stage_action  # noqa: E402


class SpecialModesTests(unittest.TestCase):
    def test_discovers_builtin_special_modes(self):
        keys = [m.key for m in list_special_modes()]
        self.assertEqual(keys[0], DEFAULT_SPECIAL_MODE)
        self.assertIn("guoyun_spire", keys)
        self.assertIn("esports_live", keys)
        self.assertIn("soulslike_chronicle", keys)

    def test_aliases_and_prompt_content(self):
        self.assertEqual(normalize_special_mode("国运尖塔"), "guoyun_spire")
        self.assertEqual(normalize_special_mode("off"), DEFAULT_SPECIAL_MODE)
        mode = get_special_mode("guoyun_spire")
        self.assertIn("play_scene_bundle", mode.skill_prompt)
        self.assertNotIn("master", mode.skill_prompt.lower())


class StageProtocolAndPresetsTests(unittest.TestCase):
    def test_all_presets_normalize_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            store = MeterStateStore(Path(td) / "stage-state.json")
            for name in PRESET_NAMES:
                bundle = build_preset(name, game="杀戮尖塔", subject="测试瞬间", detail="一费换五甲")
                normalized = normalize_stage_action("bundle", bundle, meter_store=store)
                self.assertIsInstance(normalized, dict)
                self.assertTrue(len(normalized) >= 1)

    def test_meter_delta_persists_across_calls(self):
        with tempfile.TemporaryDirectory() as td:
            store = MeterStateStore(Path(td) / "stage-state.json")
            first = normalize_stage_action(
                "meter",
                {"title": "国运监测", "bars": [{"key": "fortune", "label": "龙国国运", "delta": 12, "relative": True}]},
                meter_store=store,
            )
            second = normalize_stage_action(
                "meter",
                {"title": "国运监测", "bars": [{"key": "fortune", "label": "龙国国运", "delta": 8, "relative": True}]},
                meter_store=store,
            )
            self.assertGreater(second["bars"][0]["value"], first["bars"][0]["value"])


class McpAndApiStageIntegrationTests(unittest.TestCase):
    def test_mcp_tools_include_stage_and_exclude_nai(self):
        names = {t["name"] for t in TOOLS}
        self.assertIn("play_scene_bundle", names)
        self.assertIn("launch_danmaku", names)
        self.assertIn("show_story_bubble", names)
        self.assertIn("show_breaking_ticker", names)
        self.assertIn("trigger_game_preset", names)
        self.assertNotIn("generate_nai_image", names)

    def test_mcp_read_desktop_message_includes_special_mode(self):
        with tempfile.TemporaryDirectory() as td:
            mb = Mailbox(
                Path(td) / "mailbox.sqlite3",
                get_persona=lambda: "normal",
                get_special_mode=lambda: "guoyun_spire",
            )
            code = mb.rotate()
            mb.enqueue("测试国运尖塔", backend="gemini_mcp")
            res = respond(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "read_desktop_message", "arguments": {"session_code": code}},
                },
                mb,
            )
            payload = json.loads(res["result"]["content"][0]["text"])
            self.assertEqual(payload["status"], "message")
            self.assertEqual(payload["special_mode"], "guoyun_spire")
            self.assertIn("special_skill_prompt", payload)

    def test_mcp_stage_dispatch(self):
        with tempfile.TemporaryDirectory() as td:
            mb = Mailbox(Path(td) / "mailbox.sqlite3")
            store = MeterStateStore(Path(td) / "stage-state.json")
            dispatched = []
            res = respond(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "play_scene_bundle",
                        "arguments": {
                            "danmaku": [{"text": "这把稳了", "badge": "龙国"}],
                            "ticker": {"badge": "国运快讯", "text": "龙国选手打出防御牌！"},
                        },
                    },
                },
                mb,
                on_stage_action=lambda act, pl: (dispatched.append((act, pl)), {"status": "ok", "action": act})[1],
                meter_store=store,
            )
            self.assertFalse(res["result"]["isError"])
            self.assertEqual(len(dispatched), 1)
            self.assertEqual(dispatched[0][0], "bundle")

    def test_llm_client_injects_special_mode_and_stage_tools(self):
        client = LLMClient(
            {"api_base_url": "http://127.0.0.1:11434/v1", "api_model": "qwen2.5:7b", "api_key": "", "api_timeout": 30},
            lambda: "BASE_RULE",
            special_mode_getter=lambda: get_special_mode("guoyun_spire"),
            on_stage_action=lambda act, pl: {"status": "ok"},
        )
        prompt = client._build_system_prompt()
        self.assertIn("国运尖塔", prompt)
        tool_names = {t["function"]["name"] for t in OPENAI_STAGE_TOOLS}
        self.assertIn("play_scene_bundle", tool_names)
        self.assertIn("launch_danmaku", tool_names)

    def test_stage_history_store_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            hist = StageHistoryStore(Path(td) / "stage-history.json")
            hist.record_stage("ticker", {"badge": "国运快讯", "text": "测试播报"}, message_id="m1")
            hist.sync_messages([{"id": "m1", "body": "截屏", "reply": "[喜]太秀了喵！"}])
            recent = hist.list_recent(5)
            self.assertEqual(len(recent), 1)
            self.assertEqual(recent[0]["id"], "m1")
            self.assertIn("测试播报", StageHistoryStore.format_menu_label(recent[0]))


if __name__ == "__main__":
    unittest.main()
