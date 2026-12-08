from __future__ import annotations

import html
import json
import math
import re
import sys
import time
import webbrowser
from pathlib import Path

from PySide6.QtCore import (Qt, QTimer, QUrl, QUrlQuery, Signal, QRect, QRectF, QPointF, QBuffer, QIODevice,
                            QByteArray, QSize, QVariantAnimation, QEasingCurve)
from PySide6.QtGui import (QColor, QPainter, QPainterPath, QFont, QDesktopServices, QTextDocument,
                           QCursor, QPixmap, QLinearGradient, QRadialGradient, QPen)
from PySide6.QtWidgets import (QApplication, QWidget, QDialog, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QTextBrowser, QPlainTextEdit, QTabWidget, QFormLayout, QCheckBox, QComboBox,
                               QDoubleSpinBox, QSpinBox, QLineEdit, QFileDialog, QMessageBox, QListWidget, QListWidgetItem,
                               QGroupBox, QScrollArea, QFrame)

from .config import ROOT, HOME, DATA, DEFAULT_AUTO_SCREEN_PROMPT
from .bridge import ChatState
from .emotes import load_emote_image, render_markdown_with_emotes, strip_emote_tags
from .ingress import effective_mcp_endpoint, local_mcp_endpoint
from .llm_client import API_PRESETS, test_api_connection
from .personas import PERSONAS, PERSONA_OPTIONS, get_persona
from .special_modes import get_special_mode, special_mode_options
from .platform_win import startup
from .plugins import import_pack
from .theme import (BUBBLE_SKINS, BUBBLE_SKIN_KEYS, CHAT_DOCK_STYLES, AURORA_THEMES, BubbleTheme, parse_reply_directives,
                    draw_four_point_star, draw_heart, unified_bubble_path, gradient_pen)

STYLE = '''
QWidget { color:#574866; font: 10pt "Microsoft YaHei UI"; }
QDialog { background:#f8f5ff; }
QLabel#title {font-size:17pt; font-weight:600; color:#7d60a8;}
QLabel#subtitle {color:#9885ab; font-size:9pt;}
QPushButton {background:#efe8f8; border:1px solid #e0d4ef; border-radius:10px; padding:8px 16px;}
QPushButton:hover {background:#e5d8f6; border-color:#b89bd7;}
QPushButton:disabled {color:#b4a8c1; background:#f2edf8;}
QPushButton#primary {background:#9875c8; color:white; border-color:#9875c8;}
QPushButton#primary:hover {background:#8764b9;}
QPlainTextEdit,QTextBrowser,QLineEdit,QListWidget {background:#ffffff; border:1px solid #e4daee; border-radius:12px; padding:10px; selection-background-color:#d6c1ed;}
QComboBox,QSpinBox,QDoubleSpinBox {background:#fff; border:1px solid #e4daee; border-radius:7px; padding:7px; min-height:22px;}
QComboBox::drop-down {border:0; width:24px;}
QTabWidget::pane {border:1px solid #e4daee; border-radius:12px; background:#fff;}
QTabBar::tab {background:#efe9f8; padding:10px 12px; margin:2px; border-radius:8px;}
QTabBar::tab:selected {background:#dac8ef; color:#654684;}
QCheckBox {spacing:9px; padding:4px;}
QCheckBox::indicator {width:17px; height:17px; border:1px solid #bba5d2; border-radius:5px; background:#fff;}
QCheckBox::indicator:checked {background:#a581d0;}
QScrollBar:vertical {width:6px; background:transparent; margin:4px 0;}
QScrollBar::handle:vertical {background:rgba(165, 135, 205, 130); border-radius:3px; min-height:24px;}
QScrollBar::handle:vertical:hover {background:rgba(145, 110, 195, 200);}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QGroupBox {border:1px solid #e5daef; border-radius:10px; margin-top:16px; padding:12px;}
QGroupBox::title {subcontrol-origin:margin; left:12px; color:#9272b5;}
QToolTip {background:#f7f1ff;color:#715590;border:1px solid #dbc7ed;padding:6px;}
'''

# 保留向后兼容别名（实际主题与指令解析由 theme.py 提供）
THEMES = AURORA_THEMES


class SafeBrowser(QTextBrowser):
    def loadResource(self, resource_type, name):
        # Chat Markdown must never fetch remote images or read arbitrary file:// links,
        # but whitelisted built-in Hakimi emotes (hakimi-emote://<key>?size=<px>) are allowed.
        if resource_type == QTextDocument.ResourceType.ImageResource and isinstance(name, QUrl):
            if name.scheme() == 'hakimi-emote':
                key = name.host() or name.path().lstrip('/')
                query = QUrlQuery(name)
                try:
                    size = int(query.queryItemValue('size') or 36)
                except ValueError:
                    size = 36
                dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
                img = load_emote_image(key, size=size, dpr=max(2.0, dpr))
                if img is not None:
                    return img
        return None


class ChatInput(QLineEdit):
    submitted = Signal()

    def __init__(self):
        super().__init__()
        self.returnPressed.connect(self.submitted.emit)

    def toPlainText(self):
        return self.text()


