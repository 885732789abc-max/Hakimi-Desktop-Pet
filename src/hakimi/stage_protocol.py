"""Bounded JSON protocol for stage effects. No Qt or network dependencies."""
from __future__ import annotations

import json
import math
import os
import re
import tempfile
import threading
from pathlib import Path


def _obj(x):
    if not isinstance(x, dict):
        raise ValueError("stage payload must be an object")
    return x


def _str(x, n, default=""):
    return (x[:n * 4].strip()[:n] or default) if isinstance(x, str) else default


def _required(x, n, name):
    value = _str(x, n)
    if not value:
        raise ValueError(f"{name} must be non-empty text")
    return value


def _num(x, lo, hi, default):
    try:
        value = float(x)
    except (ValueError, TypeError, OverflowError):
        return default
    return min(hi, max(lo, value)) if math.isfinite(value) else default


def _enum(x, choices):
    s = _str(x, 32).lower()
    return s if s in choices.split() else choices.split()[0]


def _color(x, fallback):
    return x if isinstance(x, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", x) else fallback


def _rows(x, limit, name, minimum=1):
    if not isinstance(x, list) or len(x) < minimum:
        raise ValueError(f"{name} requires at least {minimum} entries")
    return x[:limit]


def _card(p, positions, duration):
    return dict(position=_enum(p.get("position"), positions),
                duration_sec=_num(p.get("duration_sec"), 3.5, 40, duration))


def _story(p):
    _obj(p)
    title = _str(p.get("title"), 32)
    raw = p.get("paragraphs")
    if not isinstance(raw, list):
        raw = _str(p.get("body") or p.get("text"), 3000).splitlines()
    paragraphs = [s for x in raw[:6] if (s := _str(x, 420))]
    if not title and not paragraphs:
        raise ValueError("story requires title or body")
    result = dict(title=title, paragraphs=paragraphs,
                  paper_theme=_enum(p.get("paper_theme"), "parchment dark_ink"),
                  position=_enum(p.get("position"), "top_left bottom_left top_right bottom_right"),
                  duration_sec=_num(p.get("duration_sec"), 6, 45, 16))
    for key, limit in (("scene_tag", 28), ("stamp", 6)):
        if key in p:
            result[key] = _str(p[key], limit)
    return result


def _normalize(a, p):
    if a == "clear":
        return {"reset_meters": True} if p.get("reset_meters") is True else {}
    if a == "danmaku":
        items = []
        for row in _rows(p.get("items") or p.get("danmaku"), 48, "danmaku"):
            r = {"text": row} if isinstance(row, str) else _obj(row)
            items.append(dict(text=_required(r.get("text"), 96, "danmaku.text"),
                              badge=_str(r.get("badge"), 10), mode=_enum(r.get("mode"), "scroll top bottom"),
                              size=_enum(r.get("size"), "md sm lg"), color=_color(r.get("color"), "#FFFFFF"),
                              delay_ms=int(_num(r.get("delay_ms"), 0, 15000, 0)),
                              speed=_num(r.get("speed"), 0.55, 2, 1),
                              duration_sec=_num(r.get("duration_sec"), 2.2, 8, 4)))
        return {"items": items}
    if a == "story":
        return {"stories": [_story(s) for s in _rows(p["stories"], 3, "stories")]} if p.get("stories") else _story(p)
    if a == "ticker":
        return dict(text=_required(p.get("text"), 140, "ticker.text"), badge=_str(p.get("badge"), 12),
                    level=_enum(p.get("level"), "breaking hot world warning"),
                    duration_sec=_num(p.get("duration_sec"), 4, 30, 10))
    if a == "achievement":
        return dict(**_card(p, "bottom_right top_right bottom_left", 7),
                    title=_required(p.get("title"), 32, "achievement.title"), subtitle=_str(p.get("subtitle"), 64),
                    badge=_str(p.get("badge"), 4), rarity=_enum(p.get("rarity"), "common rare epic legendary cursed"),
                    points=_str(p.get("points"), 14))
    if a == "npc":
        return dict(**_card(p, "bottom_left bottom_right top_left top_right", 10),
                    speaker=_required(p.get("speaker"), 18, "npc.speaker"), role=_str(p.get("role"), 18),
                    text=_required(p.get("text"), 140, "npc.text"), avatar_text=_str(p.get("avatar_text"), 2),
                    accent=_color(p.get("accent"), "#22D3EE"))
    if a == "poll":
        options = []
        for i, r in enumerate(_rows(p.get("options"), 4, "poll.options", 2)):
            r = {"label": r} if isinstance(r, str) else _obj(r)
            options.append(dict(label=_required(r.get("label"), 22, "option.label"),
                                votes=int(_num(r.get("votes"), 0, 1_000_000_000, 0)),
                                color=_color(r.get("color"), ("#38BDF8", "#FB7185", "#34D399", "#FBBF24")[i])))
        total = sum(o["votes"] for o in options)
        for o in options:
            o["percent"] = 100 * o["votes"] / total if total else 0.0
        w = _num(p.get("winner"), -1, len(options), -1)
        return dict(**_card(p, "bottom_right top_right bottom_left", 10),
                    question=_required(p.get("question"), 48, "poll.question"), badge=_str(p.get("badge"), 12),
                    total_votes=total, winner=int(w) if w == int(w) and 0 <= w < len(options) else -1, options=options)
    if a == "meter":
        reset = p.get("reset_meters") is True
        bars, keys = [], set()
        for r in _rows(p.get("bars", []), 3, "meter.bars", 0 if reset else 1):
            _obj(r)
            key = _required(r.get("key") or r.get("label"), 64, "bar.key")
            if key in keys:
                raise ValueError("duplicate meter key")
            keys.add(key)
            b = dict(key=key, label=_str(r.get("label"), 16, key[:16]), display=_str(r.get("display"), 18),
                     theme=_enum(r.get("theme"), "gold crimson cyber emerald"),
                     delta=_num(r.get("delta"), -100, 100, 0))
            if r.get("relative") is True or ("delta" in r and r.get("value") is None):
                b["relative"] = True
                if "delta" not in r:
                    b["delta"] = _num(r.get("value"), -100, 100, 0)
            else:
                b["value"] = _num(r.get("value"), 0, 100, 0)
            bars.append(b)
        result = dict(**_card(p, "top_right top_left bottom_right", 8), title=_str(p.get("title"), 22), bars=bars)
        if reset:
            result["reset_meters"] = True
        return result
    if a == "bundle":
        out = {}
        if p.get("danmaku") or p.get("items"):
            out["danmaku"] = _normalize("danmaku", p)["items"]
        if p.get("stories"):
            out["stories"] = [_story(r) for r in _rows(p["stories"], 3, "bundle.stories")]
        elif "story" in p:
            out["story"] = _story(p["story"])
        for k in ("ticker", "achievement", "meter", "poll", "npc"):
            if k in p:
                out[k] = _normalize(k, _obj(p[k]))
        if not out:
            raise ValueError("bundle requires at least one channel")
        return out
    raise ValueError(f"unsupported stage action: {a}")


class MeterStateStore:
    """One store per active server. Keep up to 1024 most recently updated bars."""
    MAX_KEYS = 1024
    def __init__(self, path="data/stage-state.json"):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._cache = None

    def _load(self):
        if self._cache is None:
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))["meters"]
                if not isinstance(raw, dict):
                    raise ValueError("invalid meter data")
            except (FileNotFoundError, ValueError, KeyError, TypeError):
                raw = {}
            self._cache = {}
            for k in reversed(raw):
                if isinstance(k, str) and 0 < len(k) <= 64:
                    self._cache[k] = _num(raw[k], 0, 100, 0)
                    if len(self._cache) == self.MAX_KEYS:
                        break
            self._cache = dict(reversed(list(self._cache.items())))
        return self._cache

    def _save(self, values):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False, dir=self.path.parent,
                                             prefix=self.path.name + ".", suffix=".tmp") as f:
                tmp = f.name
                json.dump({"meters": values}, f, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp and os.path.exists(tmp):
                os.unlink(tmp)
        self._cache = values

    def reset_meters(self):
        with self._lock:
            self._save({})

    def apply(self, meter):
        with self._lock:
            reset = meter.get("reset_meters", False)
            old = self._load()
            values = {} if reset else old.copy()
            result = dict(meter)
            result.pop("reset_meters", None)
            result["bars"] = []
            for bar in meter["bars"]:
                b = dict(bar)
                relative = b.pop("relative", False)
                val = _num(values.get(b["key"], 0) + b["delta"], 0, 100, 0) if relative else b["value"]
                values.pop(b["key"], None)  # reinsert at the most-recent end
                values[b["key"]] = b["value"] = val
                result["bars"].append(b)
            while len(values) > self.MAX_KEYS:
                del values[next(iter(values))]
            if values != old or tuple(values) != tuple(old) or reset:
                self._save(values)
            return result


def normalize_stage_action(action, payload, *, meter_store=None):
    """Validate and copy before committing any state; no store means no I/O."""
    a = _str(action, 32).lower()
    result = _normalize(a, _obj({} if payload is None else payload))
    if meter_store is not None:
        if a == "clear" and result.pop("reset_meters", False):
            meter_store.reset_meters()
        elif a == "meter":
            result = meter_store.apply(result)
        elif a == "bundle" and "meter" in result:
            result["meter"] = meter_store.apply(result["meter"])
    return result
