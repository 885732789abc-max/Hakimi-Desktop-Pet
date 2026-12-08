"""Zero-dependency OpenAI-compatible API client for Hakimi Desktop Pet.

Supports OpenAI, Google Gemini (OpenAI-compatible endpoint), DeepSeek,
SiliconFlow, OpenRouter, local Ollama / LM Studio, and any custom OpenAI
compatible gateway — including multimodal vision (screenshots) and native
tool calling for NetEase Cloud Music (`control_music`) and the 58-game
meme/slang library (`query_game_memes`).
"""
from __future__ import annotations

import base64
import json
import logging
import urllib.error
import urllib.request
from typing import Callable

from .mcp import TOOLS as MCP_TOOLS, _STAGE_TOOLS, _dispatch_stage
from .memes import query_game_memes
from .music import control_music
from .special_modes import DEFAULT_SPECIAL_MODE

API_PRESETS = [
    ("openai", "OpenAI 官方", "https://api.openai.com/v1", "gpt-4o-mini"),
    ("gemini", "Google Gemini (OpenAI 兼容)", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash"),
    ("deepseek", "DeepSeek 深度求索", "https://api.deepseek.com/v1", "deepseek-chat"),
    ("siliconflow", "硅基流动 SiliconFlow", "https://api.siliconflow.cn/v1", "Qwen/Qwen2.5-VL-72B-Instruct"),
    ("openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "google/gemini-2.5-flash"),
    ("ollama", "本地 Ollama（免费免 Key）", "http://127.0.0.1:11434/v1", "qwen2.5:7b"),
    ("custom", "自定义 OpenAI 兼容接口", "", ""),
]

OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "query_game_memes",
            "description": (
                "Query the local 58-game Chinese danmu formula and slang library on demand. "
                "Omit game (or pass 'list') to list supported games; pass a game name/alias "
                "(e.g. '杀戮尖塔', '老头环', 'LOL') and optional scene keyword."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "game": {"type": "string", "description": "Game name or Chinese alias."},
                    "scene": {"type": "string", "description": "Optional scene keyword."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "control_music",
            "description": (
                "Control local NetEase Cloud Music safely on the user's PC: inspect status/queue, "
                "search songs or playlists, play a song or playlist, toggle play/pause, skip next/prev, "
                "or adjust NetEase Cloud Music's independent volume (0-100) and mute state."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "status", "search", "play_song", "play_playlist",
                            "play_pause", "next", "prev", "set_volume",
                            "mute", "unmute", "toggle_mute",
                        ],
                    },
                    "query": {"type": "string", "description": "Song, artist, or playlist name."},
                    "target_id": {"type": "string", "description": "Optional NetEase Cloud Music ID."},
                    "volume": {"type": "integer", "minimum": 0, "maximum": 100},
                    "kind": {"type": "string", "enum": ["song", "playlist"]},
                    "limit": {"type": "integer", "minimum": 1, "maximum": 10},
                },
                "required": ["action"],
            },
        },
    },
]


def _normalize_chat_url(base_url: str) -> str:
    url = (base_url or "").strip().rstrip("/")
    if not url:
        return ""
    if url.endswith("/chat/completions"):
        return url
    return url + "/chat/completions"


def _post_json(url: str, payload: dict, api_key: str, timeout: int = 60) -> dict:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "HakimiDesktopPet/1.0",
    }
    if api_key.strip():
        headers["Authorization"] = f"Bearer {api_key.strip()}"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {exc.code}: {err_body or exc.reason}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"网络请求失败：{exc.reason}") from exc


def _build_openai_stage_tools() -> list[dict]:
    out = []
    for tool in MCP_TOOLS:
        tname = tool.get("name")
        if tname in _STAGE_TOOLS:
            out.append({
                "type": "function",
                "function": {
                    "name": tname,
                    "description": tool.get("description", ""),
                    "parameters": tool.get("inputSchema", {"type": "object", "properties": {}}),
                },
            })
    return out


OPENAI_STAGE_TOOLS = _build_openai_stage_tools()


