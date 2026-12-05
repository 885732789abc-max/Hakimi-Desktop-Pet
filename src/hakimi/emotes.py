from __future__ import annotations

import html
import re
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap, QTextDocument

from .config import HOME, ROOT

# (canonical_key, filename, zh_label, aliases)
EMOTE_CATALOG: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ('happy', '01_happy.png', '开心', ('happy', '01', '01_happy', '开心', '喜', '乐', '高兴', '好耶', '欢喜', '元气')),
    ('laugh', '02_laugh.png', '偷笑', ('laugh', '02', '02_laugh', '偷笑', '笑', '坏笑', '嘻嘻', '乐子', '得意', 'smug', 'hehe', 'lol')),
    ('surprised', '03_surprised.png', '惊讶', ('surprised', '03', '03_surprised', '惊讶', '震惊', '惊', '哇', '惊人', 'shock', 'wow')),
    ('thinking', '04_thinking.png', '思考', ('thinking', '04', '04_thinking', '思考', '想', '琢磨', '沉思', 'think', 'hmm')),
    ('confused', '05_confused.png', '困惑', ('confused', '05', '05_confused', '困惑', '疑惑', '问号', '懵', 'huh', '?', '？')),
    ('shy', '06_shy.png', '害羞', ('shy', '06', '06_shy', '害羞', '羞', '脸红', '不好意思', '娇羞', 'blush')),
    ('moved', '07_moved.png', '感动落泪', ('moved', '07', '07_moved', '感动', '感动落泪', '落泪', '哭', '委屈', '呜呜', '泪目', 'cry', 'tears')),
    ('grumpy', '08_grumpy.png', '不满', ('grumpy', '08', '08_grumpy', '不满', '气鼓鼓', '生气', '嫌弃', '傲娇', '哼', 'angry', 'pout')),
    ('sleepy', '09_sleepy.png', '困倦', ('sleepy', '09', '09_sleepy', '困倦', '困', '摸鱼', '睡觉', '打哈欠', '犯困', 'zzz', 'tired')),
    ('love', '10_love.png', '爱心', ('love', '10', '10_love', '爱心', '比心', '贴贴', '喜欢', '爱', '心动', 'heart')),
    ('thumbs_up', '11_thumbs-up.png', '点赞', ('thumbs_up', 'thumbs-up', 'thumbsup', '11', '11_thumbs-up', '11_thumbs_up', '点赞', '赞', '棒', '强', '666', 'nice', 'good', 'ok')),
    ('hello', '12_hello.png', '挥手', ('hello', '12', '12_hello', '挥手', '你好', '哈喽', '嗨', '拜拜', '打招呼', 'hi', 'wave')),
)

EMOTE_KEYS: tuple[str, ...] = tuple(item[0] for item in EMOTE_CATALOG)
EMOTE_FILES: dict[str, str] = {key: filename for key, filename, _, _ in EMOTE_CATALOG}
EMOTE_LABELS: dict[str, str] = {key: label for key, _, label, _ in EMOTE_CATALOG}
EMOTE_ALIASES: dict[str, str] = {}
for _key, _filename, _label, _aliases in EMOTE_CATALOG:
    EMOTE_ALIASES[_key] = _key
    EMOTE_ALIASES[_label] = _key
    for _alias in _aliases:
        EMOTE_ALIASES[_alias.lower()] = _key

INLINE_EMOTE_RE = re.compile(
    r'\[(?:emote|表情包|贴纸|sticker)\s*[:：]\s*([^\[\]\r\n]{1,24})\]',
    re.IGNORECASE,
)
_CODE_SEGMENT_RE = re.compile(r'(```[\s\S]*?```|`[^`\r\n]+`)')


def normalize_emote(value: str | None) -> str:
    if not isinstance(value, str):
        return ''
    raw = value.strip()
    if not raw:
        return ''
    lower = raw.lower()
    if lower in EMOTE_ALIASES:
        return EMOTE_ALIASES[lower]
    normalized = lower.replace('-', '_').replace(' ', '_')
    return EMOTE_ALIASES.get(normalized, '')


