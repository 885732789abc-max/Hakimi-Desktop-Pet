from __future__ import annotations

import math
import time
from typing import Callable

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPoint,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QLinearGradient,
    QPainter,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QApplication, QWidget

from .theme import BUBBLE_SKIN_KEYS, CHAT_DOCK_STYLES, draw_four_point_star, gradient_pen


class RadialMenu(QWidget):
    """Glassmorphic radial quick wheel replacing the bulky native right-click menu."""

    action_triggered = Signal(str)

    ITEMS = [
        ('chat', '💬', '和猫猫说话'),
        ('play_pause', '🎵', '播放 / 暂停'),
        ('next', '⏭', '切下一首'),
        ('screenshot', '📸', '截屏锐评'),
        ('cycle_skin', '🎨', '切换皮肤'),
        ('full_menu', '☰', '完整菜单'),
    ]

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFixedSize(236, 236)
        self.skin = 'aurora'
        self._progress = 0.0
        self._hovered = -1
        self._music_playing = False
        self._music_title = ''
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(210)
        self._anim.setEasingCurve(QEasingCurve.Type.OutBack)
        self._anim.valueChanged.connect(self._on_anim)

    def _on_anim(self, value):
        self._progress = float(value)
        self.update()

    def apply_skin(self, skin: str):
        self.skin = skin if skin in BUBBLE_SKIN_KEYS else 'aurora'
        self.update()

    def set_music_state(self, playing: bool, title: str = ''):
        self._music_playing = bool(playing)
        self._music_title = (title or '').strip()
        if self.isVisible():
            self.update()

    def open_at(self, center: QPoint, skin: str | None = None, reduced_motion: bool = False):
        if skin:
            self.skin = skin if skin in BUBBLE_SKIN_KEYS else 'aurora'
        self._hovered = -1
        screen = QApplication.screenAt(center) or QApplication.primaryScreen()
        area = screen.availableGeometry() if screen else self.rect()
        x = max(area.left() + 6, min(area.right() - self.width() - 6, center.x() - self.width() // 2))
        y = max(area.top() + 6, min(area.bottom() - self.height() - 6, center.y() - self.height() // 2))
        self.move(x, y)
        self._anim.stop()
        if reduced_motion:
            self._progress = 1.0
        else:
            self._progress = 0.15
            self._anim.setStartValue(0.15)
            self._anim.setEndValue(1.0)
            self._anim.start()
        self.show()
        self.raise_()
        self.activateWindow()
        self.update()

    def _item_center(self, idx: int) -> QPointF:
        cx, cy = self.width() / 2.0, self.height() / 2.0
        radius = 74.0 * max(0.2, self._progress)
        angle = -math.pi / 2.0 + idx * (math.tau / len(self.ITEMS))
        return QPointF(cx + math.cos(angle) * radius, cy + math.sin(angle) * radius)

    def _hit_test(self, pos: QPointF) -> int:
        best = -1
        best_d = 28.0
        for i in range(len(self.ITEMS)):
            c = self._item_center(i)
            d = math.hypot(pos.x() - c.x(), pos.y() - c.y())
            if d <= best_d:
                best = i
                best_d = d
        return best

    def mouseMoveEvent(self, event):
        idx = self._hit_test(event.position())
        if idx != self._hovered:
            self._hovered = idx
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if idx >= 0 else Qt.CursorShape.ArrowCursor
            )
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.hide()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        idx = self._hit_test(event.position())
        self.hide()
        if idx >= 0:
            key = self.ITEMS[idx][0]
            self.action_triggered.emit(key)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            return
        super().keyPressEvent(event)

    def event(self, ev):
        if ev.type() == QEvent.Type.WindowDeactivate and self.isVisible():
            self.hide()
        return super().event(ev)

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = CHAT_DOCK_STYLES.get(self.skin, CHAT_DOCK_STYLES['aurora'])
        glow_rgb = s['glow_rgb']
        c0, c1, c2 = s['bg']
        b0, b1 = s['border']
        btn0, btn1 = s['btn']
        dark = bool(s.get('dark', False))
        cx, cy = self.width() / 2.0, self.height() / 2.0
        alpha_scale = max(0.0, min(1.0, self._progress))

        # 底层极淡环形光晕
        ring_r = 88.0 * max(0.25, self._progress)
        aura = QRadialGradient(QPointF(cx, cy), ring_r + 18)
        aura.setColorAt(0.0, QColor(*glow_rgb, int(18 * alpha_scale)))
        aura.setColorAt(0.72, QColor(*glow_rgb, int(36 * alpha_scale)))
        aura.setColorAt(1.0, QColor(*glow_rgb, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(aura)
        painter.drawEllipse(QPointF(cx, cy), ring_r + 16, ring_r + 16)

        # 连接虚线光环
        ring_pen = QPen(QColor(b0))
        ring_pen.setWidthF(1.2)
        c_ring = ring_pen.color()
        c_ring.setAlpha(int(90 * alpha_scale))
        ring_pen.setColor(c_ring)
        painter.setPen(ring_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        r_track = 74.0 * max(0.2, self._progress)
        painter.drawEllipse(QPointF(cx, cy), r_track, r_track)

        # 中心指示胶囊
        center_r = 35.0 * max(0.3, min(1.05, self._progress))
        center_rect = QRectF(cx - center_r, cy - center_r, center_r * 2, center_r * 2)
        c_grad = QLinearGradient(center_rect.topLeft(), center_rect.bottomRight())
        bg0 = QColor(c0)
        bg1 = QColor(c2)
        bg0.setAlpha(int(228 * alpha_scale))
        bg1.setAlpha(int(238 * alpha_scale))
        c_grad.setColorAt(0.0, bg0)
        c_grad.setColorAt(1.0, bg1)
        painter.setPen(gradient_pen(center_rect, b0, b1, 1.5))
        painter.setBrush(c_grad)
        painter.drawEllipse(center_rect)

        label_text = '哈基米'
        if self._hovered >= 0:
            key, _, text = self.ITEMS[self._hovered]
            if key == 'play_pause' and self._music_playing:
                label_text = '暂停音乐'
            elif key == 'play_pause':
                label_text = '播放音乐'
            else:
                label_text = text
        elif self._music_playing and self._music_title:
            label_text = self._music_title[:5] + ('…' if len(self._music_title) > 5 else '')

        fg = QColor(s['input_fg'])
        fg.setAlpha(int(245 * alpha_scale))
        painter.setPen(fg)
        font = QFont('Microsoft YaHei UI', 8)
        font.setBold(True)
        painter.setFont(font)
        painter.drawText(center_rect.adjusted(4, 2, -4, -2), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, label_text)

        # 6 个圆形按钮
        icon_font = QFont('Segoe UI Emoji', 13)
        for i, (key, icon, _) in enumerate(self.ITEMS):
            pt = self._item_center(i)
            hovered = i == self._hovered
            r = (25.5 if hovered else 22.0) * max(0.3, min(1.05, self._progress))
            rect = QRectF(pt.x() - r, pt.y() - r, r * 2, r * 2)

            # 按钮柔和外投影
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(*glow_rgb, int((68 if hovered else 28) * alpha_scale)))
            painter.drawEllipse(rect.adjusted(-3, -2, 3, 4))

            if hovered:
                bgrad = QLinearGradient(rect.topLeft(), rect.bottomRight())
                bgrad.setColorAt(0.0, QColor(btn0))
                bgrad.setColorAt(1.0, QColor(btn1))
                painter.setPen(QPen(QColor(255, 255, 255, 210), 1.6))
                painter.setBrush(bgrad)
            else:
                bgrad = QLinearGradient(rect.topLeft(), rect.bottomRight())
                g0 = QColor(c0)
                g1 = QColor(c1)
                g0.setAlpha(int(238 * alpha_scale))
                g1.setAlpha(int(242 * alpha_scale))
                bgrad.setColorAt(0.0, g0)
                bgrad.setColorAt(1.0, g1)
                painter.setPen(gradient_pen(rect, b0, b1, 1.4))
                painter.setBrush(bgrad)
            painter.drawEllipse(rect)

            draw_icon = '⏸' if (key == 'play_pause' and self._music_playing) else icon
            painter.setFont(icon_font)
            painter.setPen(QColor('#ffffff') if hovered else (QColor('#f4eeff') if dark else QColor('#3d2759')))
            painter.drawText(rect.adjusted(0, 1, 0, 0), Qt.AlignmentFlag.AlignCenter, draw_icon)

        # 顶部点缀一颗小星芒
        star_color = QColor(*s['star_rgba'])
        star_color.setAlpha(int(star_color.alpha() * alpha_scale))
        draw_four_point_star(painter, QPointF(cx, cy - center_r + 6), 3.4, star_color)


class MusicCapsule(QWidget):
    """Non-intrusive Dynamic-Island-style mini NetEase Cloud Music pill above the pet."""

    music_action_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(
            parent,
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setFixedSize(256, 44)
        self.skin = 'aurora'
        self.title = ''
        self.artist = ''
        self.playing = False
        self._hovered_btn = ''
        self._pulse = 0.0
        self._hide_at = 0.0
        self._pet = None

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(60)
        self._tick_timer.timeout.connect(self._tick)

    def apply_skin(self, skin: str):
        self.skin = skin if skin in BUBBLE_SKIN_KEYS else 'aurora'
        if self.isVisible():
            self.update()

    def show_track(self, pet, title: str, artist: str, playing: bool, hold_seconds: float = 3.8):
        self._pet = pet
        self.title = (title or '网易云音乐').strip()
        self.artist = (artist or '').strip()
        self.playing = bool(playing)
        self._hide_at = time.monotonic() + max(1.8, hold_seconds)
        self.reposition(pet)
        if not self.isVisible():
            self.show()
            self.raise_()
        if not self._tick_timer.isActive():
            self._tick_timer.start()
        self.update()

    def reposition(self, pet):
        if pet is None:
            return
        screen = pet.screen_area() if hasattr(pet, 'screen_area') else pet.screen().availableGeometry()
        x = pet.x() + pet.width() // 2 - self.width() // 2
        y = pet.y() - self.height() - 6
        if y < screen.top() + 4:
            y = pet.y() + pet.height() + 4
        x = max(screen.left() + 4, min(screen.right() - self.width() - 4, x))
        y = max(screen.top() + 4, min(screen.bottom() - self.height() - 4, y))
        self.move(x, y)

    def _btn_rects(self) -> dict[str, QRectF]:
        body = QRectF(self.rect()).adjusted(6, 5, -6, -5)
        y = body.center().y() - 11
        r = body.right() - 8
        return {
            'next': QRectF(r - 22, y, 22, 22),
            'play_pause': QRectF(r - 47, y, 22, 22),
            'prev': QRectF(r - 72, y, 22, 22),
        }

    def _tick(self):
        if not self.isVisible():
            self._tick_timer.stop()
            return
        self._pulse = (self._pulse + 0.18) % math.tau
        if self._pet is not None and self._pet.isVisible():
            self.reposition(self._pet)
        cursor = QCursor.pos()
        if self.frameGeometry().adjusted(-8, -8, 8, 8).contains(cursor):
            self._hide_at = max(self._hide_at, time.monotonic() + 1.4)
        elif time.monotonic() >= self._hide_at:
            self.hide()
            self._tick_timer.stop()
            return
        self.update()

    def mouseMoveEvent(self, event):
        pos = event.position()
        hit = ''
        for name, rect in self._btn_rects().items():
            if rect.contains(pos):
                hit = name
                break
        if hit != self._hovered_btn:
            self._hovered_btn = hit
            self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.hide()
            return
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        for name, rect in self._btn_rects().items():
            if rect.contains(pos):
                self._hide_at = time.monotonic() + 3.5
                self.music_action_requested.emit(name)
                return

    def paintEvent(self, _):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(6, 5, -6, -5)
        radius = body.height() / 2.0
        s = CHAT_DOCK_STYLES.get(self.skin, CHAT_DOCK_STYLES['aurora'])
        glow_rgb = s['glow_rgb']
        c0, c1, c2 = s['bg']
        b0, b1 = s['border']
        btn0, btn1 = s['btn']
        dark = bool(s.get('dark', False))

        # 柔和阴影光环
        for expand, alpha in ((4.0, 14), (2.0, 22)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(*glow_rgb, alpha))
            painter.drawRoundedRect(
                body.adjusted(-expand, -expand + 1.5, expand, expand + 2.0),
                radius + expand,
                radius + expand,
            )

        grad = QLinearGradient(body.topLeft(), body.bottomRight())
        g0, g1, g2 = QColor(c0), QColor(c1), QColor(c2)
        g0.setAlpha(235)
        g1.setAlpha(235)
        g2.setAlpha(238)
        grad.setColorAt(0.0, g0)
        grad.setColorAt(0.55, g1)
        grad.setColorAt(1.0, g2)
        painter.setPen(gradient_pen(body, b0, b1, 1.4))
        painter.setBrush(grad)
        painter.drawRoundedRect(body, radius, radius)

        # 左侧动态音符徽章
        badge = QRectF(body.left() + 7, body.center().y() - 10, 20, 20)
        bgrad = QLinearGradient(badge.topLeft(), badge.bottomRight())
        bgrad.setColorAt(0.0, QColor(btn0))
        bgrad.setColorAt(1.0, QColor(btn1))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(bgrad)
        painter.drawEllipse(badge)

        note_y_off = math.sin(self._pulse) * 1.4 if self.playing else 0.0
        painter.setPen(QColor('#ffffff'))
        painter.setFont(QFont('Segoe UI Symbol', 9, QFont.Weight.Bold))
        painter.drawText(badge.translated(0, note_y_off), Qt.AlignmentFlag.AlignCenter, '♪')

        # 中间歌名
        text_rect = QRectF(badge.right() + 7, body.top() + 2, body.width() - 114, body.height() - 4)
        label = self.title if not self.artist else f'{self.title} · {self.artist}'
        font = QFont('Microsoft YaHei UI', 8)
        font.setBold(True)
        painter.setFont(font)
        elided = painter.fontMetrics().elidedText(label, Qt.TextElideMode.ElideRight, int(text_rect.width()))
        painter.setPen(QColor(s['input_fg']))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)

        # 右侧控制按钮
        icons = {'prev': '⏮', 'play_pause': '⏸' if self.playing else '▶', 'next': '⏭'}
        btn_font = QFont('Segoe UI Symbol', 8)
        painter.setFont(btn_font)
        for name, rect in self._btn_rects().items():
            hovered = name == self._hovered_btn
            if hovered:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(*glow_rgb, 65 if dark else 42))
                painter.drawEllipse(rect)
            painter.setPen(QColor(btn1 if hovered else s['input_fg']))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, icons[name])