class ChatPanel(QDialog):
    def __init__(self, bridge, settings_callback):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.bridge = bridge
        self.skin = 'aurora'
        self._busy = False
        self._pulse_phase = 0.0
        self._pulse_timer = QTimer(self)
        self._pulse_timer.setInterval(65)
        self._pulse_timer.timeout.connect(self._tick_pulse)
        self.setWindowTitle('哈基米 · 桌面会话')
        self.setFixedSize(344, 60)
        self.setObjectName('chatDock')
        self.pet = None
        self.leave_since = None
        self.hide_delay = 3.0
        self.answers = ReplyBubble()
        self.messages = []
        self.history_loaded = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 10, 14, 10)
        layout.setSpacing(7)
        self.status = QLabel('✦')
        self.status.setFixedWidth(16)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.status)
        self.input = ChatInput()
        self.input.setPlaceholderText('主人，说点什么喵……')
        self.input.submitted.connect(self.send)
        layout.addWidget(self.input, 1)
        self.send_button = QPushButton('↑')
        self.send_button.setObjectName('sendPill')
        self.send_button.setFixedSize(32, 32)
        self.send_button.setToolTip('发送 · Enter')
        self.send_button.clicked.connect(self.send)
        layout.addWidget(self.send_button)
        self.input.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.persona_mode = 'normal'

        def input_menu(point):
            menu = self.input.createStandardContextMenu()
            menu.addSeparator()
            if self.pet is not None and hasattr(self.pet, 'set_persona_mode'):
                p_cur = get_persona(self.pet.config['persona_mode'])
                p_menu = menu.addMenu(f'🎭 人格模式：{p_cur.name}')
                for p in PERSONAS:
                    act = p_menu.addAction(p.menu_label)
                    act.setCheckable(True)
                    act.setChecked(p.key == p_cur.key)
                    act.triggered.connect(lambda checked=False, k=p.key: self.pet.set_persona_mode(k))
                menu.addSeparator()
            if bridge.mode == 'gemini_mcp':
                menu.addAction('打开 Gemini', bridge.open_conversation)
                menu.addAction('管理 Gemini 关联应用', bridge.open_connector)
            menu.addAction('新会话', bridge.new_chat)
            menu.addAction('设置', settings_callback)
            menu.exec(self.input.mapToGlobal(point))

        self.input.customContextMenuRequested.connect(input_menu)
        bridge.state_changed.connect(self.state_changed)
        bridge.history.connect(self.history)
        self.apply_skin(self.skin)
        self.render()
        self.state_changed(bridge.state.value, bridge.detail)

    def apply_persona(self, mode: str):
        p = get_persona(mode)
        self.persona_mode = p.key
        self.input.setPlaceholderText(p.placeholder)
        self.status.setToolTip(f'当前人格：{p.name}\n{self.bridge.detail}')

    def apply_skin(self, skin: str):
        self.skin = skin if skin in BUBBLE_SKIN_KEYS else 'aurora'
        s = CHAT_DOCK_STYLES.get(self.skin, CHAT_DOCK_STYLES['aurora'])
        b0, b1 = s['btn']
        bh0, bh1 = s['btn_hover']
        self.setStyleSheet(STYLE + f'''
            QDialog#chatDock {{ background: transparent; }}
            QLineEdit {{
                background: {s['input_bg']};
                border: 1px solid {s['input_border']};
                border-radius: 17px;
                padding: 5px 12px;
                color: {s['input_fg']};
                font-size: 9.5pt;
                selection-background-color: {s['selection_bg']};
            }}
            QLineEdit:focus {{ border: 1.5px solid {s['input_focus']}; background: {s['input_focus_bg']}; }}
            QPushButton#sendPill {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {b0}, stop:1 {b1});
                color: #ffffff;
                border: 0;
                border-radius: 16px;
                font-weight: 700;
                font-size: 11pt;
                padding: 0;
            }}
            QPushButton#sendPill:hover {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {bh0}, stop:1 {bh1});
            }}
        ''')
        self.update()

    def _tick_pulse(self):
        self._pulse_phase = (self._pulse_phase + 0.22) % (math.tau)
        if not self._busy or not self.isVisible():
            self._pulse_timer.stop()
            return
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        body = QRectF(self.rect()).adjusted(6, 5, -6, -6)
        radius = body.height() / 2
        s = CHAT_DOCK_STYLES.get(self.skin, CHAT_DOCK_STYLES['aurora'])
        glow_rgb = s['glow_rgb']
        c0, c1, c2 = s['bg']
        b0, b1 = s['border']
        star_color = QColor(*s['star_rgba'])

        for expand, alpha in ((4.5, 12), (2.4, 20), (0.9, 28)):
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(*glow_rgb, alpha))
            painter.drawRoundedRect(body.adjusted(-expand, -expand + 1.8, expand, expand + 2.5), radius + expand, radius + expand)

        grad = QLinearGradient(body.topLeft(), body.bottomRight())
        grad.setColorAt(0.0, QColor(c0))
        grad.setColorAt(0.55, QColor(c1))
        grad.setColorAt(1.0, QColor(c2))
        painter.setPen(gradient_pen(body, b0, b1, 1.6))
        painter.setBrush(grad)
        painter.drawRoundedRect(body, radius, radius)

        # 顶部柔和星芒装饰
        if self._busy:
            pulse = 0.5 + 0.5 * math.sin(self._pulse_phase)
            star_color.setAlpha(int(90 + 130 * pulse))
            draw_four_point_star(painter, QPointF(body.left() + 18, body.top() + 8), 4.2 + 1.4 * pulse, star_color)
        else:
            draw_four_point_star(painter, QPointF(body.right() - 10, body.top() + 9), 3.6, star_color)

    def open_link(self, url):
        if url.scheme() in ('http', 'https'):
            QDesktopServices.openUrl(url)

    def send(self):
        text = self.input.toPlainText().strip()
        if text and self.bridge.send(text):
            self.input.clear()

    def state_changed(self, state, detail):
        self._busy = state in (ChatState.SENDING.value, ChatState.GENERATING.value)
        if self._busy:
            dot_color = CHAT_DOCK_STYLES.get(self.skin, CHAT_DOCK_STYLES['aurora'])['busy_dot']
            if self.isVisible() and not (self.pet and self.pet.config['reduced_motion']):
                self._pulse_timer.start()
        elif self.bridge.ready:
            dot_color = '#34d399'
            self._pulse_timer.stop()
        else:
            dot_color = '#a698ba'
            self._pulse_timer.stop()
        self.status.setStyleSheet(f'color: {dot_color}; font-size: 10.5pt; font-weight: 700; background: transparent;')
        self.status.setToolTip(detail)
        self.input.setToolTip(detail)
        self.send_button.setToolTip('发送 · Enter' if self.bridge.ready else '加入队列 · Enter')

    def history(self, messages):
        previous = next((m['id'] for m in reversed(self.messages) if m['role'] == 'assistant'), None)
        self.messages = messages
        newest = next((m['id'] for m in reversed(messages) if m['role'] == 'assistant'), None)
        if self.history_loaded and newest and newest != previous:
            self.render()
        self.history_loaded = True

    def preview(self, text: str, pet):
        self.pet = pet
        skin = pet.config['bubble_skin']
        avoid = self.geometry() if self.isVisible() else None
        motion, fx = self.answers.say(text, pet, avoid_rect=avoid, skin=skin)
        if not pet.config['reduced_motion']:
            dur = pet.pack.actions[motion].duration if motion in pet.pack.actions else 2.2
            pet.player.play(motion, dur or 2.2, force=True)
            if hasattr(pet, 'trigger_emotion_burst'):
                pet.trigger_emotion_burst(motion, fx=fx)

    def render(self, replay=False):
        latest = next((m for m in reversed(self.messages) if m['role'] == 'assistant'), None)
        if latest and self.pet:
            skin = self.pet.config['bubble_skin']
            avoid = self.geometry() if self.isVisible() else None
            motion, fx = self.answers.say(latest['text'], self.pet, avoid_rect=avoid, skin=skin)
            if not replay and not self.pet.config['reduced_motion']:
                dur = self.pet.pack.actions[motion].duration if motion in self.pet.pack.actions else 1.8
                self.pet.player.play(motion, dur or 1.8)
                if hasattr(self.pet, 'trigger_emotion_burst'):
                    self.pet.trigger_emotion_burst(motion, fx=fx)

    def copy(self):
        selected = self.answers.view.textCursor().selectedText()
        text = selected or self.answers.copy_raw or self.answers.raw or self.input.toPlainText()
        QApplication.clipboard().setText(text)

    def reposition(self, pet):
        screen = pet.screen_area() if hasattr(pet, 'screen_area') else pet.screen().availableGeometry()
        x = pet.x() + pet.width() // 2 - self.width() // 2
        y = pet.y() + pet.height() + 4
        if y + self.height() > screen.bottom() + 1:
            y = pet.y() - self.height() - 4
        y = max(screen.top(), min(screen.bottom() - self.height() + 1, y))
        x = max(screen.left(), min(screen.right() - self.width() + 1, x))
        self.move(x, y)

    def sync_layout(self, pet):
        if self.isVisible():
            self.reposition(pet)
        if self.answers.isVisible():
            avoid = self.geometry() if self.isVisible() else None
            self.answers.reposition(pet, avoid_rect=avoid)

    def show_near(self, pet, focus=True):
        self.pet = pet
        if not self.isVisible():
            self.reposition(pet)
            self.show()
            self.raise_()
        pet.dock_open = True
        if focus:
            self.activateWindow()
            self.input.setFocus()
        else:
            self.input.clearFocus()
            self.send_button.clearFocus()
        self.leave_since = None
        self.sync_layout(pet)

    def hideEvent(self, event):
        if self.pet:
            self.pet.dock_open = False
        self.leave_since = None
        super().hideEvent(event)
        if self.pet and self.answers.isVisible():
            self.answers.reposition(self.pet, avoid_rect=None)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.input.clearFocus()
            self.hide()
            return
        super().keyPressEvent(event)

    def update_hover(self, pet, blocked=False):
        self.pet = pet
        if blocked or not pet.isVisible() or pet.config['click_through'] or pet.dragging:
            if self.isVisible():
                self.hide()
            if self.answers.isVisible() and pet.dragging:
                self.answers.reposition(pet, avoid_rect=None)
            return
        cursor = QCursor.pos()
        hover_enabled = bool(pet.config.values.get('hover_chat', False))
        margin = max(16, round(pet.width() * .08))
        near = hover_enabled and pet.frameGeometry().adjusted(-margin, -margin, margin, margin).contains(cursor)
        inside = self.isVisible() and self.frameGeometry().adjusted(-10, -10, 10, 10).contains(cursor)
        editing = self.isVisible() and ((self.input.hasFocus() and self.isActiveWindow())
                                        or bool(self.input.text().strip()))
        if near or inside or editing:
            if not self.isVisible():
                self.show_near(pet, focus=False)
            self.leave_since = None
        elif self.isVisible():
            now = time.monotonic()
            if self.leave_since is None:
                self.leave_since = now
            else:
                delay = self.hide_delay if hover_enabled else 1.2
                if now - self.leave_since >= delay:
                    self.hide()
        self.sync_layout(pet)
        pet.dock_open = self.isVisible()


