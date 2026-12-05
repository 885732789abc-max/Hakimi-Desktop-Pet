from __future__ import annotations

import math
import re
from dataclasses import dataclass

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QLinearGradient

from .emotes import extract_inline_emotes, normalize_emote


@dataclass(frozen=True)
class BubbleTheme:
    tone: str
    top: str
    bottom: str
    border_start: str
    border_end: str
    accent: str
    accent2: str
    ink: str
    sub_ink: str
    badge_bg: str
    badge_fg: str
    glow: str
    badge_label: str
    default_motion: str
    particle: str
    dark: bool = False


# 浅色星芒琉璃系（高辨识度渐变 + 柔和双色流光边框 + 专属星芒/情绪氛围）
AURORA_THEMES: dict[str, BubbleTheme] = {
    '': BubbleTheme(
        '', '#fffdff', '#efe2ff', '#a78bfa', '#f472b6', '#7c4dff', '#ec4899',
        '#382454', '#6d578a', '#f2e7ff', '#6d39d6', '#7c4dff', '✦ 哈基米', 'notice', 'star', False,
    ),
    '喜': BubbleTheme(
        '喜', '#fff9fc', '#ffd8ec', '#f472b6', '#fbbf24', '#db2777', '#f59e0b',
        '#5b1d3d', '#8c4b6c', '#ffe4f2', '#c81e6b', '#ec4899', '♥ 开心喵', 'perk_up', 'heart', False,
    ),
    '暖': BubbleTheme(
        '暖', '#fffdf7', '#ffe7cc', '#fb923c', '#f472b6', '#d97706', '#ec4899',
        '#5c3416', '#8c6142', '#ffedd5', '#b45309', '#f59e0b', '☀ 暖心贴贴', 'content', 'warm', False,
    ),
    '羞': BubbleTheme(
        '羞', '#fff8fb', '#ffd9e8', '#fb7185', '#f9a8d4', '#e11d48', '#f472b6',
        '#5c1a30', '#8f475f', '#ffe4ee', '#be123c', '#fb7185', '✿ 害羞', 'bashful_smile', 'blush', False,
    ),
    '想': BubbleTheme(
        '想', '#f7fbff', '#dceeff', '#60a5fa', '#a78bfa', '#2563eb', '#7c3aed',
        '#1e3a5f', '#4f6d96', '#e0f0ff', '#1d4ed8', '#3b82f6', '✧ 思考中', 'head_tilt', 'spark', False,
    ),
    '码': BubbleTheme(
        '码', '#f4fcff', '#dcf5ff', '#38bdf8', '#818cf8', '#0284c7', '#6366f1',
        '#163b54', '#476f8a', '#e0f4ff', '#0369a1', '#0ea5e9', '⌘ 技术猫猫', 'attentive', 'code', False,
    ),
    '傲': BubbleTheme(
        '傲', '#fcf8ff', '#e7d0ff', '#c084fc', '#fbbf24', '#7e22ce', '#d97706',
        '#3d1963', '#6f4c94', '#efe0ff', '#6b21a8', '#9333ea', '★ 得意哼哼', 'meme_smug', 'crown', False,
    ),
    '皮': BubbleTheme(
        '皮', '#fdfaff', '#e8dcff', '#a855f7', '#22d3ee', '#7c3aed', '#06b6d4',
        '#351e59', '#67508a', '#ede5ff', '#6d28d9', '#8b5cf6', '⚡ 故障猫猫', 'double_blink', 'spark', False,
    ),
    '惊': BubbleTheme(
        '惊', '#fffcf0', '#ffe4b5', '#f59e0b', '#fb7185', '#b45309', '#e11d48',
        '#5c3408', '#8a6030', '#ffefc7', '#9a3412', '#f59e0b', '✦ 极其惊人', 'meme_shock', 'bolt', False,
    ),
    '委屈': BubbleTheme(
        '委屈', '#f6f9ff', '#dce5fa', '#818cf8', '#93c5fd', '#4f46e5', '#3b82f6',
        '#283260', '#586494', '#e3e9fc', '#4338ca', '#6366f1', '☁ 委屈巴巴', 'meme_pout', 'tear', False,
    ),
    '困': BubbleTheme(
        '困', '#f7f5ff', '#e4ddf8', '#a78bfa', '#6366f1', '#5b4bb7', '#818cf8',
        '#312759', '#61568c', '#eae4fa', '#4c3ca3', '#7c6ee6', '☾ 困困摸鱼', 'sleepy_nod', 'zzz', False,
    ),
    '提醒': BubbleTheme(
        '提醒', '#fff8f7', '#ffdcd6', '#f87171', '#fb923c', '#dc2626', '#ea580c',
        '#5c1b18', '#8c4b47', '#ffe2dd', '#b91c1c', '#ef4444', '◈ 重要提醒', 'notice', 'bolt', False,
    ),
}

