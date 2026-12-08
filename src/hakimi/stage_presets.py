"""Pure scene recipes. Building a bundle never dispatches or modifies saved meters."""
from __future__ import annotations

from math import isfinite

# subject, fallback detail, achievement title, rarity, meter key/label/theme, delta
_EVENTS = {
    "clutch_save": ("残血反打", "血条只剩一线，最后一下先到了。", "血条见底，操作没底", "epic", "momentum", "赛场气势", "cyber", 12),
    "boss_kill": ("首领首杀", "最后一击落下，整支队伍才松开屏住的那口气。", "这一关，过了", "legendary", "momentum", "赛场气势", "gold", 20),
    "tragic_fail": ("最后一刀", "本来已经躲开，又往回走了半步。", "再贪一下就寄", "cursed", "pressure", "解说血压", "crimson", 15),
    "gacha_gold": ("金光破晓", "跳过键都快按下去了，屏幕突然亮成了金色。", "这一发值得回放", "legendary", "hype", "直播热度", "gold", 18),
    "gacha_salt": ("卡池歪了", "剪影很眼熟，翻过来果然也是老朋友。", "熟客又登门", "cursed", "pressure", "破防指数", "crimson", 10),
    "national_buff": ("国运具现", "指挥室把读数核对了两遍，才放出这条捷报。", "全境同享", "epic", "national_fortune", "国运值", "emerald", 16),
}
PRESET_NAMES = ("clutch_save", "boss_kill", "tragic_fail", "gacha_gold", "gacha_salt",
                "poll_bet", "national_buff", "expert_roast")


def _text(value, default="", limit=160):
    return (value.strip()[:limit] or default) if isinstance(value, str) else default


def _num(value, default):
    try:
        n = float(value)
        return n if isfinite(n) else default
    except (TypeError, ValueError, OverflowError):
        return default


def build_preset(name, **params):
    """Return a fresh bundle. Additional poll parameters: options, votes, winner, question."""
    if not isinstance(name, str) or name not in PRESET_NAMES:
        raise ValueError("Unknown stage preset: " + str(name)[:80])
    game = _text(params.get("game"), "本局", 48)
    default_subject = {"poll_bet": "下一步走哪条路", "expert_roast": "这波决策"}.get(name)
    subject = _text(params.get("subject"), default_subject or _EVENTS[name][0], 80)
    detail = _text(params.get("detail"), "", 180)
    if name == "poll_bet":
        raw = params.get("options")
        if not isinstance(raw, (tuple, list)) or len(raw) < 2:
            raw = ["稳住节奏", "主动出击"]
        votes = params.get("votes", [])
        options = []
        palette = ("#68D8FF", "#FFC76A", "#B9F28A", "#F199C8")
        for i, entry in enumerate(raw[:6]):
            entry = entry if isinstance(entry, dict) else {"label": entry}
            fallback = votes[i] if isinstance(votes, (list, tuple)) and i < len(votes) else 0
            count = int(max(0, min(10**8, _num(entry.get("votes", fallback), 0))))
            options.append(dict(label=_text(entry.get("label"), f"路线 {i+1}", 50), votes=count,
                                color=palette[i % len(palette)]))
        total = sum(o["votes"] for o in options)
        for option in options:
            option["percent"] = 100 * option["votes"] / total if total else 0
        w = _num(params.get("winner"), -1)
        winner = int(w) if w == int(w) and 0 <= w < len(options) else -1
        return {"poll": dict(question=_text(params.get("question"), subject), badge=game,
                             options=options, total_votes=total, winner=winner,
                             position="bottom_right", duration_sec=12),
                "ticker": dict(badge="路线竞猜", text=f"{game}：{detail or subject}", duration_sec=6)}
    if name == "expert_roast":
        return {"npc": dict(speaker=_text(params.get("speaker"), "战术教练"), role="复盘席",
                            text=f"{subject}：{detail or '先别看结果，把做决定前那一秒倒回去。'}",
                            avatar_text="评", accent="#9ADCFF", position="bottom_left", duration_sec=9),
                "danmaku": [dict(text=f"{game}慢镜头给一下，看看当时还有几条退路。", badge="解说席", delay_ms=600),
                            dict(text="暂停看谁都冷静，真到这一帧我先手抖。", badge="选手席", delay_ms=1800)]}
    _, fallback, title, rarity, key, label, theme, default_delta = _EVENTS[name]
    detail = detail or fallback
    delta = max(-100, min(100, _num(params.get("delta"), default_delta)))
    bundle = {"achievement": dict(title=title, subtitle=subject, badge=game, rarity=rarity,
                                  points="", position="bottom_right", duration_sec=6),
              "meter": dict(title=game, bars=[dict(key=key, label=label, relative=True,
                                                   delta=delta, theme=theme)],
                            position="top_right", duration_sec=7)}
    if name in ("boss_kill", "national_buff"):
        bundle["story"] = dict(scene_tag=game, title=subject, paragraphs=[detail], stamp=title,
                               paper_theme="parchment", position="top_left", duration_sec=9)
    else:
        bundle["danmaku"] = [dict(text=detail, badge="现场", delay_ms=250),
                             dict(text=title, badge="回放", delay_ms=1300)]
    return bundle
