from __future__ import annotations

import copy
import datetime
import json
import logging
import threading
import time
from pathlib import Path
from typing import Any

from .config import DATA, atomic_json


MAX_HISTORY_ENTRIES = 24
_GROUP_WINDOW_SEC = 18.0


def _summarize_stage_events(events: list[dict[str, Any]]) -> str:
    title = ""
    danmaku_n = 0
    tags: list[str] = []
    for ev in events:
        act = str(ev.get("action") or "")
        pl = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        if act == "bundle":
            dm = pl.get("danmaku") or pl.get("items") or []
            if isinstance(dm, list):
                danmaku_n += len(dm)
            st = pl.get("story") if isinstance(pl.get("story"), dict) else None
            sts = pl.get("stories") if isinstance(pl.get("stories"), list) else []
            if not title and st and st.get("title"):
                title = str(st["title"])
            elif not title and sts and isinstance(sts[0], dict) and sts[0].get("title"):
                title = str(sts[0]["title"])
            ach = pl.get("achievement") if isinstance(pl.get("achievement"), dict) else None
            if not title and ach and ach.get("title"):
                title = str(ach["title"])
            tk = pl.get("ticker") if isinstance(pl.get("ticker"), dict) else None
            if not title and tk and tk.get("text"):
                title = str(tk["text"])[:18]
            poll = pl.get("poll") if isinstance(pl.get("poll"), dict) else None
            if not title and poll and poll.get("question"):
                title = str(poll["question"])[:18]
            if pl.get("achievement"):
                tags.append("成就")
            if pl.get("poll"):
                tags.append("盘口")
            if pl.get("meter"):
                tags.append("仪表")
            if pl.get("npc"):
                tags.append("解说")
        elif act == "danmaku":
            dm = pl.get("items") or pl.get("danmaku") or []
            if isinstance(dm, list):
                danmaku_n += len(dm)
        elif act == "story":
            if not title and pl.get("title"):
                title = str(pl["title"])
            tags.append("剧情")
        elif act == "ticker":
            if not title and pl.get("text"):
                title = str(pl["text"])[:18]
            tags.append("快讯")
        elif act == "achievement":
            if not title and pl.get("title"):
                title = str(pl["title"])
            tags.append("成就")
        elif act == "meter":
            if not title and pl.get("title"):
                title = str(pl["title"])
            tags.append("仪表")
        elif act == "poll":
            if not title and pl.get("question"):
                title = str(pl["question"])[:18]
            tags.append("盘口")
        elif act == "npc":
            if not title and pl.get("speaker"):
                title = f"{pl['speaker']}：{str(pl.get('text') or '')[:12]}"
            tags.append("解说")
    parts: list[str] = []
    if title:
        parts.append(title[:20])
    if danmaku_n > 0:
        parts.append(f"{danmaku_n}弹幕")
    dedup_tags = list(dict.fromkeys(tags))[:2]
    if dedup_tags and not title:
        parts.append("/".join(dedup_tags))
    return " · ".join(parts) if parts else "屏幕动画演出"


def _strip_directive_prefix(text: str) -> str:
    s = (text or "").strip()
    while s.startswith("[") and "]" in s[:24]:
        end = s.find("]")
        s = s[end + 1 :].lstrip()
    return s.replace("\r", " ").replace("\n", " ").strip()