# 赛博星夜深色玻璃系（深蓝星紫轻礼服 + 粉金异色瞳 + 霓虹四角星芒）
CYBER_NIGHT_THEMES: dict[str, BubbleTheme] = {
    '': BubbleTheme(
        '', '#1b1533', '#271c47', '#8b5cf6', '#f472b6', '#c4b5fd', '#f9a8d4',
        '#f4eeff', '#bfb0db', '#312359', '#e9d5ff', '#a855f7', '✦ 哈基米', 'notice', 'star', True,
    ),
    '喜': BubbleTheme(
        '喜', '#29152c', '#3b1c3c', '#f472b6', '#fbbf24', '#f9a8d4', '#fcd34d',
        '#fff0f7', '#dfb4cb', '#4a2149', '#fbcfe8', '#ec4899', '♥ 开心喵', 'perk_up', 'heart', True,
    ),
    '暖': BubbleTheme(
        '暖', '#291d19', '#3a261f', '#fb923c', '#f472b6', '#fdba74', '#f9a8d4',
        '#fff4eb', '#dec1ad', '#4b3126', '#fed7aa', '#f59e0b', '☀ 暖心贴贴', 'content', 'warm', True,
    ),
    '羞': BubbleTheme(
        '羞', '#2b1526', '#3d1c34', '#fb7185', '#f9a8d4', '#fda4af', '#fbcfe8',
        '#fff0f5', '#deb2c4', '#4d223e', '#fecdd3', '#fb7185', '✿ 害羞', 'bashful_smile', 'blush', True,
    ),
    '想': BubbleTheme(
        '想', '#132038', '#1c2f52', '#60a5fa', '#a78bfa', '#93c5fd', '#c4b5fd',
        '#ebf5ff', '#a9c5e6', '#223861', '#bfdbfe', '#3b82f6', '✧ 思考中', 'head_tilt', 'spark', True,
    ),
    '码': BubbleTheme(
        '码', '#112233', '#18324a', '#38bdf8', '#818cf8', '#7dd3fc', '#a5b4fc',
        '#e8f8ff', '#9fc7db', '#1c3c59', '#bae6fd', '#0ea5e9', '⌘ 技术猫猫', 'attentive', 'code', True,
    ),
    '傲': BubbleTheme(
        '傲', '#211438', '#331d54', '#c084fc', '#fbbf24', '#d8b4fe', '#fcd34d',
        '#f8f0ff', '#cab5e3', '#42256b', '#e9d5ff', '#a855f7', '★ 得意哼哼', 'meme_smug', 'crown', True,
    ),
    '皮': BubbleTheme(
        '皮', '#1a1636', '#242352', '#a855f7', '#22d3ee', '#c084fc', '#67e8f9',
        '#f1f0ff', '#b6b4e3', '#2d2966', '#a5f3fc', '#22d3ee', '⚡ 故障猫猫', 'double_blink', 'spark', True,
    ),
    '惊': BubbleTheme(
        '惊', '#2b2012', '#3f2d16', '#fbbf24', '#fb7185', '#fcd34d', '#fda4af',
        '#fff8e8', '#e0caa0', '#4f381b', '#fde68a', '#f59e0b', '✦ 极其惊人', 'meme_shock', 'bolt', True,
    ),
    '委屈': BubbleTheme(
        '委屈', '#171d36', '#222b4d', '#818cf8', '#93c5fd', '#a5b4fc', '#bfdbfe',
        '#eef2ff', '#aeb9de', '#2b3661', '#c7d2fe', '#6366f1', '☁ 委屈巴巴', 'meme_pout', 'tear', True,
    ),
    '困': BubbleTheme(
        '困', '#17152e', '#221f42', '#a78bfa', '#818cf8', '#c4b5fd', '#a5b4fc',
        '#f1eeff', '#b2abd9', '#2d2957', '#ddd6fe', '#7c6ee6', '☾ 困困摸鱼', 'sleepy_nod', 'zzz', True,
    ),
    '提醒': BubbleTheme(
        '提醒', '#2d151a', '#421d24', '#f87171', '#fb923c', '#fca5a5', '#fdba74',
        '#fff0f0', '#e0b0b0', '#54242d', '#fecaca', '#ef4444', '◈ 重要提醒', 'notice', 'bolt', True,
    ),
}

# 粉金梦境系（粉金异色瞳专属甜系柔光，全情绪独立适配）
DREAMY_THEMES: dict[str, BubbleTheme] = {
    '': BubbleTheme(
        '', '#fff9fc', '#ffe8f3', '#f472b6', '#fbbf24', '#d9468f', '#f59e0b',
        '#4f203f', '#845072', '#ffe6f2', '#be185d', '#f472b6', '✦ 哈基米', 'notice', 'star', False,
    ),
    '喜': BubbleTheme(
        '喜', '#fffaf7', '#ffdbe9', '#fb7185', '#fbbf24', '#db2777', '#f59e0b',
        '#5a1c3b', '#8f4d6d', '#ffe3ef', '#be185d', '#f472b6', '♥ 开心喵', 'perk_up', 'heart', False,
    ),
    '暖': BubbleTheme(
        '暖', '#fffcf5', '#ffe5d4', '#f9a8d4', '#fb923c', '#d97706', '#ec4899',
        '#5b301c', '#8f5d47', '#ffebd9', '#b45309', '#f59e0b', '☀ 暖心贴贴', 'content', 'warm', False,
    ),
    '羞': BubbleTheme(
        '羞', '#fff7fa', '#ffd4e6', '#fb7185', '#f59e0b', '#e11d48', '#f472b6',
        '#5c1831', '#914862', '#ffe0ec', '#be123c', '#fb7185', '✿ 害羞', 'bashful_smile', 'blush', False,
    ),
    '想': BubbleTheme(
        '想', '#fff9fd', '#f3e1ff', '#f472b6', '#a78bfa', '#9333ea', '#ec4899',
        '#46235c', '#7a5491', '#f6e8ff', '#7e22ce', '#c084fc', '✧ 思考中', 'head_tilt', 'spark', False,
    ),
    '码': BubbleTheme(
        '码', '#fffafd', '#f2e6ff', '#c084fc', '#fbbf24', '#7c3aed', '#d97706',
        '#3f2259', '#70518c', '#f3e8ff', '#6d28d9', '#a855f7', '⌘ 技术猫猫', 'attentive', 'code', False,
    ),
    '傲': BubbleTheme(
        '傲', '#fffaf2', '#ffe2ec', '#f472b6', '#f59e0b', '#be185d', '#d97706',
        '#541c3d', '#874f6e', '#ffe6ef', '#9d174d', '#ec4899', '★ 得意哼哼', 'meme_smug', 'crown', False,
    ),
    '皮': BubbleTheme(
        '皮', '#fff9fc', '#f8dff7', '#ec4899', '#fbbf24', '#c026d3', '#f59e0b',
        '#501b52', '#824d85', '#fae5fa', '#a21caf', '#d946ef', '⚡ 故障猫猫', 'double_blink', 'spark', False,
    ),
    '惊': BubbleTheme(
        '惊', '#fffbf0', '#ffe1cf', '#f59e0b', '#f472b6', '#c2410c', '#db2777',
        '#5c2d12', '#8e5a3d', '#ffead6', '#9a3412', '#f59e0b', '✦ 极其惊人', 'meme_shock', 'bolt', False,
    ),
    '委屈': BubbleTheme(
        '委屈', '#fff8fc', '#ebd9f5', '#c084fc', '#f9a8d4', '#7e22ce', '#db2777',
        '#462359', '#78548c', '#f2e4fa', '#6b21a8', '#a855f7', '☁ 委屈巴巴', 'meme_pout', 'tear', False,
    ),
    '困': BubbleTheme(
        '困', '#fff8fb', '#efe0f2', '#d8b4fe', '#f9a8d4', '#86198f', '#ec4899',
        '#4a2252', '#7d5285', '#f5e8f7', '#701a75', '#c084fc', '☾ 困困摸鱼', 'sleepy_nod', 'zzz', False,
    ),
    '提醒': BubbleTheme(
        '提醒', '#fff7f5', '#ffd8d8', '#f43f5e', '#f59e0b', '#e11d48', '#d97706',
        '#5e1920', '#914950', '#ffe0e0', '#be123c', '#f43f5e', '◈ 重要提醒', 'notice', 'bolt', False,
    ),
}