def _execute_local_tool(name: str, args: dict, *, on_stage_action=None) -> dict:
    try:
        if name == "query_game_memes":
            return query_game_memes(args.get("game"), args.get("scene"))
        if name == "control_music":
            return control_music(
                args.get("action"),
                query=args.get("query"),
                target_id=args.get("target_id"),
                volume=args.get("volume"),
                kind=args.get("kind") or "song",
                limit=args.get("limit") or 5,
            )
        if name in _STAGE_TOOLS:
            return _dispatch_stage(on_stage_action, _STAGE_TOOLS[name], args)
        return {"status": "error", "message": f"Unknown tool: {name}"}
    except Exception as exc:
        logging.exception("Local tool %s failed", name)
        return {"status": "error", "message": str(exc)}


def test_api_connection(base_url: str, api_key: str, model: str, timeout: int = 20) -> tuple[bool, str]:
    url = _normalize_chat_url(base_url)
    if not url:
        return False, "请先填写 API Base URL。"
    if not (model or "").strip():
        return False, "请先填写模型名称（如 gpt-4o-mini / gemini-2.5-flash / deepseek-chat）。"
    payload = {
        "model": model.strip(),
        "messages": [{"role": "user", "content": "用4个字回复：连接成功喵"}],
        "max_tokens": 32,
    }
    try:
        data = _post_json(url, payload, api_key, timeout=timeout)
        choices = data.get("choices") or []
        if choices and isinstance(choices[0], dict):
            msg = choices[0].get("message") or {}
            content = str(msg.get("content") or "").strip()
            return True, f"连接成功！模型回复：{content or 'OK'}"
        return False, "接口返回格式异常（未找到 choices）。"
    except Exception as exc:
        return False, str(exc)


