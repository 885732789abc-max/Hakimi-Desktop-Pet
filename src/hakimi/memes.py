from __future__ import annotations

import json
import logging
from pathlib import Path

from .config import DATA, ROOT

BUILTIN_DIR = ROOT / "assets" / "game-memes"
USER_DIR = DATA / "game-memes"


def _norm(text: str) -> str:
    return "".join(ch.lower() for ch in str(text or "") if ch.isalnum() or "\u4e00" <= ch <= "\u9fff")


def _load_dir(folder: Path, store: dict[str, dict]):
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not data.get("name"):
                continue
            gid = str(data.get("id") or path.stem)
            data["id"] = gid
            store[gid] = data
        except (OSError, ValueError):
            logging.exception("Failed to load game memes file: %s", path)


def load_all_games() -> dict[str, dict]:
    """Load built-in per-game meme libraries, with user overrides in data/game-memes/."""
    store: dict[str, dict] = {}
    _load_dir(BUILTIN_DIR, store)
    _load_dir(USER_DIR, store)
    return store


def query_game_memes(game: str | None = None, scene: str | None = None) -> dict:
    """Query local per-game Chinese danmu rules, formulas, and slang on demand."""
    store = load_all_games()
    q = (game or "").strip()
    if not q or q.lower() in ("list", "all", "列表", "全部"):
        games = [
            {
                "id": item["id"],
                "name": item["name"],
                "category": item.get("category", ""),
                "aliases": item.get("aliases", []),
                "rule_count": len(item.get("rules", [])),
                "formula_count": len(item.get("formulas", [])),
                "slang_count": len(item.get("slang", [])),
            }
            for item in store.values()
        ]
        return {"status": "ok", "total_games": len(games), "games": games}

    nq = _norm(q)
    best = None
    best_score = 0
    for item in (store.values() if nq else ()):
        keys = [item["id"], item["name"], *(item.get("aliases") or [])]
        for key in keys:
            nk = _norm(key)
            if not nk:
                continue
            if nk == nq:
                score = 100
            elif nq in nk or nk in nq:
                score = 60 + min(len(nq), len(nk))
            else:
                continue
            if score > best_score:
                best_score = score
                best = item

    if best is None:
        return {
            "status": "not_found",
            "query": q,
            "available_games": [item["name"] for item in store.values()],
            "hint": "本地黑话库暂未收录该游戏，可快速网搜 1 次该游戏的中文弹幕/黑话后再接梗。",
        }

    rules = list(best.get("rules") or [])
    formulas = list(best.get("formulas") or [])
    slang = list(best.get("slang") or [])
    scene_q = (scene or "").strip()
    filtered = False
    if scene_q:
        ns = _norm(scene_q)
        if ns:
            matched_formulas = [
                f for f in formulas
                if ns in _norm(f.get("scene", "")) or ns in _norm(f.get("pattern", "")) or ns in _norm(f.get("note", ""))
            ]
            matched_rules = [
                r for r in rules
                if ns in _norm(r.get("rule", "")) or ns in _norm(r.get("scene", "")) or ns in _norm(r.get("examples", ""))
            ]
            if matched_formulas:
                formulas = matched_formulas
                filtered = True
            if matched_rules:
                rules = matched_rules

    return {
        "status": "ok",
        "game": best["name"],
        "id": best["id"],
        "category": best.get("category", ""),
        "aliases": best.get("aliases", []),
        "scene_filtered": filtered,
        "rules": rules,
        "formulas": formulas,
        "slang": slang,
    }