DREAMY_BASE_OVERRIDE = {'': DREAMY_THEMES['']}


def _mix_hex(c1: str, c2: str, ratio: float) -> str:
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = round(r1 * (1 - ratio) + r2 * ratio)
    g = round(g1 * (1 - ratio) + g2 * ratio)
    b = round(b1 * (1 - ratio) + b2 * ratio)
    return f'#{r:02x}{g:02x}{b:02x}'


def _build_skin_themes(base: BubbleTheme, *, tint_ratio: float = 0.24) -> dict[str, BubbleTheme]:
    """Generate a full 12-tone BubbleTheme palette anchored to a distinct skin aesthetic."""
    ref_map = CYBER_NIGHT_THEMES if base.dark else AURORA_THEMES
    result: dict[str, BubbleTheme] = {'': base}
    for tone, ref in ref_map.items():
        if not tone:
            continue
        if base.dark:
            top = _mix_hex(base.top, ref.accent, tint_ratio * 0.45)
            bottom = _mix_hex(base.bottom, ref.accent, tint_ratio * 0.72)
            border_start = _mix_hex(base.border_start, ref.border_start, 0.36)
            border_end = _mix_hex(base.border_end, ref.border_end, 0.42)
            accent = _mix_hex(base.accent, ref.accent, 0.35)
            accent2 = _mix_hex(base.accent2, ref.accent2, 0.35)
            badge_bg = _mix_hex(base.badge_bg, ref.badge_bg, 0.38)
            badge_fg = _mix_hex(base.badge_fg, ref.badge_fg, 0.30)
            glow = _mix_hex(base.glow, ref.glow, 0.42)
        else:
            top = _mix_hex(base.top, ref.top, 0.30)
            bottom = _mix_hex(base.bottom, ref.bottom, tint_ratio + 0.10)
            border_start = _mix_hex(base.border_start, ref.border_start, 0.36)
            border_end = _mix_hex(base.border_end, ref.border_end, 0.42)
            accent = _mix_hex(base.accent, ref.accent, 0.35)
            accent2 = _mix_hex(base.accent2, ref.accent2, 0.35)
            badge_bg = _mix_hex(base.badge_bg, ref.badge_bg, 0.38)
            badge_fg = _mix_hex(base.badge_fg, ref.badge_fg, 0.34)
            glow = _mix_hex(base.glow, ref.glow, 0.40)
        result[tone] = BubbleTheme(
            tone, top, bottom, border_start, border_end, accent, accent2,
            base.ink, base.sub_ink, badge_bg, badge_fg, glow,
            ref.badge_label, ref.default_motion, ref.particle, base.dark,
        )
    return result


# 薄荷气泡系（清透冰薄荷 + 晴空青蓝，浅色治愈系）
MINT_SODA_THEMES: dict[str, BubbleTheme] = _build_skin_themes(
    BubbleTheme(
        '', '#f4fffb', '#d4f7ea', '#2dd4bf', '#38bdf8', '#0d9488', '#0284c7',
        '#13403c', '#457570', '#d8faf0', '#0f766e', '#14b8a6', '✦ 哈基米', 'notice', 'star', False,
    ),
    tint_ratio=0.22,
)

# 落日蜜桃系（暖橘晚霞 + 珊瑚甜桃，浅色元气暖调）
SUNSET_PEACH_THEMES: dict[str, BubbleTheme] = _build_skin_themes(
    BubbleTheme(
        '', '#fffaf5', '#ffdfd0', '#fb923c', '#fb7185', '#ea580c', '#e11d48',
        '#572617', '#8c5644', '#ffe7db', '#c2410c', '#f97316', '✦ 哈基米', 'notice', 'star', False,
    ),
    tint_ratio=0.22,
)

# 樱雾奶霜系（浅樱花雾 + 丁香奶紫，柔和清甜系）
SAKURA_MIST_THEMES: dict[str, BubbleTheme] = _build_skin_themes(
    BubbleTheme(
        '', '#fff9fd', '#f4e3f5', '#f9a8d4', '#c4b5fd', '#db2777', '#8b5cf6',
        '#4b234d', '#7e5380', '#fae8f7', '#be185d', '#f472b6', '✦ 哈基米', 'notice', 'star', False,
    ),
    tint_ratio=0.22,
)

# 黑金星冕系（曜石暗夜 + 鎏金香槟，深色高奢系）
OBSIDIAN_GOLD_THEMES: dict[str, BubbleTheme] = _build_skin_themes(
    BubbleTheme(
        '', '#17141d', '#26202d', '#f5c542', '#fb923c', '#fcd34d', '#fdba74',
        '#fff9eb', '#d9cbb0', '#382e1e', '#fde68a', '#f59e0b', '✦ 哈基米', 'notice', 'star', True,
    ),
    tint_ratio=0.20,
)

# 深海极光系（深海靛蓝 + 极光青霓虹，深色冷调科技感）
OCEAN_ABYSS_THEMES: dict[str, BubbleTheme] = _build_skin_themes(
    BubbleTheme(
        '', '#0e1b2e', '#152d48', '#22d3ee', '#60a5fa', '#67e8f9', '#93c5fd',
        '#e8f8ff', '#9ec5db', '#173854', '#a5f3fc', '#06b6d4', '✦ 哈基米', 'notice', 'star', True,
    ),
    tint_ratio=0.22,
)