class StageHistoryStore:
    """Lightweight persistent ring buffer uniting chat replies and stage animations."""

    def __init__(self, path: Path | None = None):
        self.path = path or (DATA / "stage-history.json")
        self._lock = threading.RLock()
        self._entries: list[dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                self._entries = [e for e in raw if isinstance(e, dict) and e.get("id")][-MAX_HISTORY_ENTRIES:]
        except Exception:
            logging.debug("Could not load stage history", exc_info=True)

    def _save(self) -> None:
        try:
            atomic_json(self.path, self._entries[-MAX_HISTORY_ENTRIES:])
        except OSError:
            logging.debug("Could not persist stage history", exc_info=True)

    def record_stage(self, action: str, payload: dict[str, Any], *, message_id: str | None = None) -> None:
        act = str(action or "").strip().lower()
        if act in ("", "clear"):
            return
        now = time.time()
        event = {"action": act, "payload": copy.deepcopy(payload)}
        with self._lock:
            target = None
            if message_id:
                for entry in reversed(self._entries):
                    if entry.get("id") == message_id:
                        target = entry
                        break
            if target is None and self._entries:
                last = self._entries[-1]
                # Group consecutive stage cues emitted in the same turn
                same_turn = (now - float(last.get("ts") or 0.0)) <= _GROUP_WINDOW_SEC
                if same_turn and (not message_id or last.get("id") == message_id or not last.get("reply_text")):
                    target = last
                    if message_id and str(target.get("id", "")).startswith("stage_"):
                        target["id"] = message_id
            if target is None:
                entry_id = message_id or f"stage_{int(now * 1000)}"
                target = {
                    "id": entry_id,
                    "ts": now,
                    "reply_text": "",
                    "events": [event],
                    "summary": "",
                }
                self._entries.append(target)
                if len(self._entries) > MAX_HISTORY_ENTRIES:
                    self._entries = self._entries[-MAX_HISTORY_ENTRIES:]
            else:
                events = target.setdefault("events", [])
                if len(events) < 12:
                    events.append(event)
                target["ts"] = now
            target["summary"] = _summarize_stage_events(target.get("events") or [])
            self._save()

    def attach_reply(self, message_id: str, reply_text: str) -> None:
        text = (reply_text or "").strip()
        if not message_id or not text:
            return
        now = time.time()
        with self._lock:
            target = None
            for entry in reversed(self._entries):
                if entry.get("id") == message_id:
                    target = entry
                    break
            if target is None and self._entries:
                last = self._entries[-1]
                if (
                    str(last.get("id", "")).startswith("stage_")
                    and not last.get("reply_text")
                    and (now - float(last.get("ts") or 0.0)) <= 45.0
                ):
                    target = last
                    target["id"] = message_id
            if target is None:
                target = {
                    "id": message_id,
                    "ts": now,
                    "reply_text": text,
                    "events": [],
                    "summary": _strip_directive_prefix(text)[:22] or "哈基米回复",
                }
                self._entries.append(target)
                if len(self._entries) > MAX_HISTORY_ENTRIES:
                    self._entries = self._entries[-MAX_HISTORY_ENTRIES:]
            else:
                target["reply_text"] = text
                if not target.get("summary"):
                    target["summary"] = _strip_directive_prefix(text)[:22] or "哈基米回复"
            self._save()

    def sync_messages(self, messages: list[dict[str, Any]]) -> None:
        """Backfill recent assistant messages from mailbox history without duplicating."""
        changed = False
        with self._lock:
            by_id = {e.get("id"): e for e in self._entries}
            for msg in messages[-16:]:
                if msg.get("role") != "assistant":
                    continue
                raw_id = str(msg.get("id") or "")
                msg_id = raw_id[:-6] if raw_id.endswith(":reply") else raw_id
                text = str(msg.get("text") or "").strip()
                if not msg_id or not text:
                    continue
                existing = by_id.get(msg_id)
                if existing is not None:
                    if not existing.get("reply_text"):
                        existing["reply_text"] = text
                        changed = True
                else:
                    entry = {
                        "id": msg_id,
                        "ts": time.time(),
                        "reply_text": text,
                        "events": [],
                        "summary": _strip_directive_prefix(text)[:22] or "哈基米回复",
                    }
                    self._entries.append(entry)
                    by_id[msg_id] = entry
                    changed = True
            if len(self._entries) > MAX_HISTORY_ENTRIES:
                self._entries = self._entries[-MAX_HISTORY_ENTRIES:]
                changed = True
            if changed:
                self._save()

    def list_recent(self, limit: int = 12) -> list[dict[str, Any]]:
        """Return newest-first shallow copies for UI / menu display."""
        with self._lock:
            items = list(reversed(self._entries[-max(1, limit) :]))
            return [copy.deepcopy(e) for e in items]

    def get(self, entry_id: str) -> dict[str, Any] | None:
        with self._lock:
            for e in reversed(self._entries):
                if e.get("id") == entry_id:
                    return copy.deepcopy(e)
        return None

    def latest(self) -> dict[str, Any] | None:
        with self._lock:
            return copy.deepcopy(self._entries[-1]) if self._entries else None

    @staticmethod
    def format_menu_label(entry: dict[str, Any]) -> str:
        ts = float(entry.get("ts") or 0.0)
        hhmm = datetime.datetime.fromtimestamp(ts).strftime("%H:%M") if ts > 0 else "--:--"
        has_fx = bool(entry.get("events"))
        icon = "🎬" if has_fx else "💬"
        summary = str(entry.get("summary") or "").strip()
        if not summary:
            summary = _strip_directive_prefix(str(entry.get("reply_text") or ""))[:20] or "历史记录"
        if len(summary) > 22:
            summary = summary[:21] + "…"
        return f"{hhmm}  {icon} {summary}"
