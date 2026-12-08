from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path


DEFAULT_SPECIAL_MODE = "none"


@dataclass(frozen=True)
class SpecialMode:
    key: str
    name: str
    menu_label: str
    description: str
    switch_preview: str
    preview_fx: str
    auto_screen_prompt: str
    skill_prompt: str
    source_path: str = ""


NONE_MODE = SpecialMode(
    key="none",
    name="关闭（标准日常）",
    menu_label="⚪ 关闭特殊模式（标准日常）",
    description="不加载额外功能技能，仅按当前人格模式与默认自动读屏逻辑陪伴主人。",
    switch_preview="[暖][特效:stars]已关闭特殊模式，回到标准日常陪伴状态喵~",
    preview_fx="stars",
    auto_screen_prompt="",
    skill_prompt="",
)


_FALLBACK_GUOYUN_PROMPT = (
    "【特殊技能模式：国运尖塔（万倍降维直播间）】\n"
    "独立于人格模式运行：当前世界《杀戮尖塔》全人类水平下降一万倍，主人作为龙国唯一天选选手正在全球直播爬塔，"
    "每一张出牌、格挡、掉血与选牌都实时牵动龙国国运。\n"
    "每次读屏必须紧扣截图真实细节，调用 play_scene_bundle（或分别调用 launch_danmaku + show_story_bubble + show_breaking_ticker）"
    "在屏幕上同步呈现：\n"
    "1. 14~24 条 B站多轨滚动弹幕（鼠标穿透，含龙国水友/专家/海外破防/SC，分波次 delay_ms）；\n"
    "2. 1~2 张纸质质感剧情气泡（演播厅/指挥部/外媒/民间多视角细腻剧情，带朱砂印章）；\n"
    "3. 1 条国运快讯或热搜红金横幅；\n"
    "最后用 send_desktop_reply 给主人一句简短猫猫场外主持收束（遵守当前 persona_mode）。"
)


_BUILTIN_FALLBACKS: dict[str, SpecialMode] = {
    "guoyun_spire": SpecialMode(
        key="guoyun_spire",
        name="国运尖塔",
        menu_label="🏰 国运尖塔（万倍降维直播间）",
        description="尖塔整体实力下降一万倍的国运直播世界观！每次读屏用 B站滚动弹幕、纸质剧情气泡与国运快讯横幅全方位演绎剧情。",
        switch_preview="[惊][主题:obsidian_gold][样式:highlight][特效:spark]国运尖塔直播间已接通！蓝星尖塔水平暴跌一万倍，全球 70 亿观众与指挥部正在死盯主人的每一张手牌喵！",
        preview_fx="spark",
        auto_screen_prompt=(
            "【自动读屏·国运尖塔剧场】请仔细观察主人当前屏幕（尤其是《杀戮尖塔》画面中的血量、能量、手牌、遗物、意图、怪物、楼层、选牌或战局细节），"
            "严格按当前特殊模式技能《国运尖塔》执行全方位剧场演出：调用 play_scene_bundle（或分别调用 launch_danmaku + show_story_bubble + show_breaking_ticker）"
            "在屏幕上同步呈现 B站多轨弹幕、纸质质感多方剧情实录与国运快讯横幅，最后再用 send_desktop_reply 给主人一句简短主持收束。"
        ),
        skill_prompt=_FALLBACK_GUOYUN_PROMPT,
    ),
}


_FRONTMATTER_RE = re.compile(r"^---\s*\r?\n(.*?)\r?\n---\s*\r?\n?(.*)$", re.DOTALL)


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    match = _FRONTMATTER_RE.match(text.lstrip("\ufeff"))
    if not match:
        return {}, text.strip()
    raw_meta, body = match.group(1), match.group(2).strip()
    meta: dict[str, str] = {}
    for line in raw_meta.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if len(v) >= 2 and ((v[0] == '"' and v[-1] == '"') or (v[0] == "'" and v[-1] == "'")):
            v = v[1:-1]
        meta[k] = v
    return meta, body