SKIN_THEME_TABLES: dict[str, dict[str, BubbleTheme]] = {
    'aurora': AURORA_THEMES,
    'cyber_night': CYBER_NIGHT_THEMES,
    'dreamy': DREAMY_THEMES,
    'mint_soda': MINT_SODA_THEMES,
    'sunset_peach': SUNSET_PEACH_THEMES,
    'sakura_mist': SAKURA_MIST_THEMES,
    'obsidian_gold': OBSIDIAN_GOLD_THEMES,
    'ocean_abyss': OCEAN_ABYSS_THEMES,
}

BUBBLE_SKINS = [
    ('aurora', '星芒琉璃（浅色紫粉）'),
    ('cyber_night', '赛博星夜（深色紫粉）'),
    ('dreamy', '粉金梦境（柔粉香槟）'),
    ('mint_soda', '薄荷气泡（清透冰青）'),
    ('sunset_peach', '落日蜜桃（暖橘晚霞）'),
    ('sakura_mist', '樱雾奶霜（樱粉丁香）'),
    ('obsidian_gold', '黑金星冕（曜石鎏金）'),
    ('ocean_abyss', '深海极光（靛蓝霓虹）'),
]

BUBBLE_SKIN_KEYS = tuple(k for k, _ in BUBBLE_SKINS)
DARK_SKINS = frozenset({'cyber_night', 'obsidian_gold', 'ocean_abyss'})

CHAT_DOCK_STYLES: dict[str, dict] = {
    'aurora': {
        'dark': False, 'glow_rgb': (124, 77, 255),
        'bg': ('#fffdff', '#f7eeff', '#f3e6ff'), 'border': ('#a78bfa', '#f472b6'),
        'star_rgba': (139, 92, 246, 85), 'busy_dot': '#9a5de8',
        'input_bg': 'rgba(255, 255, 255, 234)', 'input_border': '#dcc8f5', 'input_focus': '#8b5cf6',
        'input_focus_bg': '#ffffff', 'input_fg': '#3d2759', 'selection_bg': '#e9d5ff',
        'btn': ('#8b5cf6', '#ec4899'), 'btn_hover': ('#7c3aed', '#db2777'),
    },
    'cyber_night': {
        'dark': True, 'glow_rgb': (139, 92, 246),
        'bg': ('#1b1433', '#241a45', '#2e1f54'), 'border': ('#8b5cf6', '#f472b6'),
        'star_rgba': (249, 168, 212, 110), 'busy_dot': '#f472b6',
        'input_bg': 'rgba(34, 24, 62, 225)', 'input_border': 'rgba(167, 139, 250, 140)', 'input_focus': '#f472b6',
        'input_focus_bg': 'rgba(42, 30, 76, 245)', 'input_fg': '#f4eeff', 'selection_bg': '#7c4dff',
        'btn': ('#8b5cf6', '#f472b6'), 'btn_hover': ('#a78bfa', '#fbbf24'),
    },
    'dreamy': {
        'dark': False, 'glow_rgb': (236, 72, 153),
        'bg': ('#fffbfe', '#fff0f7', '#ffeedd'), 'border': ('#f472b6', '#fbbf24'),
        'star_rgba': (245, 158, 11, 95), 'busy_dot': '#ec4899',
        'input_bg': 'rgba(255, 255, 255, 232)', 'input_border': '#f5bed9', 'input_focus': '#ec4899',
        'input_focus_bg': '#ffffff', 'input_fg': '#54203e', 'selection_bg': '#fbcfe8',
        'btn': ('#ec4899', '#f59e0b'), 'btn_hover': ('#db2777', '#d97706'),
    },
    'mint_soda': {
        'dark': False, 'glow_rgb': (20, 184, 166),
        'bg': ('#f4fffb', '#e3fbf3', '#dbf4ff'), 'border': ('#2dd4bf', '#38bdf8'),
        'star_rgba': (13, 148, 136, 95), 'busy_dot': '#0d9488',
        'input_bg': 'rgba(255, 255, 255, 236)', 'input_border': '#99e6d8', 'input_focus': '#14b8a6',
        'input_focus_bg': '#ffffff', 'input_fg': '#13403c', 'selection_bg': '#ccfbf1',
        'btn': ('#14b8a6', '#0ea5e9'), 'btn_hover': ('#0d9488', '#0284c7'),
    },
    'sunset_peach': {
        'dark': False, 'glow_rgb': (249, 115, 22),
        'bg': ('#fffaf5', '#ffede3', '#ffe0d6'), 'border': ('#fb923c', '#fb7185'),
        'star_rgba': (234, 88, 12, 95), 'busy_dot': '#ea580c',
        'input_bg': 'rgba(255, 255, 255, 236)', 'input_border': '#f7c5ad', 'input_focus': '#f97316',
        'input_focus_bg': '#ffffff', 'input_fg': '#572617', 'selection_bg': '#ffedd5',
        'btn': ('#f97316', '#f43f5e'), 'btn_hover': ('#ea580c', '#e11d48'),
    },
    'sakura_mist': {
        'dark': False, 'glow_rgb': (244, 114, 182),
        'bg': ('#fff9fd', '#fbedf8', '#f3e7fa'), 'border': ('#f9a8d4', '#c4b5fd'),
        'star_rgba': (219, 39, 119, 90), 'busy_dot': '#db2777',
        'input_bg': 'rgba(255, 255, 255, 236)', 'input_border': '#ecc9e6', 'input_focus': '#f472b6',
        'input_focus_bg': '#ffffff', 'input_fg': '#4b234d', 'selection_bg': '#fce7f3',
        'btn': ('#f472b6', '#a78bfa'), 'btn_hover': ('#ec4899', '#8b5cf6'),
    },
    'obsidian_gold': {
        'dark': True, 'glow_rgb': (245, 197, 66),
        'bg': ('#17141d', '#211c27', '#2b2330'), 'border': ('#f5c542', '#fb923c'),
        'star_rgba': (252, 211, 77, 120), 'busy_dot': '#fcd34d',
        'input_bg': 'rgba(34, 29, 40, 230)', 'input_border': 'rgba(245, 197, 66, 135)', 'input_focus': '#f5c542',
        'input_focus_bg': 'rgba(46, 39, 52, 245)', 'input_fg': '#fff9eb', 'selection_bg': '#b45309',
        'btn': ('#eab308', '#f97316'), 'btn_hover': ('#facc15', '#fb923c'),
    },
    'ocean_abyss': {
        'dark': True, 'glow_rgb': (6, 182, 212),
        'bg': ('#0e1b2e', '#132640', '#183352'), 'border': ('#22d3ee', '#60a5fa'),
        'star_rgba': (103, 232, 249, 115), 'busy_dot': '#22d3ee',
        'input_bg': 'rgba(18, 38, 62, 230)', 'input_border': 'rgba(56, 189, 248, 135)', 'input_focus': '#22d3ee',
        'input_focus_bg': 'rgba(22, 48, 78, 245)', 'input_fg': '#e8f8ff', 'selection_bg': '#0284c7',
        'btn': ('#06b6d4', '#3b82f6'), 'btn_hover': ('#22d3ee', '#60a5fa'),
    },
}