class LLMClient:
    """Stateful multi-turn OpenAI-compatible chat client with tool & vision support."""

    def __init__(self, config, style_rule_getter: Callable[[], str], *, special_mode_getter=None, on_stage_action=None):
        self.config = config
        self.style_rule_getter = style_rule_getter
        self.special_mode_getter = special_mode_getter
        self.on_stage_action = on_stage_action
        self.history: list[dict] = []
        self.max_history_messages = 24

    def reset(self):
        self.history.clear()

    def is_configured(self) -> tuple[bool, str]:
        base = str(self.config["api_base_url"] or "").strip()
        model = str(self.config["api_model"] or "").strip()
        key = str(self.config["api_key"] or "").strip()
        if not base:
            return False, "尚未配置 API Base URL，右键「设置 → 聊天连接」填写即可使用喵。"
        if not model:
            return False, "尚未配置模型名称，右键「设置 → 聊天连接」填写即可使用喵。"
        is_local = ("127.0.0.1" in base) or ("localhost" in base)
        if not key and not is_local:
            return False, "尚未填写 API Key，右键「设置 → 聊天连接」填入即可和猫猫聊天喵！"
        return True, f"自接 API 已就绪（{model}）"

    def _build_system_prompt(self) -> str:
        rule = self.style_rule_getter()
        extra = (
            "\n\n【气泡指令速查】你可以在回复开头使用以下可选方括号标签控制桌宠气泡外观（会自动解析并隐藏，不显示在正文中）：\n"
            "- 气泡皮肤：[主题:aurora/cyber_night/dreamy/mint_soda/sunset_peach/sakura_mist/obsidian_gold/ocean_abyss]\n"
            "- 气泡形态：[形态:compact/card/wide]（1~15字极简吐槽用 compact，标准回复用 card，代码或长分析用 wide）\n"
            "- 情绪与特效：[喜/暖/羞/想/码/傲/皮/惊/委屈/困/提醒] [特效:stars/hearts/bolt/tears/zzz/spark/none] [心情:+0.15]\n"
            "- 内置表情包：在正文任意位置写 [emote:happy/laugh/surprised/thinking/confused/shy/moved/grumpy/sleepy/love/thumbs_up/hello]\n"
            "【本地工具】你拥有 query_game_memes（58款游戏黑话/弹幕库）和 control_music（本机网易云音乐控制）两个工具，需要时直接调用。"
        )
        special_block = ""
        if callable(self.special_mode_getter):
            try:
                sm = self.special_mode_getter()
                if sm and sm.key != DEFAULT_SPECIAL_MODE and sm.skill_prompt:
                    special_block = (
                        f"\n\n【当前已启用独立特殊模式：{sm.name}】\n"
                        f"{sm.skill_prompt}\n"
                        "（提示：在自接 API 模式下，调用完屏幕剧场工具后直接输出给主人的简短回复文本即可，无需调用 send_desktop_reply。）"
                    )
            except Exception:
                pass
        return rule + extra + special_block

    def chat(self, user_text: str, *, image: bytes | None = None) -> str:
        ok, detail = self.is_configured()
        if not ok:
            return f"[提醒][形态:card]{detail}"

        url = _normalize_chat_url(self.config["api_base_url"])
        api_key = str(self.config["api_key"] or "")
        model = str(self.config["api_model"] or "").strip()
        timeout = int(self.config["api_timeout"] or 60)

        if image:
            mime = "image/png" if image[:8] == b"\x89PNG\r\n\x1a\n" else "image/jpeg"
            b64 = base64.b64encode(image).decode("ascii")
            user_content = [
                {"type": "text", "text": user_text},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
            ]
        else:
            user_content = user_text

        messages = [{"role": "system", "content": self._build_system_prompt()}]
        messages.extend(self.history[-self.max_history_messages:])
        messages.append({"role": "user", "content": user_content})

        reply_text = ""
        use_tools = True

        for _step in range(4):
            payload = {"model": model, "messages": messages}
            if use_tools:
                payload["tools"] = OPENAI_TOOLS + (OPENAI_STAGE_TOOLS if callable(self.on_stage_action) else [])
                payload["tool_choice"] = "auto"
            try:
                data = _post_json(url, payload, api_key, timeout=timeout)
            except RuntimeError as exc:
                # Some providers / local Ollama models reject `tools`; gracefully retry once without tools
                if use_tools and ("HTTP 400" in str(exc) or "HTTP 422" in str(exc) or "tool" in str(exc).lower()):
                    logging.info("Provider rejected tools payload, retrying without tools: %s", exc)
                    use_tools = False
                    continue
                raise

            choices = data.get("choices") or []
            if not choices:
                raise RuntimeError("API 返回为空（无 choices）。")
            assistant_msg = choices[0].get("message") or {}
            tool_calls = assistant_msg.get("tool_calls") or []

            if tool_calls:
                messages.append({
                    "role": "assistant",
                    "content": assistant_msg.get("content") or "",
                    "tool_calls": tool_calls,
                })
                for tc in tool_calls:
                    fn = tc.get("function") or {}
                    fn_name = str(fn.get("name") or "")
                    raw_args = fn.get("arguments") or "{}"
                    try:
                        parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                    except (ValueError, TypeError):
                        parsed_args = {}
                    tool_res = _execute_local_tool(fn_name, parsed_args, on_stage_action=self.on_stage_action)
                    messages.append({
                        "role": "tool",
                        "tool_call_id": str(tc.get("id") or fn_name),
                        "content": json.dumps(tool_res, ensure_ascii=False),
                    })
                continue

            raw_content = assistant_msg.get("content")
            if isinstance(raw_content, list):
                reply_text = "".join(
                    str(part.get("text") or "") for part in raw_content if isinstance(part, dict)
                ).strip()
            else:
                reply_text = str(raw_content or "").strip()
            break

        if not reply_text:
            reply_text = "[想]猫猫刚才走神了，没收到有效回复喵……"

        # Save lightweight text-only turn into sliding history (don't keep huge base64 images)
        hist_user = user_text if not image else f"[附带一张屏幕截图] {user_text}"
        self.history.append({"role": "user", "content": hist_user})
        self.history.append({"role": "assistant", "content": reply_text})
        if len(self.history) > self.max_history_messages:
            self.history = self.history[-self.max_history_messages:]
        return reply_text