class ReplyBubble(QWidget):
    PAD = 14
    TAIL = 13

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.raw = ''
        self.copy_raw = ''
        self.tone = ''
        self.emote = ''
        self.inline_emotes: list[str] = []
        self.theme: BubbleTheme = AURORA_THEMES['']
        self.bubble_style = 'card'
        self.pinned = False
        self.tail_dir = 'down'  # 'down', 'up', 'none'
        self.tail_x_ratio = 0.5
        self.remaining = 0
        self.total_duration = 8000
        self._hovered = False
        self._reduced_motion = False
        self._shimmer_phase = 0.0
        self._appear_progress = 1.0

        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.copy_reset = QTimer(self)
        self.copy_reset.setSingleShot(True)
        self.copy_reset.timeout.connect(lambda: self.copy_btn.setText('复制'))

        self.shimmer_timer = QTimer(self)
        self.shimmer_timer.setInterval(50)
        self.shimmer_timer.timeout.connect(self._tick_shimmer)

        self.appear_anim = QVariantAnimation(self)
        self.appear_anim.setDuration(240)
        self.appear_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.appear_anim.valueChanged.connect(self._on_appear)

        self.bubble_layout = 'card'
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setSpacing(6)

        self.header_widget = QWidget()
        self.header_widget.setStyleSheet('background: transparent;')
        row = QHBoxLayout(self.header_widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.badge = QLabel('✦ 哈基米')
        self.badge.setObjectName('bubbleBadge')
        row.addWidget(self.badge)
        row.addStretch()

        self.pin_btn = QPushButton('📌')
        self.pin_btn.setObjectName('bubbleIcon')
        self.pin_btn.setToolTip('常驻 / 自动收起切换')
        self.pin_btn.setFixedHeight(22)
        self.pin_btn.clicked.connect(self.toggle_pin)
        row.addWidget(self.pin_btn)

        self.copy_btn = QPushButton('复制')
        self.copy_btn.setObjectName('bubbleBtn')
        self.copy_btn.setFixedHeight(22)
        self.copy_btn.clicked.connect(self.copy_text)
        row.addWidget(self.copy_btn)

        self.close_btn = QPushButton('×')
        self.close_btn.setObjectName('bubbleIcon')
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.clicked.connect(self.hide)
        row.addWidget(self.close_btn)

        self.root_layout.addWidget(self.header_widget)

        self.view = SafeBrowser()
        self.view.setOpenExternalLinks(False)
        self.view.setFrameShape(QFrame.Shape.NoFrame)
        self.view.anchorClicked.connect(lambda url: QDesktopServices.openUrl(url) if url.scheme() in ('https', 'http') else None)
        self.root_layout.addWidget(self.view)

    def _on_appear(self, val):
        self._appear_progress = float(val)
        self.setWindowOpacity(max(0.05, min(1.0, self._appear_progress)))
        self.update()

    def _tick_shimmer(self):
        if not self.isVisible():
            self.shimmer_timer.stop()
            return
        self._shimmer_phase = (self._shimmer_phase + 0.14) % math.tau
        self.update()

    def copy_text(self):
        text = self.view.textCursor().selectedText() or self.copy_raw or self.raw
        QApplication.clipboard().setText(text)
        self.copy_btn.setText('已复制')
        self.copy_reset.start(1400)

    def toggle_pin(self):
        self.pinned = not self.pinned
        if self.pinned:
            self.timer.stop()
        elif self.isVisible():
            self.remaining = max(5000, self.remaining or 8000)
            self.total_duration = max(self.total_duration, self.remaining)
            if not self.underMouse():
                self.timer.start(self.remaining)
        self._apply_pin_style()
        self.update()

    def _apply_pin_style(self):
        accent = self.theme.accent
        fg = '#181126' if self.theme.dark else '#ffffff'
        if self.pinned:
            self.pin_btn.setStyleSheet(
                f'QPushButton#bubbleIcon{{background:{accent};color:{fg};border:1px solid {accent};border-radius:10px;padding:1px 6px;font-size:8.5pt;font-weight:700;}}'
            )
            self.pin_btn.setToolTip('已常驻（点击恢复自动收起）')
        else:
            self.pin_btn.setStyleSheet('')
            self.pin_btn.setToolTip('点击常驻显示')

    def _apply_margins(self):
        if self.bubble_layout == 'compact':
            top_pad = self.PAD + (self.TAIL if self.tail_dir == 'up' else 0) + 8
            bottom_pad = self.PAD + (self.TAIL if self.tail_dir == 'down' else 0) + 10
            side_pad = self.PAD + 14
        else:
            top_pad = self.PAD + (self.TAIL if self.tail_dir == 'up' else 0) + 12
            bottom_pad = self.PAD + (self.TAIL if self.tail_dir == 'down' else 0) + 14
            side_pad = self.PAD + 16
        self.root_layout.setContentsMargins(side_pad, top_pad, side_pad, bottom_pad)

    def say(self, text, pet, *, avoid_rect=None, skin=None):
        active_skin = skin or (pet.config['bubble_skin'] if pet else 'aurora')
        parsed = parse_reply_directives(text, skin=active_skin)
        self.tone = parsed['tone']
        self.theme = parsed['theme']
        self.bubble_style = parsed['style']
        self.bubble_layout = parsed['layout']
        self.pinned = parsed['pinned']
        self.raw = parsed['body']
        self.copy_raw = strip_emote_tags(self.raw) or self.raw
        self.emote = parsed.get('emote', '')
        self.inline_emotes = list(parsed.get('inline_emotes') or [])
        self._reduced_motion = bool(pet.config['reduced_motion']) if pet else False
        self.badge.setText(parsed['title'])

        is_compact = (self.bubble_layout == 'compact')
        self.header_widget.setVisible(not is_compact)
        self.root_layout.setSpacing(0 if is_compact else 6)

        render_source = self.raw
        if self.emote and not self.inline_emotes:
            render_source = f'{self.raw} [emote:{self.emote}]'

        t = self.theme
        btn_bg = 'rgba(255, 255, 255, 22)' if t.dark else 'rgba(255, 255, 255, 165)'
        btn_hover = 'rgba(255, 255, 255, 42)' if t.dark else 'rgba(255, 255, 255, 240)'
        btn_border = 'rgba(255, 255, 255, 45)' if t.dark else 'rgba(155, 130, 195, 105)'
        scroll_handle = 'rgba(200, 175, 245, 120)' if t.dark else 'rgba(150, 120, 200, 125)'
        font_pt = '11.5pt' if is_compact else '10pt'

        self.setStyleSheet(STYLE + f'''
            QLabel#bubbleBadge {{
                background: {t.badge_bg};
                color: {t.badge_fg};
                border: 1px solid {t.border_start};
                border-radius: 10px;
                padding: 2px 10px;
                font-weight: 700;
                font-size: 8.5pt;
            }}
            QTextBrowser {{
                color: {t.ink};
                background: transparent;
                border: 0;
                padding: 0;
                font-size: {font_pt};
                selection-background-color: {t.badge_bg};
            }}
            QScrollBar::handle:vertical {{ background: {scroll_handle}; }}
            QPushButton#bubbleBtn, QPushButton#bubbleIcon {{
                color: {t.sub_ink};
                background: {btn_bg};
                border: 1px solid {btn_border};
                border-radius: 10px;
                padding: 1px 8px;
                font-size: 8.5pt;
            }}
            QPushButton#bubbleIcon {{ padding: 1px 5px; }}
            QPushButton#bubbleBtn:hover, QPushButton#bubbleIcon:hover {{
                background: {btn_hover};
                border-color: {t.accent};
                color: {t.accent};
            }}
        ''')
        self._apply_pin_style()

        screen_w = (pet.screen_area() if hasattr(pet, 'screen_area') else pet.screen().availableGeometry()).width()
        if is_compact:
            doc_css = (
                f'body {{ color: {t.ink}; line-height: 1.4; }} '
                f'p {{ text-align: center; margin: 0; font-weight: 700; }} '
                f'code {{ background: {t.badge_bg}; color: {t.badge_fg}; padding: 1px 5px; border-radius: 4px; }} '
                f'a {{ color: {t.accent}; text-decoration: none; }}'
            )
            rendered_html, used_inline = render_markdown_with_emotes(
                render_source, doc_css, inline_size=34, block_size=64,
            )
            self.inline_emotes = used_inline
            self.view.document().setDefaultStyleSheet(doc_css)
            self.view.setHtml(rendered_html)
            self.view.document().setTextWidth(-1)
            ideal_w = math.ceil(self.view.document().idealWidth())
            inner_w = int(min(272, max(88, ideal_w + 18)))
            self.view.document().setTextWidth(inner_w - 4)
            content_h = int(self.view.document().size().height())
            width = inner_w + (self.PAD + 14) * 2
            min_compact_h = 54 if used_inline else 44
            max_compact_h = 168 if used_inline else 136
            card_h = min(max_compact_h, max(min_compact_h, content_h + 20))
        else:
            max_inner = 480 if self.bubble_layout == 'wide' else 360
            min_inner = 300 if self.bubble_layout == 'wide' else 230
            inner_w = min(max_inner, max(min_inner, screen_w - 60))
            width = inner_w + (self.PAD + 16) * 2
            doc_css = (
                f'body {{ color: {t.ink}; line-height: 1.55; }} '
                f'code {{ background: {t.badge_bg}; color: {t.badge_fg}; padding: 1px 5px; border-radius: 4px; }} '
                f'a {{ color: {t.accent}; text-decoration: none; }} '
                f'blockquote {{ border-left: 3px solid {t.accent}; padding-left: 8px; color: {t.sub_ink}; }}'
            )
            rendered_html, used_inline = render_markdown_with_emotes(
                render_source, doc_css, inline_size=38, block_size=76,
            )
            self.inline_emotes = used_inline
            self.view.document().setDefaultStyleSheet(doc_css)
            self.view.setHtml(rendered_html)
            self.view.document().setTextWidth(inner_w - 6)
            content_h = int(self.view.document().size().height())
            max_card_h = 410 if self.bubble_layout == 'wide' else 330
            card_h = min(max_card_h, max(82, content_h + 48))

        total_h = card_h + self.PAD * 2 + self.TAIL
        self.resize(width, total_h)
        self.reposition(pet, avoid_rect=avoid_rect)
        self.view.verticalScrollBar().setValue(0)
        self.total_duration = max(8500, min(32000, 5500 + len(self.raw) * 105))
        self.remaining = self.total_duration
        if self.pinned:
            self.timer.stop()
        else:
            self.timer.start(self.remaining)

        self.appear_anim.stop()
        if self._reduced_motion:
            self._appear_progress = 1.0
            self.setWindowOpacity(1.0)
            self.shimmer_timer.stop()
        else:
            self._appear_progress = 0.0
            self.setWindowOpacity(0.05)
            self.appear_anim.setStartValue(0.0)
            self.appear_anim.setEndValue(1.0)
            self.appear_anim.start()
            self.shimmer_timer.start()

        self.show()
        self.raise_()
        self.update()
        if self.underMouse():
            self.enterEvent(None)
        return parsed['motion'], parsed['fx']

    def reposition(self, pet, avoid_rect=None):
        screen = pet.screen_area() if hasattr(pet, 'screen_area') else pet.screen().availableGeometry()
        pet_cx = pet.x() + pet.width() // 2
        w, h = self.width(), self.height()
        gap = 6

        top_anchor = pet.y()
        if avoid_rect is not None and avoid_rect.bottom() <= pet.y() + 12:
            top_anchor = min(top_anchor, avoid_rect.top())
        y_above = top_anchor - h - gap

        bottom_anchor = pet.y() + pet.height()
        if avoid_rect is not None and avoid_rect.top() >= pet.y() + pet.height() - 12:
            bottom_anchor = max(bottom_anchor, avoid_rect.bottom())
        y_below = bottom_anchor + gap

        x = max(screen.left() + 4, min(screen.right() - w - 4, pet_cx - w // 2))

        if y_above >= screen.top() + 4:
            self.tail_dir = 'down'
            y = y_above
        elif y_below + h <= screen.bottom() - 4:
            self.tail_dir = 'up'
            y = y_below
        else:
            self.tail_dir = 'none'
            left_x = pet.x() - w - 8
            right_x = pet.x() + pet.width() + 8
            if left_x >= screen.left() + 4:
                x = left_x
            elif right_x + w <= screen.right() - 4:
                x = right_x
            y = max(screen.top() + 4, min(screen.bottom() - h - 4, pet.y() + (pet.height() - h) // 2))

        card_left = x + self.PAD
        card_w = max(1, w - self.PAD * 2)
        self.tail_x_ratio = max(0.18, min(0.82, (pet_cx - card_left) / card_w))
        self._apply_margins()
        self.move(x, y)
        self.update()

    def enterEvent(self, event):
        self._hovered = True
        if self.timer.isActive():
            self.remaining = max(1800, self.timer.remainingTime())
            self.timer.stop()
        self.update()
        if event is not None:
            super().enterEvent(event)

    def leaveEvent(self, event):
        self._hovered = False
        if self.isVisible() and not self.pinned and self.remaining:
            self.timer.start(self.remaining)
        self.update()
        super().leaveEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        self.shimmer_timer.stop()
        self.appear_anim.stop()
        self.remaining = 0
        self._hovered = False
        super().hideEvent(event)

    def paintEvent(self, event):
        t = self.theme
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 轻微入场上浮位移
        float_dy = (1.0 - self._appear_progress) * 6.0 if not self._reduced_motion else 0.0
        top_y = self.PAD + (self.TAIL if self.tail_dir == 'up' else 0) + float_dy
        bot_y = self.height() - self.PAD - (self.TAIL if self.tail_dir == 'down' else 0) + float_dy
        card = QRectF(self.PAD, top_y, self.width() - self.PAD * 2, max(38.0, bot_y - top_y))
        if self.bubble_layout == 'compact':
            radius = min(22.0, card.height() * 0.45)
        else:
            radius = 23.0 if self.bubble_style == 'thought' else 19.0
        tx = card.left() + card.width() * self.tail_x_ratio

        use_unified_tail = (self.bubble_style != 'thought') and (self.tail_dir in ('down', 'up'))
        shape = (unified_bubble_path(card, self.tail_dir, tx, self.TAIL - 1.5, radius)
                 if use_unified_tail else None)

        # 1. 多层情绪氛围辉光阴影
        glow = QColor(t.glow)
        shadow_base = QColor(12, 8, 28) if t.dark else glow
        for expand, dy, alpha in ((6.0, 3.8, 12 if not t.dark else 26),
                                  (3.4, 2.3, 18 if not t.dark else 36),
                                  (1.5, 1.1, 24 if not t.dark else 48)):
            painter.save()
            painter.setPen(Qt.PenStyle.NoPen)
            c = QColor(shadow_base)
            c.setAlpha(alpha)
            painter.setBrush(c)
            if shape is not None:
                painter.translate(0, dy)
                painter.drawPath(shape)
            else:
                painter.drawRoundedRect(card.adjusted(-expand, -expand + dy, expand, expand + dy),
                                        radius + expand, radius + expand)
            painter.restore()

        # 2. 主体背景渐变填充
        bg_grad = QLinearGradient(card.topLeft(), card.bottomRight())
        bg_grad.setColorAt(0.0, QColor(t.top))
        bg_grad.setColorAt(1.0, QColor(t.bottom))
        border_w = 2.1 if self.bubble_style in ('highlight', 'cyber') else 1.65
        border_pen = gradient_pen(card, t.border_start, t.border_end, border_w)

        painter.setPen(border_pen)
        painter.setBrush(bg_grad)
        if shape is not None:
            painter.drawPath(shape)
        else:
            painter.drawRoundedRect(card, radius, radius)

        # 3. 内部剪裁区：顶部琉璃反光 + 角落四角星芒水印 + 情绪装饰
        painter.save()
        clip_path = QPainterPath()
        clip_path.addRoundedRect(card.adjusted(1.5, 1.5, -1.5, -1.5), max(4.0, radius - 1.5), max(4.0, radius - 1.5))
        painter.setClipPath(clip_path)

        # 顶部柔和玻璃高光带
        gloss = QLinearGradient(card.topLeft(), QPointF(card.left(), card.top() + 34))
        gloss.setColorAt(0.0, QColor(255, 255, 255, 36 if t.dark else 145))
        gloss.setColorAt(1.0, QColor(255, 255, 255, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gloss)
        painter.drawRect(QRectF(card.left(), card.top(), card.width(), 34))

        # 右下角柔光氛围晕 + 呼吸四角星芒水印
        pulse = 0.5 + 0.5 * math.sin(self._shimmer_phase) if not self._reduced_motion else 0.5
        rad = QRadialGradient(QPointF(card.right() - 22, card.bottom() - 18), 64)
        rad_col = QColor(t.accent2)
        rad_col.setAlpha(int((28 if t.dark else 26) + 14 * pulse))
        rad.setColorAt(0.0, rad_col)
        rad.setColorAt(1.0, QColor(t.accent2).lighter(120) if False else QColor(0, 0, 0, 0))
        painter.setBrush(rad)
        painter.drawEllipse(QPointF(card.right() - 22, card.bottom() - 18), 64, 64)

        star1 = QColor(t.accent)
        star1.setAlpha(int((55 if t.dark else 42) + 28 * pulse))
        star2 = QColor(t.accent2)
        star2.setAlpha(int((48 if t.dark else 36) + 26 * (1.0 - pulse)))
        if t.particle == 'heart':
            draw_heart(painter, QPointF(card.right() - 22, card.bottom() - 18), 7.5 + 1.0 * pulse, star1, -12)
            draw_four_point_star(painter, QPointF(card.right() - 38, card.bottom() - 12), 4.2, star2)
        else:
            draw_four_point_star(painter, QPointF(card.right() - 22, card.bottom() - 18), 8.2 + 1.1 * pulse, star1)
            draw_four_point_star(painter, QPointF(card.right() - 37, card.bottom() - 10), 4.0 + 0.6 * (1.0 - pulse), star2, rotation_deg=15)

        # 高亮 / 赛博样式：顶部双色流光装饰条
        if self.bubble_style in ('highlight', 'cyber'):
            bar = QRectF(card.left() + 20, card.top() + 3.0, card.width() - 40, 3.2)
            bar_grad = QLinearGradient(bar.topLeft(), bar.topRight())
            bar_grad.setColorAt(0.0, QColor(t.border_start))
            bar_grad.setColorAt(0.5, QColor(t.accent2))
            bar_grad.setColorAt(1.0, QColor(t.border_end))
            painter.setBrush(bar_grad)
            painter.drawRoundedRect(bar, 1.6, 1.6)

        # 底部流光倒计时细条（非常驻状态下优雅提示剩余时间）
        if not self.pinned and self.total_duration > 0:
            rem = self.timer.remainingTime() if self.timer.isActive() else self.remaining
            ratio = max(0.0, min(1.0, rem / float(self.total_duration)))
            track = QRectF(card.left() + 18, card.bottom() - 5.2, card.width() - 36, 2.6)
            track_bg = QColor(255, 255, 255, 26 if t.dark else 90)
            painter.setBrush(track_bg)
            painter.drawRoundedRect(track, 1.3, 1.3)
            if ratio > 0.01:
                fill_rect = QRectF(track.left(), track.top(), track.width() * ratio, track.height())
                pgrad = QLinearGradient(track.topLeft(), track.topRight())
                pgrad.setColorAt(0.0, QColor(t.border_start))
                pgrad.setColorAt(1.0, QColor(t.accent2 if self._hovered else t.border_end))
                painter.setBrush(pgrad)
                painter.drawRoundedRect(fill_rect, 1.3, 1.3)

        painter.restore()

        # 4. 内层微光描边
        inner_alpha = 42 if t.dark else 185
        painter.setPen(QPen(QColor(255, 255, 255, inner_alpha), 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(card.adjusted(1.5, 1.5, -1.5, -1.5), max(4.0, radius - 1.5), max(4.0, radius - 1.5))

        # 5. 思考云模式：双圆点泡泡尾巴
        if self.bubble_style == 'thought' and self.tail_dir in ('down', 'up'):
            painter.setPen(QPen(QColor(t.border_start), 1.5))
            painter.setBrush(QColor(t.bottom if self.tail_dir == 'down' else t.top))
            if self.tail_dir == 'down':
                painter.drawEllipse(QPointF(tx, card.bottom() + 4.8), 5.6, 4.3)
                painter.drawEllipse(QPointF(tx - 6.0, card.bottom() + 11.0), 3.2, 2.6)
            else:
                painter.drawEllipse(QPointF(tx, card.top() - 4.8), 5.6, 4.3)
                painter.drawEllipse(QPointF(tx - 6.0, card.top() - 11.0), 3.2, 2.6)


def capture_screen(screen):
    pixmap = screen.grabWindow(0)
    if pixmap.isNull():
        return b''
    image = pixmap.toImage().scaled(QSize(1560, 1560), Qt.AspectRatioMode.KeepAspectRatio,
                                    Qt.TransformationMode.SmoothTransformation) if max(pixmap.width(), pixmap.height()) > 1560 else pixmap.toImage()
    for quality in (80, 67, 54):
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        if image.save(buffer, 'JPEG', quality) and len(data) <= 240000:
            return bytes(data)
    image = image.scaled(QSize(1080, 1080), Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    return bytes(data) if image.save(buffer, 'JPEG', 56) and len(data) <= 240000 else b''


class ScreenshotPrompt(QDialog):
    def __init__(self, image, send, parent):
        super().__init__(parent, Qt.WindowType.Tool)
        self.setWindowTitle('截屏请哈基米评论')
        self.setStyleSheet(STYLE)
        layout = QVBoxLayout(self)
        preview = QLabel()
        preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = QPixmap()
        pixmap.loadFromData(image)
        preview.setPixmap(pixmap.scaled(560, 300, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        layout.addWidget(preview)
        prompt = ChatInput()
        prompt.setAccessibleName('给哈基米的截图提示')
        prompt.setPlaceholderText('想让哈基米看看什么？')
        layout.addWidget(prompt)
        row = QHBoxLayout()
        row.addStretch()
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        submit = QPushButton('发送截图')
        submit.setObjectName('primary')
        submit.setDefault(True)
        row.addWidget(submit)
        layout.addLayout(row)
        error = QLabel()
        layout.addWidget(error)

        def submit_prompt():
            if not submit.isEnabled():
                return
            submit.setEnabled(False)
            if send(prompt.text().strip() or '请评论这张截图。', image=image):
                self.accept()
            else:
                error.setText('截图没有加入队列，请重试。')
                submit.setEnabled(True)

        submit.clicked.connect(submit_prompt)
        prompt.submitted.connect(submit_prompt)
        prompt.setFocus()


class Settings(QDialog):
    applied = Signal()
    _test_result = Signal(bool, str)

    def __init__(self, config, bridge):
        super().__init__()
        self.config = config
        self.bridge = bridge
        self.controls = {}
        self.setWindowTitle('哈基米 · 设置')
        self.resize(740, 680)
        self.setStyleSheet(STYLE)
        self._test_result.connect(self._on_api_test_done)
        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        title = QLabel('哈基米设置')
        title.setObjectName('title')
        root.addWidget(title)
        tabs = QTabWidget()
        root.addWidget(tabs, 1)
        forms = {}
        for name in ('形象', '动画', '互动', '聊天连接', '通知', '隐私', '快捷键', '启动'):
            widget = QWidget()
            form = QFormLayout(widget)
            form.setContentsMargins(20, 20, 20, 20)
            form.setSpacing(14)
            forms[name] = form
            tabs.addTab(widget, name)
        self.number(forms['形象'], 'scale', '大小', .5, 2.5, .1)
        self.number(forms['形象'], 'opacity', '透明度', .25, 1, .05)
        self.combo(forms['形象'], 'bubble_skin', '气泡主题皮肤', BUBBLE_SKINS)
        self.combo(forms['形象'], 'accessories_mode', '头顶小配饰', [
            ('auto', '自动（深夜/睡觉戴睡帽）'),
            ('sleepcap', '常戴星月小睡帽'),
            ('crown', '常戴星芒小皇冠'),
            ('beret', '常戴星夜画家贝雷帽'),
            ('bow', '常戴粉紫星芒蝴蝶结'),
            ('sprout', '常戴星芒小芽芽'),
            ('off', '关闭配饰'),
        ])
        self.check(forms['形象'], 'emotion_effects', '桌宠情绪微特效（星芒 / 爱心 / Zzz 等）')
        self.number(forms['动画'], 'fps', '帧率', 10, 60, 1, True)
        self.check(forms['动画'], 'reduced_motion', '减少动作幅度')
        self.check(forms['动画'], 'spontaneous_actions', '自然互动与闲置小动作')
        packs = [('default', '哈基米 · 反重力原版猫猫')] + [(p.name, p.name) for p in (DATA / 'packs').glob('*') if (p / 'pack.json').exists()]
        self.combo(forms['动画'], 'pack', '动作皮肤', packs)
        import_button = QPushButton('导入动作皮肤 ZIP')
        import_button.clicked.connect(self.import_skin)
        forms['动画'].addRow(import_button)
        self.combo(forms['互动'], 'persona_mode', '人格模式', PERSONA_OPTIONS)
        self.persona_desc = QLabel(get_persona(self.config['persona_mode']).description)
        self.persona_desc.setObjectName('subtitle')
        self.persona_desc.setWordWrap(True)
        forms['互动'].addRow('', self.persona_desc)
        self.controls['persona_mode'].currentIndexChanged.connect(
            lambda _idx: self.persona_desc.setText(get_persona(self.controls['persona_mode'].currentData()).description)
        )
        self.combo(forms['互动'], 'special_mode', '特殊模式（独立技能）', special_mode_options())
        self.special_mode_desc = QLabel(get_special_mode(self.config['special_mode']).description)
        self.special_mode_desc.setObjectName('subtitle')
        self.special_mode_desc.setWordWrap(True)
        forms['互动'].addRow('', self.special_mode_desc)
        self.controls['special_mode'].currentIndexChanged.connect(
            lambda _idx: self.special_mode_desc.setText(get_special_mode(self.controls['special_mode'].currentData()).description)
        )
        self.combo(forms['互动'], 'mode', '活动模式', [('free', '自由停放（可随意拖动）'), ('fixed', '固定右下角'), ('follow', '跟随鼠标'), ('roam', '自由漫游')])
        for key, label in [('gravity', '拖放后自然落下'), ('window_standing', '停在普通窗口顶部'), ('click_through', '鼠标穿透'), ('topmost', '置顶'), ('quiet', '安静模式')]:
            self.check(forms['互动'], key, label)
        self.check(forms['互动'], 'duck_sound', '猫猫头小黄鸭音效')
        self.check(forms['互动'], 'auto_screen_read', '自动读屏幕（定时截屏并用黑话锐评）')
        self.number(forms['互动'], 'auto_screen_interval', '自动读屏间隔（秒）', 15, 3600, 15, True)
        self.controls['auto_screen_interval'].setSuffix(' 秒')
        self.line(forms['互动'], 'auto_screen_prompt', '自动读屏黑话指令')
        self.controls['auto_screen_prompt'].setPlaceholderText(DEFAULT_AUTO_SCREEN_PROMPT)
        self.combo(forms['聊天连接'], 'backend_mode', 'AI 接入模式', [
            ('api', '自接 API（OpenAI 兼容 / Gemini / DeepSeek / Ollama，推荐开箱即用）'),
            ('gemini_mcp', 'Google Gemini 网页 + MCP 接入（进阶，免 API 费）'),
        ])

        api_group = QGroupBox('自接 API 配置（支持多模态读屏 + 网易云音乐 + 58 款游戏黑话工具）')
        api_form = QFormLayout(api_group)
        api_form.setSpacing(10)
        preset_opts = [(code, label) for code, label, _url, _mdl in API_PRESETS]
        self.combo(api_form, 'api_provider', '服务商预设', preset_opts)
        self.line(api_form, 'api_base_url', 'API Base URL')
        self.controls['api_base_url'].setPlaceholderText('https://api.openai.com/v1')
        self.line(api_form, 'api_key', 'API Key')
        self.controls['api_key'].setEchoMode(QLineEdit.EchoMode.Password)
        self.controls['api_key'].setPlaceholderText('sk-...（仅保存在本机 data/settings.json，本地 Ollama 可留空）')
        self.line(api_form, 'api_model', '模型名称')
        self.controls['api_model'].setPlaceholderText('gpt-4o-mini / gemini-2.5-flash / deepseek-chat')
        api_btn_row = QHBoxLayout()
        show_key_btn = QPushButton('显示/隐藏 Key')
        show_key_btn.clicked.connect(lambda: self.controls['api_key'].setEchoMode(
            QLineEdit.EchoMode.Normal if self.controls['api_key'].echoMode() == QLineEdit.EchoMode.Password
            else QLineEdit.EchoMode.Password
        ))
        self.test_api_btn = QPushButton('测试 API 连通性')
        self.test_api_btn.clicked.connect(self._run_api_test)
        reset_chat_btn = QPushButton('清空当前会话记忆')
        reset_chat_btn.clicked.connect(lambda: (bridge.new_chat(), self.feedback.setText('已开启全新对话记忆喵！')))
        api_btn_row.addWidget(show_key_btn)
        api_btn_row.addWidget(self.test_api_btn)
        api_btn_row.addWidget(reset_chat_btn)
        api_form.addRow(api_btn_row)
        forms['聊天连接'].addRow(api_group)

        self.controls['api_provider'].currentIndexChanged.connect(self._apply_api_preset)

        mcp_group = QGroupBox('Google Gemini MCP 进阶接入（需配合 Cloudflare Tunnel / ngrok / VPS HTTPS 隧道）')
        mcp_form = QFormLayout(mcp_group)
        mcp_form.setSpacing(10)
        self.number(mcp_form, 'mcp_port', '本地 MCP 端口', 1024, 65535, 1, True)
        self.line(mcp_form, 'mcp_public_url', '自定义公网 HTTPS 地址')
        self.controls['mcp_public_url'].setPlaceholderText('可选：https://你的隧道域名/hakimi-mcp')
        self.line(mcp_form, 'mcp_browser_exe', 'Chrome/Edge 路径（留空自动检测）')
        self.controls['mcp_browser_exe'].setPlaceholderText('留空自动寻找系统 Chrome / Edge')
        mcp_btn_row = QHBoxLayout()
        copy_local = QPushButton('复制本地 MCP 地址')
        copy_local.clicked.connect(lambda: (
            QApplication.clipboard().setText(local_mcp_endpoint(self.controls['mcp_port'].value())),
            self.feedback.setText('已复制本地 MCP 地址：' + local_mcp_endpoint(self.controls['mcp_port'].value())),
        ))
        connection = QPushButton('打开 Gemini 关联应用')
        connection.clicked.connect(bridge.open_connector)
        open_guide = QPushButton('查看 MCP 接入教程')
        open_guide.clicked.connect(self._open_mcp_guide)
        mcp_btn_row.addWidget(copy_local)
        mcp_btn_row.addWidget(connection)
        mcp_btn_row.addWidget(open_guide)
        mcp_form.addRow(mcp_btn_row)
        forms['聊天连接'].addRow(mcp_group)

        self.line(forms['互动'], 'cloudmusic_exe', '网易云音乐路径（留空自动检测）')
        self.controls['cloudmusic_exe'].setPlaceholderText('默认自动识别注册表与运行进程，无需手填')

        connection_note = QLabel(bridge.detail)
        connection_note.setWordWrap(True)
        bridge.state_changed.connect(lambda _state, detail: connection_note.setText(detail))
        forms['聊天连接'].addRow('当前状态', connection_note)
        self.number(forms['通知'], 'reminder_minutes', '休息提醒（分钟，0 关闭）', 0, 240, 5, True)
        hint = QLabel('提醒默认为关闭。只提醒，不自动打开录音。')
        hint.setObjectName('subtitle')
        forms['通知'].addRow(hint)
        self.todo = QListWidget()
        for todo in config['todos']:
            if isinstance(todo, dict):
                self.add_todo(todo.get('text', ''), todo.get('done', False))
        forms['通知'].addRow('本地待办', self.todo)
        self.todo_input = QLineEdit()
        self.todo_input.setPlaceholderText('记一条待办')
        forms['通知'].addRow(self.todo_input)
        row = QHBoxLayout()
        add = QPushButton('记下')
        add.clicked.connect(lambda: self.add_todo(self.todo_input.text()))
        row.addWidget(add)
        remove = QPushButton('删掉所选')
        remove.clicked.connect(lambda: self.todo.takeItem(self.todo.currentRow()))
        row.addWidget(remove)
        forms['通知'].addRow(row)
        privacy = QLabel('所有 API Key、消息队列、聊天记录与设置仅保存在本机 data/ 目录，不会上传到任何第三方服务器。')
        privacy.setWordWrap(True)
        forms['隐私'].addRow(privacy)
        data = QPushButton('打开本地设置目录')
        data.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(DATA))))
        forms['隐私'].addRow(data)
        clear = QPushButton('清空本地待办和互动状态')
        clear.clicked.connect(self.clear_local)
        forms['隐私'].addRow(clear)
        self.line(forms['快捷键'], 'hotkey_show', '显示 / 解除穿透')
        self.line(forms['快捷键'], 'hotkey_chat', '打开聊天')
        self.line(forms['快捷键'], 'hotkey_screenshot', '截屏请哈基米评论')
        self.check(forms['启动'], 'startup', '随 Windows 登录启动')
        desc = QLabel('便携程序，不需要管理员权限。\n关闭开机启动后，可以直接移走程序目录。')
        desc.setWordWrap(True)
        forms['启动'].addRow(desc)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setObjectName('subtitle')
        root.addWidget(self.feedback)
        bottom = QHBoxLayout()
        bottom.addStretch()
        close = QPushButton('收起')
        close.clicked.connect(self.hide)
        bottom.addWidget(close)
        save = QPushButton('保存')
        save.setObjectName('primary')
        save.clicked.connect(self.save)
        bottom.addWidget(save)
        root.addLayout(bottom)

    def line(self, form, key, label):
        value = QLineEdit(str(self.config[key]))
        self.controls[key] = value
        form.addRow(label, value)

    def check(self, form, key, label):
        value = QCheckBox(label)
        value.setChecked(bool(self.config[key]))
        self.controls[key] = value
        form.addRow(value)

    def number(self, form, key, label, low, high, step, integer=False):
        value = QSpinBox() if integer else QDoubleSpinBox()
        value.setRange(low, high)
        value.setSingleStep(step)
        value.setValue(int(self.config[key]) if integer else self.config[key])
        self.controls[key] = value
        form.addRow(label, value)

    def combo(self, form, key, label, options):
        value = QComboBox()
        for code, text in options:
            value.addItem(text, code)
        value.setCurrentIndex(max(0, value.findData(self.config[key])))
        self.controls[key] = value
        form.addRow(label, value)

    def _apply_api_preset(self):
        code = self.controls['api_provider'].currentData()
        for p_code, _label, p_url, p_model in API_PRESETS:
            if p_code == code and p_code != 'custom':
                self.controls['api_base_url'].setText(p_url)
                self.controls['api_model'].setText(p_model)
                break

    def _run_api_test(self):
        import threading
        base_url = self.controls['api_base_url'].text().strip()
        api_key = self.controls['api_key'].text().strip()
        model = self.controls['api_model'].text().strip()
        self.test_api_btn.setEnabled(False)
        self.feedback.setText('正在测试 API 连通性喵…')

        def worker():
            ok, msg = test_api_connection(base_url, api_key, model)
            self._test_result.emit(ok, msg)

        threading.Thread(target=worker, name='hakimi-api-test', daemon=True).start()

    def _on_api_test_done(self, ok: bool, msg: str):
        self.test_api_btn.setEnabled(True)
        self.feedback.setText(('✅ ' if ok else '❌ ') + msg)

    def _open_mcp_guide(self):
        guide = ROOT / 'docs' / 'GEMINI_MCP_GUIDE.md'
        if guide.is_file():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(guide)))
        else:
            self.feedback.setText('MCP 接入教程位于项目 docs/GEMINI_MCP_GUIDE.md。')

    def import_skin(self):
        file, _ = QFileDialog.getOpenFileName(self, '选择动作皮肤', '', 'Pet pack (*.zip)')
        if file:
            try:
                name = import_pack(file)
                self.controls['pack'].addItem(name, name)
                self.controls['pack'].setCurrentIndex(self.controls['pack'].findData(name))
                self.feedback.setText('皮肤已保存在本机，保存后应用。')
            except Exception as e:
                self.feedback.setText(str(e))

    def add_todo(self, text, done=False):
        text = str(text).strip()[:500]
        if not text:
            return
        item = QListWidgetItem(text)
        item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        item.setCheckState(Qt.CheckState.Checked if done else Qt.CheckState.Unchecked)
        self.todo.addItem(item)
        if hasattr(self, 'todo_input'):
            self.todo_input.clear()

    def clear_local(self):
        self.todo.clear()
        self.config['mood'] = 0
        self.config['touch_count'] = 0
        self.config['todos'] = []
        self.config.save()
        self.feedback.setText('本地待办和触摸状态已经清空。')

    def sync_from_config(self):
        for key, control in self.controls.items():
            if key not in self.config.values:
                continue
            val = self.config[key]
            if isinstance(control, QLineEdit):
                control.setText(str(val))
            elif isinstance(control, QCheckBox):
                control.setChecked(bool(val))
            elif isinstance(control, QComboBox):
                control.setCurrentIndex(max(0, control.findData(val)))
            elif isinstance(control, QSpinBox):
                control.setValue(int(round(float(val))))
            elif isinstance(control, QDoubleSpinBox):
                control.setValue(float(val))

    def showEvent(self, event):
        self.sync_from_config()
        super().showEvent(event)

    def save(self):
        values = {}
        for key, control in self.controls.items():
            if isinstance(control, QLineEdit):
                values[key] = control.text().strip()
            elif isinstance(control, QCheckBox):
                values[key] = control.isChecked()
            elif isinstance(control, QComboBox):
                values[key] = control.currentData()
            else:
                values[key] = control.value()
        if not values.get('auto_screen_prompt'):
            values['auto_screen_prompt'] = DEFAULT_AUTO_SCREEN_PROMPT
            self.controls['auto_screen_prompt'].setText(DEFAULT_AUTO_SCREEN_PROMPT)
        if values['startup'] != self.config['startup']:
            if not getattr(sys, 'frozen', False):
                self.feedback.setText('开机启动请在打包后的程序中设置。')
                return
            try:
                startup(values['startup'], sys.executable)
            except OSError as e:
                self.feedback.setText(str(e))
                return
        self.config.values.update(values)
        self.config['todos'] = [dict(text=self.todo.item(i).text(), done=self.todo.item(i).checkState() == Qt.CheckState.Checked) for i in range(self.todo.count())]
        try:
            self.config.save()
            self.applied.emit()
            self.feedback.setText('保存好了，master 喵。')
        except Exception as e:
            self.feedback.setText(str(e))