SKIN_ALIASES = {
    '琉璃': 'aurora', '星芒': 'aurora', '浅色': 'aurora', 'aurora': 'aurora',
    '星夜': 'cyber_night', '赛博': 'cyber_night', '夜': 'cyber_night', '深色': 'cyber_night', 'cyber_night': 'cyber_night',
    '梦境': 'dreamy', '粉金': 'dreamy', '甜': 'dreamy', 'dreamy': 'dreamy',
    '薄荷': 'mint_soda', '薄荷气泡': 'mint_soda', '气泡': 'mint_soda', '冰青': 'mint_soda', 'mint': 'mint_soda', 'mint_soda': 'mint_soda',
    '落日': 'sunset_peach', '蜜桃': 'sunset_peach', '落日蜜桃': 'sunset_peach', '晚霞': 'sunset_peach', '暖橘': 'sunset_peach', 'peach': 'sunset_peach', 'sunset_peach': 'sunset_peach',
    '樱雾': 'sakura_mist', '樱花': 'sakura_mist', '奶霜': 'sakura_mist', '樱雾奶霜': 'sakura_mist', 'sakura': 'sakura_mist', 'sakura_mist': 'sakura_mist',
    '黑金': 'obsidian_gold', '星冕': 'obsidian_gold', '黑金星冕': 'obsidian_gold', '曜石': 'obsidian_gold', '鎏金': 'obsidian_gold', 'gold': 'obsidian_gold', 'obsidian_gold': 'obsidian_gold',
    '深海': 'ocean_abyss', '极光': 'ocean_abyss', '深海极光': 'ocean_abyss', '靛蓝': 'ocean_abyss', 'ocean': 'ocean_abyss', 'ocean_abyss': 'ocean_abyss',
}

TONE_ALIASES = {
    '喜': '喜', '开心': '喜', '乐': '喜', '好耶': '喜',
    '暖': '暖', '贴贴': '暖', '柔': '暖', '治愈': '暖',
    '羞': '羞', '害羞': '羞', '脸红': '羞', '娇': '羞',
    '想': '想', '思考': '想', '思': '想', '疑问': '想',
    '码': '码', '技术': '码', '代码': '码', '专注': '码', '开发': '码',
    '傲': '傲', '得意': '傲', '酷': '傲', '骄傲': '傲',
    '皮': '皮', '搞怪': '皮', '故障': '皮', '调皮': '皮',
    '惊': '惊', '震惊': '惊', '哇': '惊', '惊人': '惊',
    '委屈': '委屈', '哭': '委屈', '难过': '委屈', '呜': '委屈',
    '困': '困', '摸鱼': '困', '睡': '困', '晚安': '困',
    '提醒': '提醒', '警告': '提醒', '注意': '提醒', '报错': '提醒',
}

EXPR_MAP = {
    '得意': 'meme_smug', '开心': 'happy', '笑': 'happy', '傲': 'meme_smug',
    '害羞': 'bashful_smile', '羞': 'bashful_smile', '贴贴': 'content',
    '委屈': 'meme_pout', '哭': 'meme_tears', '惊': 'meme_shock', '震惊': 'meme_shock',
    '眨眼': 'double_blink', '困': 'sleepy_nod', '睡': 'sleepy_nod',
    '呆萌': 'idle', '正常': 'idle', '想': 'head_tilt', '思考': 'head_tilt',
    '专注': 'attentive', '晕': 'meme_dizzy',
    '躺平': 'meme_flop', '摆烂': 'meme_flop', '伸懒腰': 'stretch',
    '打哈欠': 'yawn', '哈欠': 'yawn', '蹭蹭': 'pat', '好奇': 'curious', '警觉': 'notice',
}

STYLE_MAP = {
    '卡片': 'card', '默认': 'card', 'card': 'card',
    '思考': 'thought', '云': 'thought', '泡泡': 'thought', '柔云': 'thought', 'thought': 'thought',
    '高亮': 'highlight', '重点': 'highlight', '星芒': 'highlight', 'highlight': 'highlight',
    '赛博': 'cyber', '星夜': 'cyber', '霓虹': 'cyber', 'cyber': 'cyber',
}

LAYOUT_MAP = {
    '弹幕': 'compact', '胶囊': 'compact', '精简': 'compact', '短': 'compact', 'compact': 'compact',
    '卡片': 'card', '标准': 'card', '默认': 'card', 'card': 'card',
    '宽卡': 'wide', '宽': 'wide', '大': 'wide', '长': 'wide', 'wide': 'wide',
}