def emote_path(key: str) -> Path | None:
    norm = normalize_emote(key)
    if not norm:
        return None
    filename = EMOTE_FILES[norm]
    for base in (ROOT / 'assets' / 'emotes', HOME / 'assets' / 'emotes'):
        candidate = base / filename
        if candidate.is_file():
            return candidate
    return None


@lru_cache(maxsize=64)
def _load_source_image(path_str: str) -> QImage:
    return QImage(path_str)


@lru_cache(maxsize=128)
def load_emote_image(key: str, size: int = 38, dpr: float = 2.0) -> QImage | None:
    path = emote_path(key)
    if path is None:
        return None
    src = _load_source_image(str(path))
    if src.isNull():
        return None
    clamped = max(16, min(160, int(size)))
    scale_dpr = max(1.0, min(3.0, float(dpr)))
    px = max(16, int(round(clamped * scale_dpr)))
    scaled = src.scaled(px, px, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    scaled.setDevicePixelRatio(scale_dpr)
    return scaled


def load_emote_pixmap(key: str, size: int = 56, dpr: float = 2.0) -> QPixmap | None:
    img = load_emote_image(key, size=size, dpr=dpr)
    if img is None or img.isNull():
        return None
    return QPixmap.fromImage(img)


def extract_inline_emotes(text: str) -> list[str]:
    if not text:
        return []
    found: list[str] = []
    for idx, part in enumerate(_CODE_SEGMENT_RE.split(text)):
        if idx % 2 == 1:
            continue
        for match in INLINE_EMOTE_RE.finditer(part):
            key = normalize_emote(match.group(1))
            if key:
                found.append(key)
    return found


def strip_emote_tags(text: str) -> str:
    if not text:
        return ''
    parts = _CODE_SEGMENT_RE.split(text)
    for idx in range(0, len(parts), 2):
        def _repl(match: re.Match[str]) -> str:
            return '' if normalize_emote(match.group(1)) else match.group(0)
        parts[idx] = INLINE_EMOTE_RE.sub(_repl, parts[idx])
    cleaned = ''.join(parts)
    cleaned = re.sub(r'[ \t]{2,}', ' ', cleaned)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()


def render_markdown_with_emotes(
    text: str,
    stylesheet: str,
    *,
    inline_size: int = 36,
    block_size: int = 72,
) -> tuple[str, list[str]]:
    """Render Markdown to HTML while safely embedding whitelisted hakimi-emote:// images."""
    parts = _CODE_SEGMENT_RE.split(text or '')
    tokens: list[tuple[str, str]] = []
    used: list[str] = []

    for idx in range(0, len(parts), 2):
        def _replace(match: re.Match[str]) -> str:
            key = normalize_emote(match.group(1))
            if not key or emote_path(key) is None:
                return match.group(0)
            token = f'HAKIMIEMOTETOKEN{len(tokens)}END'
            tokens.append((token, key))
            used.append(key)
            return token
        parts[idx] = INLINE_EMOTE_RE.sub(_replace, parts[idx])

    tokenized = ''.join(parts)
    doc = QTextDocument()
    if stylesheet:
        doc.setDefaultStyleSheet(stylesheet)
    doc.setMarkdown(tokenized)
    rendered = doc.toHtml()

    for token, key in tokens:
        label = html.escape(EMOTE_LABELS.get(key, key), quote=True)
        standalone_re = re.compile(
            rf'(<p[^>]*>\s*(?:<span[^>]*>\s*)?){token}((?:\s*</span>)?\s*</p>)',
        )
        block_img = (
            f'<img src="hakimi-emote://{key}?size={block_size}" '
            f'width="{block_size}" height="{block_size}" alt="{label}" '
            f'style="vertical-align: middle;" />'
        )
        inline_img = (
            f'<img src="hakimi-emote://{key}?size={inline_size}" '
            f'width="{inline_size}" height="{inline_size}" alt="{label}" '
            f'style="vertical-align: middle;" />'
        )
        rendered, count = standalone_re.subn(rf'\1{block_img}\2', rendered, count=1)
        if not count:
            rendered = rendered.replace(token, inline_img, 1)

    return rendered, used


def emote_summary_for_prompt() -> str:
    return ' / '.join(f'{key}({label})' for key, _, label, _ in EMOTE_CATALOG)
