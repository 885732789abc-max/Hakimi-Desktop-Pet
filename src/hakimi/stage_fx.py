from __future__ import annotations

import logging
import math
import os
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QObject,
    QPointF,
    QRect,
    QRectF,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextOption,
)
from PySide6.QtWidgets import QApplication, QWidget

from .config import ROOT
from .platform_win import IS_WIN


_BADGE_COLORS: dict[str, tuple[str, str]] = {
    "龙国": ("#C81D25", "#FFF7E6"),
    "专家": ("#1E40AF", "#E0F2FE"),
    "指挥部": ("#991B1B", "#FEF3C7"),
    "鹰酱": ("#3730A3", "#E0E7FF"),
    "樱花": ("#9D174D", "#FCE7F3"),
    "海外": ("#4C1D95", "#EDE9FE"),
    "热搜": ("#C2410C", "#FFEDD5"),
    "SC": ("#B45309", "#FEF9C3"),
    "高能": ("#BE123C", "#FFE4E6"),
    "国运": ("#92400E", "#FEF3C7"),
}


def _active_screen_geometry() -> QRect:
    screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
    if screen is not None:
        return screen.geometry()
    return QRect(0, 0, 1920, 1080)


def _apply_click_through_window(widget: QWidget, enabled: bool = True) -> None:
    flags = (
        Qt.WindowType.FramelessWindowHint
        | Qt.WindowType.WindowStaysOnTopHint
        | Qt.WindowType.Tool
        | Qt.WindowType.WindowDoesNotAcceptFocus
        | Qt.WindowType.NoDropShadowWindowHint
    )
    if enabled:
        flags |= Qt.WindowType.WindowTransparentForInput
    widget.setWindowFlags(flags)
    widget.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
    widget.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
    widget.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, bool(enabled))


def _ensure_win_noactivate_clickthrough(widget: QWidget, enabled: bool = True) -> None:
    if not IS_WIN:
        return
    try:
        from .platform_win import user32

        hwnd = int(widget.winId())
        ex = user32.GetWindowLongW(hwnd, -20)
        # WS_EX_NOACTIVATE (0x08000000) | WS_EX_TOOLWINDOW (0x00000080)
        ex |= 0x08000000 | 0x00000080
        if enabled:
            ex |= 0x00000020  # WS_EX_TRANSPARENT
        else:
            ex &= ~0x00000020
        user32.SetWindowLongW(hwnd, -20, ex)
    except Exception:
        logging.debug("Win32 click-through setup skipped", exc_info=True)


def _clamp_color(raw: Any, default: str = "#FFFFFF") -> QColor:
    if isinstance(raw, str) and raw.strip():
        c = QColor(raw.strip())
        if c.isValid():
            return c
    return QColor(default)


from concurrent.futures import Future, ThreadPoolExecutor
from threading import Lock
from weakref import WeakValueDictionary

_PAPER_LOCK = Lock()
_PAPER_PENDING = WeakValueDictionary()


def _decode_paper_tile(key):
    # QImage is thread-safe. Never decode the archival full-resolution textures.
    for root in dict.fromkeys((ROOT, Path(__file__).resolve().parents[2])):
        tile = QImage(str(root / "assets" / "textures" / ("paper_" + key + "_tile_512.png")))
        if not tile.isNull():
            return tile
    return QImage()


def prewarm_paper_textures(theme="parchment") -> Future:
    key = "dark_ink" if theme == "dark_ink" else "parchment"
    with _PAPER_LOCK:
        pending = _PAPER_PENDING.get(key)
        if pending is None:
            pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="paper-image")
            pending = pool.submit(_decode_paper_tile, key)
            _PAPER_PENDING[key] = pending
            pool.shutdown(wait=False)
        return pending


def _release_overlay_surface(window):
    window.hide()
    # hide() alone retains the native translucent backing store. show() recreates
    # it and showEvent reapplies mouse transparency and NOACTIVATE.
    if window.testAttribute(Qt.WidgetAttribute.WA_WState_Created):
        window.destroy()


# ---------------------------------------------------------------------------
# 1. Bilibili-style Multi-Lane Click-Through Danmaku Overlay
# ---------------------------------------------------------------------------

@dataclass
class _DanmakuItem:
    text: str
    color: QColor
    mode: str = "scroll"  # scroll | top | bottom
    size: str = "md"      # sm | md | lg
    badge: str = ""
    speed: float = 190.0
    spawn_at: float = 0.0
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    lane: int = -1
    born_at: float = 0.0
    duration: float = 4.0
    active: bool = False
    pixmap: QPixmap | None = None
    alpha: float = -1.0


class _DanmakuBottomBand(QWidget):
    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        _apply_click_through_window(self)

    def showEvent(self, event):
        super().showEvent(event)
        _ensure_win_noactivate_clickthrough(self)

    def paintEvent(self, event):
        self.controller._paint_band(self, event, True)