FX_MAP = {
    '星芒': 'stars', '星星': 'stars', 'stars': 'stars',
    '爱心': 'hearts', '心': 'hearts', 'hearts': 'hearts',
    '闪电': 'bolt', '雷': 'bolt', '电': 'bolt', 'bolt': 'bolt',
    '泪滴': 'tears', '泪': 'tears', '哭': 'tears', 'tears': 'tears',
    '困': 'zzz', '睡': 'zzz', '摸鱼': 'zzz', 'zzz': 'zzz',
    '火花': 'spark', '灵感': 'spark', 'spark': 'spark',
    '无': 'none', '静默': 'none', '关': 'none', 'none': 'none',
}

TAG_TOKEN = re.compile(r'^\s*\[([^\[\]\n]{1,36})\]\s*')
HEX_COLOR = re.compile(r'^#([0-9a-fA-F]{6})$')

# 关键词自动情绪推断（仅在回复未显式指定情绪标签时触发）
_AUTO_TONE_RULES: list[tuple[str, tuple[str, ...]]] = [
    ('提醒', ('警告', '注意！', '提醒', '报错', '失败了', '异常', '小心', '危险', '别忘了', '超时')),
    ('码', ('```', 'traceback', 'exit_code', 'git ', 'python', 'pyside', 'json', 'api', '代码', '重构', '编译', '打包', '脚本', 'py_compile')),
    ('惊', ('极其惊人', '哇塞', '居然', '天哪', '离谱', '震惊', '？！', '?!', '卧槽')),
    ('委屈', ('呜呜', '委屈', '对不起', '抱歉', '猫猫错了', '难过', '嘤', 'T_T', 'QAQ')),
    ('困', ('困困', '睡觉', '晚安', '好困', '打哈欠', 'zzZ', 'zzz', '摸鱼', '歇会')),
    ('羞', ('害羞', '脸红', '才不是', '笨蛋master', '讨厌啦', '///')),
    ('傲', ('哼哼', '得意', '轻轻松松', '小菜一碟', '厉害吧', '夸猫猫', '拿捏', '稳稳当当')),
    ('皮', ('故障极其猫', '大豆包', '整活', '哈哈哈', '草', '乐死', '区喵', '典')),
    ('暖', ('辛苦啦', '贴贴', '抱抱', '别太累', '休息一下', '陪着', '暖暖', '早安', '加油')),
    ('喜', ('好耶', '太棒', '开心', '成功啦', '搞定', '完美', '哈哈', '嘻嘻', '♥', '❤')),
    ('想', ('思考', '分析', '或许', '可能', '大概', '怎么', '为什么', '？')),
]


def infer_tone(text: str) -> str:
    """Lightweight heuristic emotion detection when no explicit [tone] tag is present."""
    if not text:
        return ''
    sample = text[:320]
    lower = sample.lower()
    for tone, keywords in _AUTO_TONE_RULES:
        for kw in keywords:
            if kw in sample or kw in lower:
                return tone
    return ''


def blend_hex(base: QColor, target: QColor, ratio: float) -> str:
    r = round(base.red() * (1 - ratio) + target.red() * ratio)
    g = round(base.green() * (1 - ratio) + target.green() * ratio)
    b = round(base.blue() * (1 - ratio) + target.blue() * ratio)
    return f'#{r:02x}{g:02x}{b:02x}'


def get_theme(tone: str, skin: str = 'aurora') -> BubbleTheme:
    table = SKIN_THEME_TABLES.get(skin, AURORA_THEMES)
    return table.get(tone, table[''])


def custom_theme(hex_str: str, base: BubbleTheme) -> BubbleTheme:
    accent = QColor(hex_str)
    if base.dark:
        bg_dark = QColor('#151226')
        white = QColor('#ffffff')
        top = blend_hex(bg_dark, accent, 0.14)
        bottom = blend_hex(bg_dark, accent, 0.28)
        border_start = blend_hex(accent, white, 0.18)
        border_end = blend_hex(accent, QColor('#f472b6'), 0.35)
        badge_bg = blend_hex(bg_dark, accent, 0.36)
        badge_fg = blend_hex(white, accent, 0.25)
        ink = '#f6f2ff'
        sub_ink = blend_hex(white, accent, 0.42)
        return BubbleTheme(
            base.tone, top, bottom, border_start, border_end,
            blend_hex(accent, white, 0.25), border_end, ink, sub_ink,
            badge_bg, badge_fg, accent.name(), base.badge_label,
            base.default_motion, base.particle, True,
        )
    white = QColor('#ffffff')
    dark = QColor('#1f1530')
    top = blend_hex(white, accent, 0.05)
    bottom = blend_hex(white, accent, 0.18)
    border_start = blend_hex(white, accent, 0.58)
    border_end = blend_hex(accent, QColor('#f472b6'), 0.30)
    badge_bg = blend_hex(white, accent, 0.18)
    ink = blend_hex(dark, accent, 0.28)
    sub_ink = blend_hex(dark, accent, 0.50)
    return BubbleTheme(
        base.tone, top, bottom, border_start, border_end,
        accent.name(), border_end, ink, sub_ink,
        badge_bg, accent.name(), accent.name(), base.badge_label,
        base.default_motion, base.particle, False,
    )