def _load_skill_files(files: tuple[Path, ...]) -> dict[str, SpecialMode]:
    loaded: dict[str, SpecialMode] = {}
    for skill_file in files:
        try:
            raw = skill_file.read_text(encoding="utf-8")
            meta, body = _parse_frontmatter(raw)
            key = (meta.get("key") or skill_file.parent.name).strip().lower()
            if not key or key == DEFAULT_SPECIAL_MODE:
                continue
            name = (meta.get("name") or key).strip()
            menu_label = (meta.get("menu_label") or f"✨ {name}").strip()
            description = (meta.get("description") or f"独立特殊技能模式：{name}").strip()
            switch_preview = (
                meta.get("switch_preview")
                or f"[喜][特效:spark]已开启特殊模式「{name}」喵！"
            ).strip()
            preview_fx = (meta.get("preview_fx") or "spark").strip()
            auto_screen_prompt = (meta.get("auto_screen_prompt") or "").strip()
            loaded[key] = SpecialMode(
                key=key,
                name=name,
                menu_label=menu_label,
                description=description,
                switch_preview=switch_preview,
                preview_fx=preview_fx,
                auto_screen_prompt=auto_screen_prompt,
                skill_prompt=body,
                source_path=str(skill_file),
            )
        except Exception:
            logging.exception("Failed to load special mode skill: %s", skill_file)
    return loaded


def _search_roots() -> list[Path]:
    from .config import DATA, ROOT

    roots: list[Path] = [ROOT / "assets" / "special_modes"]
    user_dir = DATA / "special_modes"
    if user_dir not in roots:
        roots.append(user_dir)
    return roots


# Immutable snapshots: hot menu/receive calls perform no file I/O.  Check
# child file metadata as well as directory metadata: editing SKILL.md in place
# normally leaves its parent directory timestamp unchanged.
_catalog_lock = threading.RLock()
_catalog: tuple[SpecialMode, ...] = ()
_next_probe = 0.0
_probe_interval = 0.75
_root_cache: dict[Path, tuple[tuple[int, ...] | None, tuple[Path, ...]]] = {}
_file_cache: dict[Path, tuple[tuple[int, ...], dict[str, SpecialMode]]] = {}


def _stamp(path: Path) -> tuple[int, ...] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino


def list_special_modes() -> tuple[SpecialMode, ...]:
    global _catalog, _next_probe, _root_cache, _file_cache
    with _catalog_lock:
        now = time.monotonic()
        if _catalog and now < _next_probe:
            return _catalog
        roots = {}
        files = {}
        merged = dict(_BUILTIN_FALLBACKS)
        for root in _search_roots():
            stamp = _stamp(root)
            cached = _root_cache.get(root)
            if cached is not None and cached[0] == stamp:
                paths = cached[1]
            else:
                try:
                    # Include empty directories so adding a SKILL.md inside one
                    # is seen even when the root's mtime did not change.
                    paths = tuple(sorted(d / "SKILL.md" for d in root.iterdir() if d.is_dir())) if stamp else ()
                except OSError:
                    continue
            roots[root] = stamp, paths
            for path in paths:
                version = _stamp(path)
                if version is None:
                    continue
                entry = _file_cache.get(path)
                if entry is None or entry[0] != version:
                    entry = version, _load_skill_files((path,))
                if entry[1]:  # retry unreadable files at the next probe
                    files[path] = entry
                merged.update(entry[1])
        ordered = [NONE_MODE]
        if "guoyun_spire" in merged:
            ordered.append(merged.pop("guoyun_spire"))
        ordered.extend(merged[k] for k in sorted(merged))
        _root_cache, _file_cache = roots, files
        _catalog = tuple(ordered)
        _next_probe = now + _probe_interval
        return _catalog


def special_mode_options() -> list[tuple[str, str]]:
    return [(m.key, m.menu_label) for m in list_special_modes()]


def normalize_special_mode(key: str | None) -> str:
    if not isinstance(key, str):
        return DEFAULT_SPECIAL_MODE
    k = key.strip().lower()
    if k in ("", "none", "off", "default", "关闭"):
        return DEFAULT_SPECIAL_MODE
    valid = {m.key for m in list_special_modes()}
    if k in valid:
        return k
    aliases = {
        "国运尖塔": "guoyun_spire",
        "国运": "guoyun_spire",
        "spire": "guoyun_spire",
        "guoyun": "guoyun_spire",
    }
    mapped = aliases.get(k)
    return mapped if mapped in valid else DEFAULT_SPECIAL_MODE


def get_special_mode(key: str | None) -> SpecialMode:
    norm = normalize_special_mode(key)
    for m in list_special_modes():
        if m.key == norm:
            return m
    return NONE_MODE


def sync_special_mode_file(target_path: Path, mode_key: str | None) -> SpecialMode:
    mode = get_special_mode(mode_key)
    try:
        target_path.parent.mkdir(parents=True, exist_ok=True)
        content = mode.skill_prompt if mode.key != DEFAULT_SPECIAL_MODE else ""
        target_path.write_text(content, encoding="utf-8")
    except OSError:
        pass
    return mode