class DanmakuOverlay(QWidget):
    """Two narrow top/bottom bands for scrolling/top/bottom danmaku overlay (100% click-through)."""

    _fonts = {}
    SIZE_PX = {"sm": 19, "md": 23, "lg": 28}

    def __init__(self, parent=None):
        super().__init__(parent)
        _apply_click_through_window(self, enabled=True)
        self._pending: list[_DanmakuItem] = []
        self._active: list[_DanmakuItem] = []
        self._last_tick = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setSingleShot(True)
        self._sprites = None
        if IS_WIN and os.environ.get("HAKIMI_NATIVE_SPRITES") == "1":
            try:
                from ._sprite_win import SpritePool
                self._sprites = SpritePool()
                QApplication.instance().aboutToQuit.connect(self._sprites.clear)
            except (ImportError, OSError, AttributeError):
                logging.getLogger(__name__).exception("Native sprite pool unavailable")
        self._bottom = _DanmakuBottomBand(self)
        self._lane_step = 38
        self._sprite_dpr = 1.0
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        super().showEvent(event)
        _ensure_win_noactivate_clickthrough(self, enabled=True)

    @classmethod
    def _font_metrics(cls, px):
        pair = cls._fonts.get(px)
        if pair is None:
            font = QFont("Microsoft YaHei UI")
            font.setPixelSize(px)
            font.setWeight(QFont.Weight.Bold)
            pair = cls._fonts[px] = (font, QFontMetrics(font))
        return pair

    def _prepare_sprite(self, item):
        px = self.SIZE_PX[item.size]
        font, fm = self._font_metrics(px)
        badge_font, bf = self._font_metrics(max(13, px - 6))
        bw = bf.horizontalAdvance(item.badge) + 12 if item.badge else 0
        offset = (bw + 7 if bw else 0) + 4
        item.width = offset + max(fm.horizontalAdvance(item.text), fm.boundingRect(item.text).width()) + 6
        item.height = max(fm.height(), bf.height() + 2 if bw else 0) + 8
        dpr = self._sprite_dpr
        pm = QPixmap(math.ceil(item.width * dpr), math.ceil(item.height * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
            if bw:
                bh = bf.height() + 2
                rect = QRectF(1, (item.height - bh) / 2, bw, bh)
                bg, fg = _BADGE_COLORS.get(item.badge, ("#1F2937", "#F8FAFC"))
                fill = QColor(bg)
                fill.setAlpha(225)
                painter.setBrush(fill)
                painter.setPen(QPen(QColor(255, 255, 255, 110), 1.0))
                painter.drawRoundedRect(rect, 5, 5)
                painter.setFont(badge_font)
                painter.setPen(QColor(fg))
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, item.badge)
            base = fm.ascent() + 3
            painter.setFont(font)
            painter.setPen(QColor(10, 10, 16, 225))
            for dx, dy in ((-1.5, 0), (1.5, 0), (0, -1.5), (0, 1.5), (1.5, 1.8)):
                painter.drawText(QPointF(offset + dx, base + dy), item.text)
            painter.setPen(item.color)
            painter.drawText(QPointF(offset, base), item.text)
        finally:
            painter.end()
        item.pixmap = pm

    def _layout_bands(self, geo):
        screen = QApplication.screenAt(geo.center()) or QApplication.primaryScreen()
        if screen is not getattr(self, "_band_screen", None):
            old = getattr(self, "_band_screen", None)
            if old is not None:
                try:
                    old.geometryChanged.disconnect(self._screen_layout_changed)
                    old.logicalDotsPerInchChanged.disconnect(self._screen_layout_changed)
                except (RuntimeError, TypeError):
                    pass  # Monitor was hot-unplugged.
            self._band_screen = screen
            if screen:
                screen.geometryChanged.connect(self._screen_layout_changed)
                screen.logicalDotsPerInchChanged.connect(self._screen_layout_changed)
        dpr = screen.devicePixelRatio() if screen else 1.0
        # Both native windows together occupy <=42% of a normal display.
        top_h = max(52, int(geo.height() * 0.26))
        bot_h = max(52, int(geo.height() * 0.16))
        margin = min(68, max(0, geo.height() // 12))
        top = QRect(geo.x(), geo.y() + margin, geo.width(), top_h)
        bot = QRect(geo.x(), geo.y() + geo.height() - margin - bot_h, geo.width(), bot_h)
        if self.geometry() != top or self._bottom.geometry() != bot or self._sprite_dpr != dpr:
            self.setGeometry(top)
            self._bottom.setGeometry(bot)
            self._sprite_dpr = dpr
            for item in self._active:
                if item.pixmap.devicePixelRatio() != dpr:
                    self._prepare_sprite(item)
                band = self._bottom if item.mode == "bottom" else self
                item.lane %= self._lane_count(band)
                self._position_lane(item, band)
            self.update()
            self._bottom.update()

    def _screen_layout_changed(self, *_):
        screen = getattr(self, "_band_screen", None)
        if screen and (self._active or self._pending):
            self._layout_bands(screen.geometry())

    def _lane_count(self, band):
        return max(1, (band.height() - 50) // self._lane_step + 1)

    def _position_lane(self, item, band):
        item.y = (max(0, band.height() - item.height) - item.lane * self._lane_step
                  if item.mode == "bottom" else item.lane * self._lane_step)
        if item.mode != "scroll":
            item.x = (band.width() - item.width)/2

    def enqueue(self, items: list[dict[str, Any]]) -> int:
        if not items:
            return 0
        geo = _active_screen_geometry()
        self._layout_bands(geo)
        now = time.monotonic()
        added = 0
        for raw in items[:48]:
            if isinstance(raw, str):
                raw = {"text": raw}
            if not isinstance(raw, dict):
                continue
            text = str(raw.get("text") or "").strip()
            if not text:
                continue
            if len(text) > 96:
                text = text[:95] + "…"
            mode = str(raw.get("mode") or "scroll").strip().lower()
            if mode not in ("scroll", "top", "bottom"):
                mode = "scroll"
            size = str(raw.get("size") or "md").strip().lower()
            if size not in self.SIZE_PX:
                size = "md"
            badge = str(raw.get("badge") or "").strip()[:10]
            color = _clamp_color(raw.get("color"), "#FFFFFF")
            delay_ms = max(0, min(15000, int(raw.get("delay_ms") or 0)))
            speed_mul = float(raw.get("speed") or 1.0)
            speed_mul = max(0.55, min(2.0, speed_mul))
            base_speed = (165.0 + min(140.0, len(text) * 4.2)) * speed_mul
            duration = max(2.2, min(8.0, float(raw.get("duration_sec") or 4.0)))
            item = _DanmakuItem(
                text=text,
                color=color,
                mode=mode,
                size=size,
                badge=badge,
                speed=base_speed,
                spawn_at=now + delay_ms / 1000.0,
                duration=duration,
            )
            self._pending.append(item)
            added += 1
        if added:
            self._tick()
        return added

    def clear_all(self) -> None:
        if self._sprites is not None:
            self._sprites.clear()
        self._pending.clear()
        self._active.clear()
        self._timer.stop()
        self.hide()
        self._bottom.hide()

    def closeEvent(self, event):
        self.clear_all()
        self._bottom.close()
        super().closeEvent(event)

    def _pick_scroll_lane(self, item: _DanmakuItem) -> int:
        num_lanes = self._lane_count(self)
        screen_w = float(self.width())
        best_lane = 0
        best_right = 1e9
        for lane in range(num_lanes):
            rightmost = -1e9
            for other in self._active:
                if other.mode == "scroll" and other.lane == lane:
                    r = other.x + other.width
                    if r > rightmost:
                        rightmost = r
            if rightmost < screen_w - 48.0:
                return lane
            if rightmost < best_right:
                best_right = rightmost
                best_lane = lane
        return best_lane

    def _pick_pinned_lane(self, mode: str) -> int:
        used = {o.lane for o in self._active if o.mode == mode}
        n = min(5, self._lane_count(self._bottom if mode == "bottom" else self))
        for lane in range(n):
            if lane not in used:
                return lane
        return random.randrange(n)

    def _activate_item(self, item: _DanmakuItem, now: float) -> None:
        item.active = True
        item.born_at = now
        self._prepare_sprite(item)
        band = self._bottom if item.mode == "bottom" else self
        if item.mode == "scroll":
            item.lane = self._pick_scroll_lane(item)
            item.x = float(self.width()) + 16
        else:
            item.lane = self._pick_pinned_lane(item.mode)
        self._position_lane(item, band)
        self._active.append(item)

    @staticmethod
    def _bounds(item):
        return QRect(math.floor(item.x)-1, math.floor(item.y)-1,
                     math.ceil(item.width)+3, math.ceil(item.height)+3)

    def _tick(self):
        from PySide6.QtGui import QRegion
        now = time.monotonic()
        if self._pending:
            waiting = []
            for item in self._pending:
                if item.spawn_at <= now:
                    self._activate_item(item, now)
                else:
                    waiting.append(item)
            self._pending = waiting
        dirty = [QRegion(), QRegion()]
        present = [False, False]
        delay = min((i.spawn_at - now for i in self._pending), default=float("inf"))
        alive = []
        for item in self._active:
            idx = int(item.mode == "bottom")
            age = now - item.born_at
            old = self._bounds(item)
            if item.mode == "scroll":
                item.x = self.width() + 16.0 - age * item.speed
                expired = item.x + item.width < 0
            else:
                expired = age >= item.duration
            if expired:
                dirty[idx] |= old
                continue
            alive.append(item)
            present[idx] = True
            alpha = min(1.0, age / 0.14)
            if item.mode != "scroll":
                alpha = min(alpha, (item.duration-age)/0.35)
            new = self._bounds(item)
            if alpha != item.alpha or old != new:
                dirty[idx] |= old.united(new)
                item.alpha = alpha
            if item.mode == "scroll" or alpha < 1:
                delay = min(delay, 0.028)
            else:
                delay = min(delay, max(0.028, item.duration - age - 0.35))
        self._active = alive
        native = self._sprites is not None and len(alive) <= self._sprites.cap
        if self._sprites is not None:
            if native:
                try:
                    d = self._sprite_dpr
                    # Qt leaves Windows monitor origins in native pixels, even
                    # when logical extents are scaled. Scale local offsets only.
                    geo = self._band_screen.geometry()
                    rows = []
                    for item in alive:
                        band = self._bottom if item.mode == "bottom" else self
                        left = geo.x() + round((band.x() - geo.x()) * d)
                        rows.append((item, left + round(item.x * d),
                                     geo.y() + round((band.y() - geo.y() + item.y) * d),
                                     left, left + round(band.width() * d)))
                    self._sprites.sync(rows)
                except (OSError, RuntimeError, ValueError, AttributeError):
                    logging.getLogger(__name__).exception("Native sprites failed; using Qt bands")
                    self._sprites.clear()
                    self._sprites = None
                    native = False
            else:
                self._sprites.clear()
        for idx, band in enumerate((self, self._bottom)):
            if present[idx] and not native:
                if not band.isVisible():
                    band.show()
                if not dirty[idx].isEmpty():
                    band.update(dirty[idx])
            elif band.isVisible():
                band.hide()
        if math.isfinite(delay):
            self._timer.start(max(1, math.ceil(delay * 1000)))
        else:
            self._timer.stop()

    def _paint_band(self, band, event, bottom):
        p = QPainter(band)
        try:
            for item in self._active:
                if (item.mode == "bottom") != bottom or not event.rect().intersects(self._bounds(item)):
                    continue
                p.setOpacity(item.alpha * 0.94)
                p.drawPixmap(QPointF(item.x, item.y), item.pixmap)
        finally:
            p.end()

    def paintEvent(self, event):
        self._paint_band(self, event, False)


# ---------------------------------------------------------------------------
# 2. Paper-Textured Story Bubble Overlay (seamless parchment / dark-ink tile textures)
# ---------------------------------------------------------------------------

@dataclass
class _StoryCard:
    title: str
    paragraphs: list[str]
    scene_tag: str = "国运尖塔 · 实况纪要"
    stamp: str = "国运战报"
    paper_theme: str = "parchment"  # parchment | dark_ink
    position: str = "top_left"      # top_left | bottom_left | top_right | bottom_right
    duration_sec: float = 16.0
    born_at: float = field(default_factory=time.monotonic)


class PaperStoryOverlay(QWidget):
    """Textured parchment / xuan-paper drama card overlay (non-blocking click-through)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        _apply_click_through_window(self, enabled=True)
        self._card: _StoryCard | None = None
        self._queue: list[_StoryCard] = []
        self._sheet = None
        self._sheet_key = None
        self._tile_future = None
        self._static = False
        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS for crisp fade & progress bar
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        super().showEvent(event)
        _ensure_win_noactivate_clickthrough(self, enabled=True)

    def enqueue_story(self, payload: dict[str, Any]) -> bool:
        title = str(payload.get("title") or "").strip()
        raw_paras = payload.get("paragraphs")
        paragraphs: list[str] = []
        if isinstance(raw_paras, list):
            paragraphs = [str(p).strip() for p in raw_paras if str(p).strip()]
        elif isinstance(payload.get("body"), str) and payload["body"].strip():
            paragraphs = [p.strip() for p in payload["body"].splitlines() if p.strip()]
        elif isinstance(payload.get("text"), str) and payload["text"].strip():
            paragraphs = [p.strip() for p in payload["text"].splitlines() if p.strip()]
        if not title and not paragraphs:
            return False
        if not title:
            title = "尖塔实时战报"
        scene_tag = str(payload.get("scene_tag") or "国运尖塔 · 实况纪要").strip()[:28]
        stamp = str(payload.get("stamp") or "国运战报").strip()[:6]
        paper_theme = str(payload.get("paper_theme") or "parchment").strip().lower()
        if paper_theme not in ("parchment", "dark_ink"):
            paper_theme = "parchment"
        position = str(payload.get("position") or "top_left").strip().lower()
        if position not in ("top_left", "bottom_left", "top_right", "bottom_right"):
            position = "top_left"
        duration_sec = max(6.0, min(45.0, float(payload.get("duration_sec") or 16.0)))
        card = _StoryCard(
            title=title[:32],
            paragraphs=paragraphs[:6],
            scene_tag=scene_tag,
            stamp=stamp,
            paper_theme=paper_theme,
            position=position,
            duration_sec=duration_sec,
        )
        if self._card is None:
            self._activate_card(card)
        else:
            if len(self._queue) >= 3:
                self._queue.pop(0)
            self._queue.append(card)
        return True

    def clear_all(self) -> None:
        self._card = None
        self._sheet = self._sheet_key = self._tile_future = None
        self._queue.clear()
        self._timer.stop()
        _release_overlay_surface(self)

    def _measure_card_size(self, card: _StoryCard) -> tuple[int, int]:
        card_w = 430
        inner_w = card_w - 56
        title_font = QFont("KaiTi")
        title_font.setPixelSize(21)
        title_font.setWeight(QFont.Weight.Bold)
        body_font = QFont("Microsoft YaHei UI")
        body_font.setPixelSize(14)

        tfm = QFontMetrics(title_font)
        bfm = QFontMetrics(body_font)

        # Header height: scene_tag + title + divider
        title_rect = tfm.boundingRect(0, 0, inner_w - 64, 90, Qt.TextFlag.TextWordWrap, card.title)
        total_h = 26 + 22 + title_rect.height() + 18

        for p in card.paragraphs:
            r = bfm.boundingRect(0, 0, inner_w, 600, Qt.TextFlag.TextWordWrap, p)
            # Add extra breathing room for ~1.35x readability
            lines = max(1, int(math.ceil(r.height() / max(1, bfm.height()))))
            total_h += lines * int(bfm.height() * 1.32) + 10

        total_h += 28
        return card_w, max(170, min(620, total_h))

    def _activate_card(self, card: _StoryCard) -> None:
        card.born_at = time.monotonic()
        self._card = card
        card_w, card_h = self._measure_card_size(card)
        pad = 16  # drop shadow margin
        win_w, win_h = card_w + pad * 2, card_h + pad * 2
        geo = _active_screen_geometry()
        margin_x = 24
        margin_top = 74  # leave clean room for breaking ticker
        margin_bottom = 64

        if card.position == "top_right":
            x = geo.right() - win_w - margin_x
            y = geo.top() + margin_top
        elif card.position == "bottom_left":
            x = geo.left() + margin_x
            y = geo.bottom() - win_h - margin_bottom
        elif card.position == "bottom_right":
            x = geo.right() - win_w - margin_x
            y = geo.bottom() - win_h - margin_bottom
        else:  # top_left
            x = geo.left() + margin_x
            y = geo.top() + margin_top

        self.setGeometry(x, y, win_w, win_h)
        self._static = False
        self._timer.setInterval(33)
        self._ensure_sheet(card)
        if not self.isVisible():
            self.show()
            _ensure_win_noactivate_clickthrough(self, enabled=True)
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _tick(self) -> None:
        if self._card is None:
            self._timer.stop()
            self.hide()
            return
        age = time.monotonic() - self._card.born_at
        if age >= self._card.duration_sec:
            if self._queue:
                self._activate_card(self._queue.pop(0))
            else:
                self.clear_all()
            return
        static = 0.35 <= age < self._card.duration_sec - 0.6
        key_changed = self._ensure_sheet(self._card)
        if static and self._static and not key_changed:
            self.update(QRect(32, self.height() - 29, self.width() - 64, 8))
        else:
            self.update()
        self._static = static
        interval = min(160, max(1, math.ceil((self._card.duration_sec - 0.6 - age) * 1000))) if static else 33
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)

    def _ensure_sheet(self, card):
        dpr = self.devicePixelRatioF()
        geometry_key = (id(card), self.width(), self.height(), dpr)
        if self._sheet_key == (geometry_key, True):
            return False
        if self._tile_future is None or self._tile_future[0] != card.paper_theme:
            self._tile_future = (card.paper_theme, prewarm_paper_textures(card.paper_theme))
        future = self._tile_future[1]
        ready = future.done()
        key = (geometry_key, ready)
        if self._sheet_key == key:
            return False
        tile = QImage()
        if ready:
            try:
                tile = future.result()
            except Exception:
                logging.getLogger(__name__).exception("Paper tile decode failed")
            self._tile_future = None
        self._sheet = QPixmap(math.ceil(self.width() * dpr), math.ceil(self.height() * dpr))
        self._sheet.setDevicePixelRatio(dpr)
        self._sheet.fill(Qt.GlobalColor.transparent)
        self._render_sheet(card, tile)
        self._sheet_key = key
        return True

    def paintEvent(self, _):
        card = self._card
        if card is None:
            return
        age = time.monotonic() - card.born_at
        alpha = 1.0
        slide_y = 0.0
        if age < 0.35:
            t = age / 0.35
            ease = 1.0 - (1.0 - t) ** 3
            alpha = ease
            slide_y = (1.0 - ease) * 14.0
        elif card.duration_sec - age < 0.6:
            alpha = max(0.0, (card.duration_sec - age) / 0.6)

        self._ensure_sheet(card)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setOpacity(alpha * 0.97)
        painter.drawPixmap(QPointF(0, slide_y), self._sheet)
        dark = card.paper_theme == "dark_ink"
        rect = QRectF(16, 16 + slide_y, self.width() - 32, self.height() - 32)
        # Bottom subtle reading-time progress bar
        remain_ratio = max(0.0, min(1.0, 1.0 - age / max(1.0, card.duration_sec)))
        bar_rect = QRectF(rect.left() + 18.0, rect.bottom() - 10.5, (rect.width() - 36.0) * remain_ratio, 2.6)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#D97706" if not dark else "#EAB308"))
        painter.drawRoundedRect(bar_rect, 1.3, 1.3)


    def _render_sheet(self, card, tile):
        dark = card.paper_theme == "dark_ink"
        rect = QRectF(16, 16, self.width() - 32, self.height() - 32)
        painter = QPainter(self._sheet)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        # Layered warm soft drop shadow
        for i, (blur_off, sh_alpha) in enumerate(((6.0, 26), (3.0, 44), (1.0, 62))):
            sh_rect = rect.adjusted(-blur_off * 0.3, blur_off * 0.6, blur_off * 0.4, blur_off * 1.1)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(22, 14, 8, sh_alpha))
            painter.drawRoundedRect(sh_rect, 13.0, 13.0)

        # Clipped paper texture fill
        card_path = QPainterPath()
        card_path.addRoundedRect(rect, 11.0, 11.0)
        painter.save()
        painter.setClipPath(card_path)
        brush = QBrush(tile) if not tile.isNull() else QBrush(QColor("#231e24" if dark else "#f4ecdc"))
        painter.fillPath(card_path, brush)

        # Subtle aged-paper inner warmth/vignette sheen
        sheen = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if dark:
            sheen.setColorAt(0.0, QColor(42, 34, 46, 55))
            sheen.setColorAt(0.5, QColor(24, 20, 28, 25))
            sheen.setColorAt(1.0, QColor(12, 10, 16, 75))
        else:
            sheen.setColorAt(0.0, QColor(255, 250, 238, 65))
            sheen.setColorAt(0.55, QColor(244, 232, 208, 20))
            sheen.setColorAt(1.0, QColor(214, 188, 146, 72))
        painter.fillPath(card_path, sheen)
        painter.restore()

        # Classic antique double-line ink border
        outer_border = QColor("#C6A468") if dark else QColor("#8D6D44")
        inner_border = QColor(198, 164, 104, 110) if dark else QColor(141, 109, 68, 115)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(outer_border, 1.6))
        painter.drawRoundedRect(rect, 11.0, 11.0)
        painter.setPen(QPen(inner_border, 0.9))
        painter.drawRoundedRect(rect.adjusted(5.5, 5.5, -5.5, -5.5), 7.5, 7.5)

        # Traditional crimson vermilion seal stamp (top-right, gently tilted)
        if card.stamp:
            painter.save()
            stamp_size = 50.0
            sx = rect.right() - stamp_size - 16.0
            sy = rect.top() + 14.0
            cx = sx + stamp_size / 2.0
            cy = sy + stamp_size / 2.0
            painter.translate(cx, cy)
            painter.rotate(-7.5)
            srect = QRectF(-stamp_size / 2.0, -stamp_size / 2.0, stamp_size, stamp_size)
            seal_red = QColor("#C83228" if not dark else "#E04A3F")
            seal_bg = QColor(200, 50, 40, 24 if not dark else 36)
            painter.setBrush(seal_bg)
            painter.setPen(QPen(seal_red, 2.0))
            painter.drawRoundedRect(srect, 4.0, 4.0)
            painter.setPen(QPen(seal_red, 0.8))
            painter.drawRoundedRect(srect.adjusted(3.0, 3.0, -3.0, -3.0), 2.0, 2.0)

            sfont = QFont("KaiTi")
            sfont.setPixelSize(15 if len(card.stamp) <= 4 else 12)
            sfont.setWeight(QFont.Weight.Bold)
            painter.setFont(sfont)
            painter.setPen(seal_red)
            if len(card.stamp) == 4:
                # Classic 2x2 Chinese seal layout
                grid = card.stamp[:2] + "\n" + card.stamp[2:]
                painter.drawText(srect, Qt.AlignmentFlag.AlignCenter, grid)
            else:
                painter.drawText(srect, Qt.AlignmentFlag.AlignCenter, card.stamp)
            painter.restore()

        # Scene tag pill (top-left)
        tx = rect.left() + 24.0
        ty = rect.top() + 18.0
        tag_font = QFont("Microsoft YaHei UI")
        tag_font.setPixelSize(11)
        tag_font.setWeight(QFont.Weight.Bold)
        tag_fm = QFontMetrics(tag_font)
        tag_w = tag_fm.horizontalAdvance(card.scene_tag) + 16
        tag_rect = QRectF(tx, ty, tag_w, 20.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#B43B2E" if not dark else "#C84B31"))
        painter.drawRoundedRect(tag_rect, 4.0, 4.0)
        painter.setFont(tag_font)
        painter.setPen(QColor("#FFF8EC"))
        painter.drawText(tag_rect, Qt.AlignmentFlag.AlignCenter, card.scene_tag)

        # Title (serif / KaiTi)
        ty += 26.0
        title_font = QFont("KaiTi")
        title_font.setPixelSize(21)
        title_font.setWeight(QFont.Weight.Bold)
        painter.setFont(title_font)
        title_color = QColor("#F5E7C8") if dark else QColor("#2A1B10")
        painter.setPen(title_color)
        title_box = QRectF(tx, ty, rect.width() - 104.0, 64.0)
        t_opt = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        t_opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        painter.drawText(title_box, card.title, t_opt)
        tfm = QFontMetrics(title_font)
        used_title_h = tfm.boundingRect(0, 0, int(title_box.width()), 80, Qt.TextFlag.TextWordWrap, card.title).height()
        ty += used_title_h + 8.0

        # Ink divider line
        div_color = QColor(198, 164, 104, 125) if dark else QColor(135, 98, 56, 130)
        painter.setPen(QPen(div_color, 1.0))
        painter.drawLine(QPointF(tx, ty), QPointF(rect.right() - 24.0, ty))
        ty += 12.0

        # Story body paragraphs
        body_font = QFont("Microsoft YaHei UI")
        body_font.setPixelSize(14)
        painter.setFont(body_font)
        body_color = QColor("#E8DFCF") if dark else QColor("#362619")
        painter.setPen(body_color)
        bfm = QFontMetrics(body_font)
        body_w = rect.width() - 48.0
        b_opt = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        b_opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)

        for p in card.paragraphs:
            if ty > rect.bottom() - 22.0:
                break
            br = bfm.boundingRect(0, 0, int(body_w), 500, Qt.TextFlag.TextWordWrap, p)
            lines = max(1, int(math.ceil(br.height() / max(1, bfm.height()))))
            box_h = lines * int(bfm.height() * 1.32)
            painter.drawText(QRectF(tx, ty, body_w, box_h + 6.0), p, b_opt)
            ty += box_h + 9.0

        painter.end()


# ---------------------------------------------------------------------------
# 3. Breaking News / National Fortune Ticker Overlay
# ---------------------------------------------------------------------------

@dataclass
class _TickerItem:
    badge: str
    text: str
    level: str = "breaking"  # breaking | hot | world | warning
    duration_sec: float = 10.0
    born_at: float = field(default_factory=time.monotonic)


class BreakingTickerOverlay(QWidget):
    """Top-edge crimson/gold national-fortune breaking news banner (100% click-through)."""

    THEMES = {
        "breaking": ("#8E1422", "#550A14", "#F3CE7A", "#D97706", "#FFF8E7"),
        "hot": ("#A83812", "#681B09", "#FFD479", "#EA580C", "#FFF7ED"),
        "world": ("#172A4D", "#0E1930", "#7DD3FC", "#0284C7", "#F0F9FF"),
        "warning": ("#450A0A", "#1F0508", "#FB7185", "#DC2626", "#FFE4E6"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        _apply_click_through_window(self, enabled=True)
        self._item: _TickerItem | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._base = self._ribbon = None
        self._overflow = 0.0
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        super().showEvent(event)
        _ensure_win_noactivate_clickthrough(self, enabled=True)

    def show_ticker(self, payload: dict[str, Any]) -> bool:
        text = str(payload.get("text") or "").strip()
        if not text:
            return False
        badge = str(payload.get("badge") or "国运快讯").strip()[:12]
        level = str(payload.get("level") or "breaking").strip().lower()
        if level not in self.THEMES:
            level = "breaking"
        duration_sec = max(4.0, min(30.0, float(payload.get("duration_sec") or 10.0)))
        self._item = _TickerItem(badge=badge, text=text[:140], level=level, duration_sec=duration_sec)

        geo = _active_screen_geometry()
        font = QFont("Microsoft YaHei UI")
        font.setPixelSize(16)
        font.setWeight(QFont.Weight.Bold)
        fm = QFontMetrics(font)
        content_w = fm.horizontalAdvance(self._item.text) + fm.horizontalAdvance(badge) + 96
        max_w = int(geo.width() * 0.78)
        win_w = max(380, min(max_w, content_w))
        win_h = 46
        x = geo.left() + (geo.width() - win_w) // 2
        y = geo.top() + 14
        self.setGeometry(x, y, win_w, win_h)
        if not self.isVisible():
            self.show()
        self._render_banner()
        self._timer.start(33)
        self.update()
        return True

    def clear_all(self) -> None:
        self._item = None
        self._base = self._ribbon = None
        self._timer.stop()
        _release_overlay_surface(self)

    def _tick(self) -> None:
        if self._item is None:
            self._timer.stop()
            self.hide()
            return
        age = time.monotonic() - self._item.born_at
        end = self._item.duration_sec
        if age >= end:
            self.clear_all()
            return
        self.update()
        fade_start = end - 0.45
        scroll_end = 1.2 + self._overflow / 52.0
        if age < 0.28 or age >= fade_start or (self._overflow and 1.2 <= age < scroll_end):
            self._timer.start(33)
        else:
            wake = min(1.2, fade_start) if self._overflow and age < 1.2 else fade_start
            self._timer.start(max(1, math.ceil((wake - age) * 1000)))

    def paintEvent(self, _):
        item = self._item
        if item is None:
            return
        age = time.monotonic() - item.born_at
        alpha = 1.0
        offset_y = 0.0
        if age < 0.28:
            t = age / 0.28
            ease = 1.0 - (1.0 - t) ** 3
            alpha = ease
            offset_y = -(1.0 - ease) * 18.0
        elif item.duration_sec - age < 0.45:
            alpha = max(0.0, (item.duration_sec - age) / 0.45)

        if self._base is None or self._base.devicePixelRatio() != self.devicePixelRatioF():
            self._render_banner()
        painter = QPainter(self)
        painter.translate(0.0, offset_y)
        painter.setOpacity(alpha * 0.94)
        painter.drawPixmap(0, 0, self._base)
        if self._ribbon is not None:
            painter.setClipRect(self._clip)
            scroll_x = min(self._overflow, max(0.0, (age - 1.2) * 52.0))
            painter.drawPixmap(QPointF(self._clip.left() - scroll_x, self._clip.top()), self._ribbon)
        painter.end()

    def _render_banner(self):
        item = self._item
        dpr = self.devicePixelRatioF()

        def surface(w, h):
            pix = QPixmap(max(1, math.ceil(w*dpr)), max(1, math.ceil(h*dpr)))
            pix.setDevicePixelRatio(dpr)
            pix.fill(Qt.GlobalColor.transparent)
            return pix

        self._base = surface(self.width(), self.height())
        self._ribbon = None
        self._overflow = 0.0
        bg0, bg1, border_hex, badge_hex, text_hex = self.THEMES.get(item.level, self.THEMES["breaking"])
        rect = QRectF(2.0, 2.0, self.width() - 4.0, self.height() - 4.0)

        painter = QPainter(self._base)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        grad = QLinearGradient(rect.topLeft(), rect.topRight())
        grad.setColorAt(0.0, QColor(bg0))
        grad.setColorAt(0.5, QColor(bg1))
        grad.setColorAt(1.0, QColor(bg0))
        painter.setBrush(grad)
        painter.setPen(QPen(QColor(border_hex), 1.6))
        painter.drawRoundedRect(rect, 9.0, 9.0)

        # Badge pill on left
        bf = QFont("Microsoft YaHei UI")
        bf.setPixelSize(13)
        bf.setWeight(QFont.Weight.Bold)
        bfm = QFontMetrics(bf)
        bw = bfm.horizontalAdvance(item.badge) + 20
        brect = QRectF(rect.left() + 10.0, rect.top() + 7.0, bw, rect.height() - 14.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(badge_hex))
        painter.drawRoundedRect(brect, 5.0, 5.0)
        painter.setFont(bf)
        painter.setPen(QColor("#FFFDF5"))
        painter.drawText(brect, Qt.AlignmentFlag.AlignCenter, item.badge)

        # Main ticker text
        tf = QFont("Microsoft YaHei UI")
        tf.setPixelSize(15)
        tf.setWeight(QFont.Weight.Bold)
        painter.setFont(tf)
        painter.setPen(QColor(text_hex))
        text_rect = QRectF(brect.right() + 14.0, rect.top(), rect.right() - brect.right() - 26.0, rect.height())
        painter.save()
        painter.setClipRect(text_rect)
        tfm = QFontMetrics(tf)
        tw = tfm.horizontalAdvance(item.text)
        if tw > text_rect.width():
            self._overflow = tw - text_rect.width() + 24.0
            self._clip = text_rect
            self._ribbon = surface(tw + 40, text_rect.height())
            ink = QPainter(self._ribbon)
            ink.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
            ink.setFont(tf)
            ink.setPen(QColor(text_hex))
            ink.drawText(QRectF(0, 0, tw + 40.0, text_rect.height()),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, item.text)
            ink.end()
        else:
            painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, item.text)
        painter.restore()
        painter.end()


# ---------------------------------------------------------------------------
# 4. Reusable Game-Interactive Overlays (Achievement / Meter / Poll / NPC)
#    All pre-rendered to DPI-aware QPixmap, zero-CPU timer sleep during hold,
#    100% click-through, and surface-released when idle.
# ---------------------------------------------------------------------------

def _new_surface(w: int, h: int, dpr: float) -> QPixmap:
    pix = QPixmap(max(1, math.ceil(w * dpr)), max(1, math.ceil(h * dpr)))
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    return pix


class _StaticCardOverlayBase(QWidget):
    """Base for click-through offscreen-rendered edge cards with sleep-on-hold timer."""

    def __init__(self, parent=None):
        super().__init__(parent)
        _apply_click_through_window(self, enabled=True)
        self._pix: QPixmap | None = None
        self._born_at: float = 0.0
        self._duration: float = 8.0
        self._slide_dir: float = 1.0  # +1 slides from right, -1 slides from left
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        super().showEvent(event)
        _ensure_win_noactivate_clickthrough(self, enabled=True)

    def _dock_geometry(self, win_w: int, win_h: int, position: str) -> QRect:
        geo = _active_screen_geometry()
        mx, mt, mb = 24, 74, 58
        if position == "top_left":
            self._slide_dir = -1.0
            return QRect(geo.left() + mx, geo.top() + mt, win_w, win_h)
        if position == "bottom_left":
            self._slide_dir = -1.0
            return QRect(geo.left() + mx, geo.bottom() - win_h - mb, win_w, win_h)
        if position == "top_right":
            self._slide_dir = 1.0
            return QRect(geo.right() - win_w - mx, geo.top() + mt, win_w, win_h)
        # bottom_right default
        self._slide_dir = 1.0
        return QRect(geo.right() - win_w - mx, geo.bottom() - win_h - mb, win_w, win_h)

    def _start_display(self, duration_sec: float) -> None:
        self._born_at = time.monotonic()
        self._duration = max(3.5, min(40.0, float(duration_sec)))
        if not self.isVisible():
            self.show()
            _ensure_win_noactivate_clickthrough(self, enabled=True)
        self._timer.start(33)
        self.update()

    def clear_all(self) -> None:
        self._pix = None
        self._timer.stop()
        _release_overlay_surface(self)

    def _tick(self) -> None:
        if self._pix is None:
            self._timer.stop()
            self.hide()
            return
        age = time.monotonic() - self._born_at
        if age >= self._duration:
            self.clear_all()
            return
        self.update()
        fade_start = self._duration - 0.45
        if age < 0.30 or age >= fade_start:
            self._timer.start(33)
        else:
            # Zero-CPU sleep until fade-out begins
            self._timer.start(max(16, math.ceil((fade_start - age) * 1000)))

    def paintEvent(self, _):
        if self._pix is None:
            return
        age = time.monotonic() - self._born_at
        alpha = 1.0
        dx = 0.0
        if age < 0.30:
            t = age / 0.30
            ease = 1.0 - (1.0 - t) ** 3
            alpha = ease
            dx = self._slide_dir * (1.0 - ease) * 26.0
        elif self._duration - age < 0.45:
            alpha = max(0.0, (self._duration - age) / 0.45)
        painter = QPainter(self)
        painter.setOpacity(alpha * 0.96)
        painter.drawPixmap(QPointF(dx, 0.0), self._pix)
        painter.end()


class ToastAchievementOverlay(_StaticCardOverlayBase):
    """Steam / Xbox / 冥场面 style achievement unlock toast (click-through)."""

    RARITIES = {
        "common": ("#1E293B", "#0F172A", "#94A3B8", "#334155", "#E2E8F0", "普通成就"),
        "rare": ("#102A43", "#0B192C", "#38BDF8", "#0369A1", "#E0F2FE", "稀有成就"),
        "epic": ("#2E1065", "#170933", "#C084FC", "#7E22CE", "#F3E8FF", "史诗成就"),
        "legendary": ("#3B2608", "#1C1204", "#FBBF24", "#B45309", "#FEF3C7", "传说成就"),
        "cursed": ("#3A0A12", "#140407", "#FB7185", "#9F1239", "#FFE4E6", "冥场面认证"),
    }

    def show_achievement(self, payload: dict[str, Any]) -> bool:
        title = str(payload.get("title") or "").strip()[:32]
        if not title:
            return False
        subtitle = str(payload.get("subtitle") or "").strip()[:64]
        badge = str(payload.get("badge") or "🏆").strip()[:4]
        rarity = str(payload.get("rarity") or "legendary").strip().lower()
        if rarity not in self.RARITIES:
            rarity = "legendary"
        points = str(payload.get("points") or "").strip()[:14]
        position = str(payload.get("position") or "bottom_right").strip().lower()
        duration = float(payload.get("duration_sec") or 7.5)

        win_w, win_h = 372, 98
        self.setGeometry(self._dock_geometry(win_w, win_h, position))
        dpr = self.devicePixelRatioF()
        pix = _new_surface(win_w, win_h, dpr)
        bg0, bg1, border_hex, pill_hex, fg_hex, rarity_label = self.RARITIES[rarity]

        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(8.0, 8.0, win_w - 16.0, win_h - 16.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 95))
        p.drawRoundedRect(rect.adjusted(2.0, 4.0, 2.0, 4.0), 13.0, 13.0)

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor(bg0))
        grad.setColorAt(1.0, QColor(bg1))
        p.setBrush(grad)
        p.setPen(QPen(QColor(border_hex), 1.8))
        p.drawRoundedRect(rect, 12.0, 12.0)

        # Left medallion
        med_rect = QRectF(rect.left() + 14.0, rect.top() + 15.0, 52.0, 52.0)
        p.setBrush(QColor(pill_hex))
        p.setPen(QPen(QColor(border_hex), 1.5))
        p.drawEllipse(med_rect)
        ef = QFont("Segoe UI Emoji")
        ef.setPixelSize(24)
        p.setFont(ef)
        p.setPen(QColor(fg_hex))
        p.drawText(med_rect, Qt.AlignmentFlag.AlignCenter, badge)

        # Top rarity tag + optional points pill
        tx = med_rect.right() + 14.0
        ty = rect.top() + 12.0
        tag_f = QFont("Microsoft YaHei UI")
        tag_f.setPixelSize(11)
        tag_f.setWeight(QFont.Weight.Bold)
        p.setFont(tag_f)
        p.setPen(QColor(border_hex))
        p.drawText(QRectF(tx, ty, 150.0, 16.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, rarity_label)

        if points:
            pfm = QFontMetrics(tag_f)
            pw = pfm.horizontalAdvance(points) + 14
            prect = QRectF(rect.right() - pw - 12.0, ty - 1.0, pw, 18.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(pill_hex))
            p.drawRoundedRect(prect, 5.0, 5.0)
            p.setPen(QColor(fg_hex))
            p.drawText(prect, Qt.AlignmentFlag.AlignCenter, points)

        # Title
        tf = QFont("Microsoft YaHei UI")
        tf.setPixelSize(16)
        tf.setWeight(QFont.Weight.Bold)
        p.setFont(tf)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(tx, ty + 18.0, rect.right() - tx - 14.0, 24.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)

        # Subtitle
        if subtitle:
            sf = QFont("Microsoft YaHei UI")
            sf.setPixelSize(12)
            p.setFont(sf)
            c_sub = QColor(fg_hex)
            c_sub.setAlpha(210)
            p.setPen(c_sub)
            p.drawText(QRectF(tx, ty + 43.0, rect.right() - tx - 14.0, 20.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, subtitle)

        p.end()
        self._pix = pix
        self._start_display(duration)
        return True


class MeterHudOverlay(_StaticCardOverlayBase):
    """Compact dynamic meter HUD (国运值 / 破防度 / 血压 / 死亡计数 / 热度)."""

    BAR_THEMES = {
        "gold": ("#F59E0B", "#FDE047", "#FEF3C7"),
        "crimson": ("#DC2626", "#FB7185", "#FFE4E6"),
        "cyber": ("#7C3AED", "#38BDF8", "#E0F2FE"),
        "emerald": ("#059669", "#34D399", "#D1FAE5"),
    }

    def show_meter(self, payload: dict[str, Any]) -> bool:
        bars = payload.get("bars")
        if not isinstance(bars, list) or not bars:
            return False
        bars = [b for b in bars[:3] if isinstance(b, dict)]
        if not bars:
            return False
        title = str(payload.get("title") or "实时战局仪表").strip()[:22]
        position = str(payload.get("position") or "top_right").strip().lower()
        duration = float(payload.get("duration_sec") or 11.0)

        win_w = 324
        win_h = 54 + len(bars) * 44
        self.setGeometry(self._dock_geometry(win_w, win_h, position))
        dpr = self.devicePixelRatioF()
        pix = _new_surface(win_w, win_h, dpr)

        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(8.0, 8.0, win_w - 16.0, win_h - 16.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 90))
        p.drawRoundedRect(rect.adjusted(2.0, 3.0, 2.0, 3.0), 12.0, 12.0)

        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor(20, 22, 34, 238))
        bg.setColorAt(1.0, QColor(12, 14, 24, 242))
        p.setBrush(bg)
        p.setPen(QPen(QColor(148, 163, 184, 115), 1.3))
        p.drawRoundedRect(rect, 11.0, 11.0)

        hf = QFont("Microsoft YaHei UI")
        hf.setPixelSize(12)
        hf.setWeight(QFont.Weight.Bold)
        p.setFont(hf)
        p.setPen(QColor("#CBD5E1"))
        p.drawText(QRectF(rect.left() + 14.0, rect.top() + 8.0, rect.width() - 28.0, 18.0),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)

        lf = QFont("Microsoft YaHei UI")
        lf.setPixelSize(13)
        lf.setWeight(QFont.Weight.Bold)
        df = QFont("Microsoft YaHei UI")
        df.setPixelSize(11)
        df.setWeight(QFont.Weight.Bold)

        y = rect.top() + 32.0
        inner_w = rect.width() - 28.0
        for b in bars:
            label = str(b.get("label") or b.get("key") or "数值").strip()[:16]
            val = max(0.0, min(100.0, float(b.get("value") or 0.0)))
            delta = float(b.get("delta") or 0.0)
            display = str(b.get("display") or f"{val:.1f}%").strip()[:18]
            theme = str(b.get("theme") or "gold").strip().lower()
            c0, c1, fg = self.BAR_THEMES.get(theme, self.BAR_THEMES["gold"])

            p.setFont(lf)
            p.setPen(QColor("#F8FAFC"))
            p.drawText(QRectF(rect.left() + 14.0, y, inner_w * 0.58, 18.0),
                       Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)

            right_txt = display
            if abs(delta) >= 0.05:
                sign = "+" if delta > 0 else ""
                right_txt = f"{display} ({sign}{delta:.1f})"
            p.setFont(df)
            p.setPen(QColor(fg))
            p.drawText(QRectF(rect.left() + 14.0, y, inner_w, 18.0),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, right_txt)

            track = QRectF(rect.left() + 14.0, y + 22.0, inner_w, 10.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 28))
            p.drawRoundedRect(track, 5.0, 5.0)

            fill_w = max(6.0, inner_w * (val / 100.0)) if val > 0 else 0.0
            if fill_w > 0:
                fg_grad = QLinearGradient(track.topLeft(), track.topRight())
                fg_grad.setColorAt(0.0, QColor(c0))
                fg_grad.setColorAt(1.0, QColor(c1))
                p.setBrush(fg_grad)
                p.drawRoundedRect(QRectF(track.left(), track.top(), fill_w, track.height()), 5.0, 5.0)
            y += 44.0

        p.end()
        self._pix = pix
        self._start_display(duration)
        return True


class PollVoteOverlay(_StaticCardOverlayBase):
    """Bilibili / Twitch live-stream audience prediction / vote card (click-through)."""

    DEFAULT_BAR_COLORS = ("#38BDF8", "#F472B6", "#FBBF24", "#34D399")

    def show_poll(self, payload: dict[str, Any]) -> bool:
        question = str(payload.get("question") or "").strip()[:48]
        options = payload.get("options")
        if not question or not isinstance(options, list) or len(options) < 2:
            return False
        options = [o for o in options[:4] if isinstance(o, dict)]
        if len(options) < 2:
            return False
        badge = str(payload.get("badge") or "直播间盘口").strip()[:12]
        total_votes = int(payload.get("total_votes") or 0)
        winner = int(payload.get("winner") if payload.get("winner") is not None else -1)
        position = str(payload.get("position") or "bottom_right").strip().lower()
        duration = float(payload.get("duration_sec") or 13.0)

        win_w = 356
        win_h = 84 + len(options) * 38
        self.setGeometry(self._dock_geometry(win_w, win_h, position))
        dpr = self.devicePixelRatioF()
        pix = _new_surface(win_w, win_h, dpr)

        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(8.0, 8.0, win_w - 16.0, win_h - 16.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 96))
        p.drawRoundedRect(rect.adjusted(2.0, 3.0, 2.0, 3.0), 12.0, 12.0)

        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor(24, 19, 44, 242))
        bg.setColorAt(1.0, QColor(14, 14, 28, 245))
        p.setBrush(bg)
        p.setPen(QPen(QColor(167, 139, 250, 145), 1.4))
        p.drawRoundedRect(rect, 11.0, 11.0)

        # Header badge + total votes
        bf = QFont("Microsoft YaHei UI")
        bf.setPixelSize(11)
        bf.setWeight(QFont.Weight.Bold)
        bfm = QFontMetrics(bf)
        bw = bfm.horizontalAdvance(badge) + 14
        brect = QRectF(rect.left() + 14.0, rect.top() + 10.0, bw, 19.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#7C3AED"))
        p.drawRoundedRect(brect, 5.0, 5.0)
        p.setFont(bf)
        p.setPen(QColor("#F5F3FF"))
        p.drawText(brect, Qt.AlignmentFlag.AlignCenter, badge)

        if total_votes > 0:
            p.setPen(QColor("#A5B4FC"))
            p.drawText(QRectF(brect.right() + 8.0, rect.top() + 10.0, rect.right() - brect.right() - 22.0, 19.0),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{total_votes:,} 票")

        # Question
        qf = QFont("Microsoft YaHei UI")
        qf.setPixelSize(14)
        qf.setWeight(QFont.Weight.Bold)
        p.setFont(qf)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(QRectF(rect.left() + 14.0, rect.top() + 34.0, rect.width() - 28.0, 24.0),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, question)

        of = QFont("Microsoft YaHei UI")
        of.setPixelSize(12)
        of.setWeight(QFont.Weight.Bold)
        y = rect.top() + 64.0
        inner_w = rect.width() - 28.0
        for idx, opt in enumerate(options):
            label = str(opt.get("label") or f"选项 {idx + 1}").strip()[:22]
            pct = max(0.0, min(100.0, float(opt.get("percent") or 0.0)))
            color = _clamp_color(opt.get("color"), self.DEFAULT_BAR_COLORS[idx % len(self.DEFAULT_BAR_COLORS)])
            is_win = (idx == winner)

            row_rect = QRectF(rect.left() + 14.0, y, inner_w, 28.0)
            p.setPen(QPen(QColor("#FBBF24"), 1.4) if is_win else QPen(QColor(255, 255, 255, 34), 1.0))
            p.setBrush(QColor(255, 255, 255, 18))
            p.drawRoundedRect(row_rect, 6.0, 6.0)

            fill_w = max(0.0, inner_w * (pct / 100.0))
            if fill_w > 2.0:
                fc = QColor(color)
                fc.setAlpha(115 if is_win else 78)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fc)
                p.drawRoundedRect(QRectF(row_rect.left(), row_rect.top(), fill_w, row_rect.height()), 6.0, 6.0)

            p.setFont(of)
            p.setPen(QColor("#FEF08A") if is_win else QColor("#F8FAFC"))
            prefix = "👑 " if is_win else ""
            p.drawText(row_rect.adjusted(10.0, 0.0, -56.0, 0.0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, prefix + label)
            p.drawText(row_rect.adjusted(0.0, 0.0, -10.0, 0.0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{pct:.0f}%")
            y += 38.0

        p.end()
        self._pix = pix
        self._start_display(duration)
        return True


class NpcCommentOverlay(_StaticCardOverlayBase):
    """Side speaker card for commentators, military analysts, NPCs, or Bosses (click-through)."""

    def show_npc(self, payload: dict[str, Any]) -> bool:
        speaker = str(payload.get("speaker") or "").strip()[:18]
        text = str(payload.get("text") or "").strip()[:140]
        if not speaker or not text:
            return False
        role = str(payload.get("role") or "场外解说").strip()[:18]
        avatar = str(payload.get("avatar_text") or speaker[0]).strip()[:2]
        accent = _clamp_color(payload.get("accent"), "#38BDF8")
        position = str(payload.get("position") or "bottom_left").strip().lower()
        duration = float(payload.get("duration_sec") or 9.5)

        win_w = 376
        bf = QFont("Microsoft YaHei UI")
        bf.setPixelSize(13)
        bfm = QFontMetrics(bf)
        text_w = win_w - 94
        br = bfm.boundingRect(0, 0, text_w, 240, Qt.TextFlag.TextWordWrap, text)
        lines = max(1, int(math.ceil(br.height() / max(1, bfm.height()))))
        body_h = lines * int(bfm.height() * 1.32)
        win_h = max(92, min(230, 56 + body_h))

        self.setGeometry(self._dock_geometry(win_w, win_h, position))
        dpr = self.devicePixelRatioF()
        pix = _new_surface(win_w, win_h, dpr)

        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(8.0, 8.0, win_w - 16.0, win_h - 16.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 92))
        p.drawRoundedRect(rect.adjusted(2.0, 3.0, 2.0, 3.0), 12.0, 12.0)

        bg = QLinearGradient(rect.topLeft(), rect.bottomRight())
        bg.setColorAt(0.0, QColor(22, 24, 36, 240))
        bg.setColorAt(1.0, QColor(14, 16, 26, 244))
        p.setBrush(bg)
        border_c = QColor(accent)
        border_c.setAlpha(185)
        p.setPen(QPen(border_c, 1.6))
        p.drawRoundedRect(rect, 11.0, 11.0)

        # Avatar badge
        av_rect = QRectF(rect.left() + 14.0, rect.top() + 14.0, 44.0, 44.0)
        av_bg = QColor(accent)
        av_bg.setAlpha(52)
        p.setBrush(av_bg)
        p.setPen(QPen(accent, 1.8))
        p.drawEllipse(av_rect)
        af = QFont("KaiTi")
        af.setPixelSize(20)
        af.setWeight(QFont.Weight.Bold)
        p.setFont(af)
        p.setPen(QColor("#FFFFFF"))
        p.drawText(av_rect, Qt.AlignmentFlag.AlignCenter, avatar)

        # Speaker + role
        tx = av_rect.right() + 12.0
        sf = QFont("Microsoft YaHei UI")
        sf.setPixelSize(14)
        sf.setWeight(QFont.Weight.Bold)
        p.setFont(sf)
        p.setPen(accent)
        p.drawText(QRectF(tx, rect.top() + 11.0, rect.right() - tx - 14.0, 20.0),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{speaker}  ·  {role}")

        # Quote body
        p.setFont(bf)
        p.setPen(QColor("#F1F5F9"))
        opt = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        opt.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        p.drawText(QRectF(tx, rect.top() + 34.0, rect.right() - tx - 14.0, body_h + 10.0), text, opt)

        p.end()
        self._pix = pix
        self._start_display(duration)
        return True


# ---------------------------------------------------------------------------
# 5. Thread-Safe Stage Director
# ---------------------------------------------------------------------------

class StageDirector(QObject):
    """Coordinates all click-through screen overlays from any thread via Qt signals."""

    _sig_danmaku = Signal(list)
    _sig_story = Signal(dict)
    _sig_ticker = Signal(dict)
    _sig_achievement = Signal(dict)
    _sig_meter = Signal(dict)
    _sig_poll = Signal(dict)
    _sig_npc = Signal(dict)
    _sig_clear = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.danmaku = None
        self.story = None
        self.ticker = None
        self.achievement = None
        self.meter = None
        self.poll = None
        self.npc = None
        self._sig_danmaku.connect(self._on_danmaku)
        self._sig_story.connect(self._on_story)
        self._sig_ticker.connect(self._on_ticker)
        self._sig_achievement.connect(self._on_achievement)
        self._sig_meter.connect(self._on_meter)
        self._sig_poll.connect(self._on_poll)
        self._sig_npc.connect(self._on_npc)
        self._sig_clear.connect(self._on_clear)

    def _on_danmaku(self, items: list):
        if self.danmaku is None:
            self.danmaku = DanmakuOverlay()
        self.danmaku.enqueue(items)

    def _on_story(self, payload: dict):
        if self.story is None:
            self.story = PaperStoryOverlay()
        self.story.enqueue_story(payload)

    def _on_ticker(self, payload: dict):
        if self.ticker is None:
            self.ticker = BreakingTickerOverlay()
        self.ticker.show_ticker(payload)

    def _on_achievement(self, payload: dict):
        if self.achievement is None:
            self.achievement = ToastAchievementOverlay()
        self.achievement.show_achievement(payload)

    def _on_meter(self, payload: dict):
        if self.meter is None:
            self.meter = MeterHudOverlay()
        self.meter.show_meter(payload)

    def _on_poll(self, payload: dict):
        if self.poll is None:
            self.poll = PollVoteOverlay()
        self.poll.show_poll(payload)

    def _on_npc(self, payload: dict):
        if self.npc is None:
            self.npc = NpcCommentOverlay()
        self.npc.show_npc(payload)

    def _all_overlays(self):
        return (self.danmaku, self.story, self.ticker, self.achievement, self.meter, self.poll, self.npc)

    def _on_clear(self):
        for overlay in self._all_overlays():
            if overlay is not None:
                overlay.clear_all()

    def dispatch(self, action: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        act = str(action or "").strip().lower()
        if act == "danmaku":
            items = payload.get("items") or payload.get("danmaku") or []
            if not isinstance(items, list) or not items:
                raise ValueError("danmaku requires a non-empty 'items' list")
            self._sig_danmaku.emit(list(items))
            return {"status": "ok", "action": "danmaku", "queued": min(len(items), 48)}
        if act == "story":
            stories = payload.get("stories")
            if isinstance(stories, list) and stories:
                count = 0
                for s in stories[:3]:
                    if isinstance(s, dict):
                        self._sig_story.emit(dict(s))
                        count += 1
                if count == 0:
                    raise ValueError("story list contained no valid cards")
                return {"status": "ok", "action": "story", "queued": count}
            if not (payload.get("title") or payload.get("paragraphs") or payload.get("body") or payload.get("text")):
                raise ValueError("story requires 'title' and 'paragraphs' (or 'body')")
            self._sig_story.emit(dict(payload))
            return {"status": "ok", "action": "story", "queued": 1}
        if act == "ticker":
            if not str(payload.get("text") or "").strip():
                raise ValueError("ticker requires non-empty 'text'")
            self._sig_ticker.emit(dict(payload))
            return {"status": "ok", "action": "ticker"}
        if act == "achievement":
            if not str(payload.get("title") or "").strip():
                raise ValueError("achievement requires non-empty 'title'")
            self._sig_achievement.emit(dict(payload))
            return {"status": "ok", "action": "achievement"}
        if act == "meter":
            bars = payload.get("bars")
            if not isinstance(bars, list) or not bars:
                raise ValueError("meter requires a non-empty 'bars' list")
            self._sig_meter.emit(dict(payload))
            return {"status": "ok", "action": "meter", "bars": min(len(bars), 3)}
        if act == "poll":
            if not str(payload.get("question") or "").strip() or not isinstance(payload.get("options"), list) or len(payload["options"]) < 2:
                raise ValueError("poll requires 'question' and at least 2 'options'")
            self._sig_poll.emit(dict(payload))
            return {"status": "ok", "action": "poll", "options": min(len(payload["options"]), 4)}
        if act == "npc":
            if not str(payload.get("speaker") or "").strip() or not str(payload.get("text") or "").strip():
                raise ValueError("npc requires 'speaker' and 'text'")
            self._sig_npc.emit(dict(payload))
            return {"status": "ok", "action": "npc"}
        if act == "bundle":
            summary: dict[str, Any] = {"status": "ok", "action": "bundle"}
            danmaku_items = payload.get("danmaku") or payload.get("items")
            if isinstance(danmaku_items, list) and danmaku_items:
                self._sig_danmaku.emit(list(danmaku_items))
                summary["danmaku_queued"] = min(len(danmaku_items), 48)
            stories = payload.get("stories")
            if isinstance(stories, list) and stories:
                count = 0
                for s in stories[:3]:
                    if isinstance(s, dict):
                        self._sig_story.emit(dict(s))
                        count += 1
                summary["stories_queued"] = count
            elif isinstance(payload.get("story"), dict):
                self._sig_story.emit(dict(payload["story"]))
                summary["stories_queued"] = 1
            ticker = payload.get("ticker")
            if isinstance(ticker, dict) and str(ticker.get("text") or "").strip():
                self._sig_ticker.emit(dict(ticker))
                summary["ticker_shown"] = True
            ach = payload.get("achievement")
            if isinstance(ach, dict) and str(ach.get("title") or "").strip():
                self._sig_achievement.emit(dict(ach))
                summary["achievement_shown"] = True
            meter = payload.get("meter")
            if isinstance(meter, dict) and isinstance(meter.get("bars"), list) and meter["bars"]:
                self._sig_meter.emit(dict(meter))
                summary["meter_shown"] = True
            poll = payload.get("poll")
            if isinstance(poll, dict) and str(poll.get("question") or "").strip():
                self._sig_poll.emit(dict(poll))
                summary["poll_shown"] = True
            npc = payload.get("npc")
            if isinstance(npc, dict) and str(npc.get("speaker") or "").strip() and str(npc.get("text") or "").strip():
                self._sig_npc.emit(dict(npc))
                summary["npc_shown"] = True
            return summary
        if act == "clear":
            self._sig_clear.emit()
            return {"status": "ok", "action": "clear"}
        raise ValueError(f"Unsupported stage action: {action}")

    def close(self) -> None:
        self._on_clear()
        for overlay in self._all_overlays():
            if overlay is not None:
                overlay.close()