def parse_reply_directives(text: str, skin: str = 'aurora') -> dict:
    """Parse optional leading [tag] directives and auto-infer emotion tone when omitted."""
    rest = text or ''
    tone = ''
    motion = ''
    style = 'card'
    layout = 'card'
    fx = ''
    emote = ''
    mood_delta = 0.0
    title = ''
    pinned = False
    color_hex = ''
    active_skin = skin or 'aurora'

    for _ in range(12):
        m = TAG_TOKEN.match(rest)
        if not m:
            break
        token = m.group(1).strip()
        consumed = False
        if token in TONE_ALIASES:
            tone = TONE_ALIASES[token]
            consumed = True
        elif token in ('常驻', '固定', 'pin', '置顶显示'):
            pinned = True
            consumed = True
        elif ':' in token or '：' in token:
            k, v = re.split(r'[:：]', token, maxsplit=1)
            k, v = k.strip(), v.strip()
            if k in ('表情', '动作', 'expr', 'mood') and v in EXPR_MAP:
                motion = EXPR_MAP[v]
                consumed = True
            elif k in ('样式', '风格', '气泡', 'style') and v.lower() in STYLE_MAP:
                style = STYLE_MAP[v.lower()]
                consumed = True
            elif k in ('形态', '大小', '布局', 'layout', 'size') and v.lower() in LAYOUT_MAP:
                layout = LAYOUT_MAP[v.lower()]
                consumed = True
            elif k in ('特效', '粒子', 'fx') and v.lower() in FX_MAP:
                fx = FX_MAP[v.lower()]
                consumed = True
            elif k in ('贴纸', 'sticker') and normalize_emote(v):
                emote = normalize_emote(v)
                consumed = True
            elif k in ('心情', 'mood_delta'):
                try:
                    mood_delta = max(-0.35, min(0.35, float(v)))
                    consumed = True
                except ValueError:
                    pass
            elif k in ('皮肤', '主题', 'skin') and v.lower() in SKIN_ALIASES:
                active_skin = SKIN_ALIASES[v.lower()]
                consumed = True
            elif k in ('标题', 'title') and v:
                title = v[:18]
                consumed = True
            elif k in ('色', '颜色', 'color') and HEX_COLOR.fullmatch(v):
                color_hex = v
                consumed = True
        if not consumed:
            break
        rest = rest[m.end():]

    body = rest.strip() or (text or '').strip()
    if not tone:
        tone = infer_tone(body)
    if style == 'cyber' and active_skin not in DARK_SKINS:
        active_skin = 'cyber_night'

    theme = get_theme(tone, active_skin)
    if color_hex:
        theme = custom_theme(color_hex, theme)

    return {
        'tone': tone,
        'skin': active_skin,
        'theme': theme,
        'motion': motion or theme.default_motion,
        'style': style,
        'layout': layout,
        'fx': fx,
        'emote': emote,
        'inline_emotes': extract_inline_emotes(body),
        'mood_delta': mood_delta,
        'title': title or theme.badge_label,
        'pinned': pinned,
        'body': body,
    }


def normalize_skin(value: str | None) -> str:
    if not isinstance(value, str):
        return ''
    return SKIN_ALIASES.get(value.strip().lower(), '')


def build_reply_with_directives(
    reply_text: str,
    *,
    tone: str | None = None,
    bubble_skin: str | None = None,
    bubble_style: str | None = None,
    bubble_layout: str | None = None,
    expr: str | None = None,
    fx: str | None = None,
    emote: str | None = None,
    mood_delta: float | None = None,
    title: str | None = None,
    color: str | None = None,
    pin: bool = False,
) -> tuple[str, dict]:
    """Attach structured bubble directives as leading tags when not already present."""
    text = (reply_text or '').strip()
    present: set[str] = set()
    rest = text
    for _ in range(12):
        m = TAG_TOKEN.match(rest)
        if not m:
            break
        token = m.group(1).strip()
        consumed = False
        if token in TONE_ALIASES:
            present.add('tone')
            consumed = True
        elif token in ('常驻', '固定', 'pin', '置顶显示'):
            present.add('pin')
            consumed = True
        elif ':' in token or '：' in token:
            k, v = re.split(r'[:：]', token, maxsplit=1)
            k, v = k.strip(), v.strip()
            if k in ('表情', '动作', 'expr', 'mood') and v in EXPR_MAP:
                present.add('expr')
                consumed = True
            elif k in ('样式', '风格', '气泡', 'style') and v.lower() in STYLE_MAP:
                present.add('style')
                consumed = True
            elif k in ('形态', '大小', '布局', 'layout', 'size') and v.lower() in LAYOUT_MAP:
                present.add('layout')
                consumed = True
            elif k in ('特效', '粒子', 'fx') and v.lower() in FX_MAP:
                present.add('fx')
                consumed = True
            elif k in ('贴纸', 'sticker') and normalize_emote(v):
                present.add('emote')
                consumed = True
            elif k in ('心情', 'mood_delta'):
                present.add('mood_delta')
                consumed = True
            elif k in ('皮肤', '主题', 'skin') and v.lower() in SKIN_ALIASES:
                present.add('skin')
                consumed = True
            elif k in ('标题', 'title') and v:
                present.add('title')
                consumed = True
            elif k in ('色', '颜色', 'color') and HEX_COLOR.fullmatch(v):
                present.add('color')
                consumed = True
        if not consumed:
            break
        rest = rest[m.end():]

    prefix: list[str] = []
    norm_skin = normalize_skin(bubble_skin)
    if norm_skin and 'skin' not in present:
        prefix.append(f'[主题:{norm_skin}]')

    if isinstance(bubble_style, str):
        norm_style = STYLE_MAP.get(bubble_style.strip().lower(), '')
        if norm_style and 'style' not in present:
            prefix.append(f'[样式:{norm_style}]')

    if isinstance(bubble_layout, str):
        norm_layout = LAYOUT_MAP.get(bubble_layout.strip().lower(), '')
        if norm_layout and 'layout' not in present:
            prefix.append(f'[形态:{norm_layout}]')

    if isinstance(tone, str):
        norm_tone = TONE_ALIASES.get(tone.strip(), '')
        if norm_tone and 'tone' not in present:
            prefix.append(f'[{norm_tone}]')

    if isinstance(expr, str):
        expr_clean = expr.strip()
        if expr_clean in EXPR_MAP and 'expr' not in present:
            prefix.append(f'[表情:{expr_clean}]')

    if isinstance(fx, str):
        norm_fx = FX_MAP.get(fx.strip().lower(), '')
        if norm_fx and 'fx' not in present:
            prefix.append(f'[特效:{norm_fx}]')

    if isinstance(emote, str):
        norm_emote = normalize_emote(emote)
        if norm_emote and 'emote' not in present:
            prefix.append(f'[贴纸:{norm_emote}]')

    if isinstance(title, str):
        title_clean = re.sub(r'[\[\]\r\n]+', '', title.strip())[:18]
        if title_clean and 'title' not in present:
            prefix.append(f'[标题:{title_clean}]')

    if isinstance(color, str):
        color_clean = color.strip()
        if HEX_COLOR.fullmatch(color_clean) and 'color' not in present:
            prefix.append(f'[色:{color_clean}]')

    if pin and 'pin' not in present:
        prefix.append('[常驻]')

    combined = ''.join(prefix) + text if prefix else text
    parsed = parse_reply_directives(combined, skin=norm_skin or 'aurora')
    effective_mood_delta = parsed['mood_delta']
    if mood_delta is not None:
        try:
            effective_mood_delta = max(-0.35, min(0.35, float(mood_delta)))
        except (TypeError, ValueError):
            pass
    meta = {
        'skin': parsed['skin'],
        'style': parsed['style'],
        'layout': parsed['layout'],
        'tone': parsed['tone'],
        'fx': parsed['fx'],
        'emote': parsed['emote'],
        'inline_emotes': parsed['inline_emotes'],
        'mood_delta': round(effective_mood_delta, 3),
        'title': parsed['title'],
        'pinned': parsed['pinned'],
    }
    return combined, meta


def mood_summary(mood: float, touch_count: int) -> tuple[str, str]:
    """Return (label, tone_key) describing the cat's current emotional mood."""
    if mood >= 0.65:
        return f'★ 超级开心 ({int((mood + 1) * 50)}%) · 摸摸 {touch_count} 次', '傲'
    if mood >= 0.25:
        return f'♥ 心情不错 ({int((mood + 1) * 50)}%) · 摸摸 {touch_count} 次', '喜'
    if mood >= -0.20:
        return f'✦ 平静悠闲 ({int((mood + 1) * 50)}%) · 摸摸 {touch_count} 次', ''
    if mood >= -0.60:
        return f'☁ 有点小情绪 ({int((mood + 1) * 50)}%) · 摸摸 {touch_count} 次', '委屈'
    return f'⚡ 气鼓鼓 ({int((mood + 1) * 50)}%) · 摸摸 {touch_count} 次', '提醒'


def draw_four_point_star(painter: QPainter, center: QPointF, radius: float, color: QColor,
                         inner_ratio: float = 0.28, rotation_deg: float = 0.0):
    """Draw a crisp 4-point cyber star (四角星芒)."""
    if radius <= 0.5 or color.alpha() <= 0:
        return
    painter.save()
    painter.translate(center)
    if rotation_deg:
        painter.rotate(rotation_deg)
    path = QPainterPath()
    inner = radius * inner_ratio
    pts = [
        QPointF(0, -radius),
        QPointF(inner, -inner),
        QPointF(radius, 0),
        QPointF(inner, inner),
        QPointF(0, radius),
        QPointF(-inner, inner),
        QPointF(-radius, 0),
        QPointF(-inner, -inner),
    ]
    path.moveTo(pts[0])
    for pt in pts[1:]:
        path.lineTo(pt)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def draw_heart(painter: QPainter, center: QPointF, size: float, color: QColor, rotation_deg: float = 0.0):
    if size <= 0.5 or color.alpha() <= 0:
        return
    painter.save()
    painter.translate(center)
    if rotation_deg:
        painter.rotate(rotation_deg)
    s = size
    path = QPainterPath()
    path.moveTo(0, s * 0.35)
    path.cubicTo(-s * 0.95, -s * 0.25, -s * 0.55, -s * 0.95, 0, -s * 0.35)
    path.cubicTo(s * 0.55, -s * 0.95, s * 0.95, -s * 0.25, 0, s * 0.35)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def draw_teardrop(painter: QPainter, center: QPointF, size: float, color: QColor):
    if size <= 0.5 or color.alpha() <= 0:
        return
    painter.save()
    painter.translate(center)
    s = size
    path = QPainterPath()
    path.moveTo(0, -s)
    path.quadTo(s * 0.85, s * 0.15, 0, s * 0.75)
    path.quadTo(-s * 0.85, s * 0.15, 0, -s)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def draw_bolt(painter: QPainter, center: QPointF, size: float, color: QColor):
    if size <= 0.5 or color.alpha() <= 0:
        return
    painter.save()
    painter.translate(center)
    s = size
    path = QPainterPath()
    path.moveTo(s * 0.15, -s)
    path.lineTo(-s * 0.55, s * 0.05)
    path.lineTo(-s * 0.05, s * 0.05)
    path.lineTo(-s * 0.25, s)
    path.lineTo(s * 0.55, -s * 0.12)
    path.lineTo(s * 0.05, -s * 0.12)
    path.closeSubpath()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(color)
    painter.drawPath(path)
    painter.restore()


def unified_bubble_path(card, tail_dir: str, tail_x: float, tail_h: float, radius: float) -> QPainterPath:
    """Build a single seamless rounded-rect + curved tail path so border and shadow never break."""
    x, y, w, h = card.x(), card.y(), card.width(), card.height()
    r = min(radius, w / 2.0, h / 2.0)
    tw = 10.0  # half width of tail base
    tx = max(x + r + tw + 4, min(x + w - r - tw - 4, tail_x))

    path = QPainterPath()
    # Start top-left after corner arc
    path.moveTo(x + r, y)
    if tail_dir == 'up':
        path.lineTo(tx - tw, y)
        path.quadTo(tx - 2.5, y - tail_h * 0.45, tx, y - tail_h)
        path.quadTo(tx + 2.5, y - tail_h * 0.45, tx + tw, y)
    path.lineTo(x + w - r, y)
    path.quadTo(x + w, y, x + w, y + r)
    path.lineTo(x + w, y + h - r)
    path.quadTo(x + w, y + h, x + w - r, y + h)
    if tail_dir == 'down':
        path.lineTo(tx + tw, y + h)
        path.quadTo(tx + 2.5, y + h + tail_h * 0.45, tx, y + h + tail_h)
        path.quadTo(tx - 2.5, y + h + tail_h * 0.45, tx - tw, y + h)
    path.lineTo(x + r, y + h)
    path.quadTo(x, y + h, x, y + h - r)
    path.lineTo(x, y + r)
    path.quadTo(x, y, x + r, y)
    path.closeSubpath()
    return path


def gradient_pen(rect, start_hex: str, end_hex: str, width: float) -> QPen:
    grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
    grad.setColorAt(0.0, QColor(start_hex))
    grad.setColorAt(1.0, QColor(end_hex))
    pen = QPen(grad, width)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen
