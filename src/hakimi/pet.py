from __future__ import annotations

import datetime
import logging
import math
import os
import random
import threading
import time
from collections import OrderedDict

from PySide6.QtCore import QPoint,QPointF,QRect,QRectF,Qt,QTimer,Signal,QEasingCurve,QVariantAnimation,QEvent,QSize
from PySide6.QtGui import QPainter,QPixmap,QCursor,QRegion,QImage,QColor,QFont,QRadialGradient
from PySide6.QtWidgets import QApplication,QWidget,QMenu,QInputDialog

from .config import DATA, ROOT
from .animation import AssetPack,AnimationPlayer,Emotion
from .behavior import CompanionBehavior,reaction_pose
from .music import control_music
from .personas import PERSONAS, get_persona, normalize_persona, sync_style_rule_file
from .special_modes import (
    DEFAULT_SPECIAL_MODE,
    get_special_mode,
    list_special_modes,
    normalize_special_mode,
    sync_special_mode_file,
)
from .platform_win import (click_through,platforms,window_rect,available_memory_mb,
                           input_idle_seconds,neighbor_pet_rect,is_screen_fullscreen)
from .sound import DuckSound
from .theme import (BUBBLE_SKINS, BUBBLE_SKIN_KEYS, CHAT_DOCK_STYLES, DARK_SKINS, mood_summary,
                    draw_four_point_star, draw_heart, draw_teardrop, draw_bolt)
from .widgets_fx import RadialMenu


class PetEmotionFX:
    """Lightweight vector emotion particles (stars, hearts, Zzz, drops, bolts) around the pet."""

    def __init__(self):
        self.particles: list[dict] = []
        self.rng = random.Random()
        self.last_emit = 0.0
        self.last_action = ''

    def burst(self, action: str, width: float, height: float, now: float):
        cx = width * 0.5
        top_y = height * 0.22
        if action in ('happy', 'pat', 'content', 'perk_up', 'meme_smug'):
            for _ in range(5):
                kind = 'heart' if self.rng.random() < 0.52 else 'star'
                color = self.rng.choice(('#f472b6', '#fbbf24', '#c084fc', '#fb7185'))
                self.particles.append(dict(
                    kind=kind, x=cx + self.rng.uniform(-width * 0.28, width * 0.28),
                    y=top_y + self.rng.uniform(-6, 18),
                    vx=self.rng.uniform(-16, 16), vy=self.rng.uniform(-34, -18),
                    size=self.rng.uniform(4.8, 7.6), color=color,
                    born=now, life=self.rng.uniform(0.95, 1.45),
                    rot=self.rng.uniform(-20, 20),
                ))
        elif action in ('shy', 'bashful_smile'):
            for _ in range(4):
                self.particles.append(dict(
                    kind='heart' if self.rng.random() < 0.65 else 'star',
                    x=cx + self.rng.uniform(-width * 0.24, width * 0.24),
                    y=height * 0.34 + self.rng.uniform(-8, 10),
                    vx=self.rng.uniform(-10, 10), vy=self.rng.uniform(-22, -12),
                    size=self.rng.uniform(4.4, 6.4),
                    color=self.rng.choice(('#fb7185', '#f9a8d4', '#fda4af')),
                    born=now, life=self.rng.uniform(1.0, 1.5), rot=self.rng.uniform(-15, 15),
                ))
        elif action in ('hurt', 'meme_pout', 'meme_tears'):
            for _ in range(4):
                self.particles.append(dict(
                    kind='tear', x=cx + self.rng.uniform(-width * 0.22, width * 0.22),
                    y=height * 0.28 + self.rng.uniform(-4, 12),
                    vx=self.rng.uniform(-12, 12), vy=self.rng.uniform(10, 26),
                    size=self.rng.uniform(4.8, 6.8),
                    color=self.rng.choice(('#60a5fa', '#818cf8', '#93c5fd')),
                    born=now, life=self.rng.uniform(0.9, 1.35), rot=0.0,
                ))
        elif action in ('meme_shock', 'startled'):
            for _ in range(4):
                self.particles.append(dict(
                    kind='bolt' if self.rng.random() < 0.6 else 'star',
                    x=cx + self.rng.uniform(-width * 0.30, width * 0.30),
                    y=top_y + self.rng.uniform(-10, 12),
                    vx=self.rng.uniform(-26, 26), vy=self.rng.uniform(-36, -16),
                    size=self.rng.uniform(5.8, 8.2),
                    color=self.rng.choice(('#fbbf24', '#f59e0b', '#fb7185')),
                    born=now, life=self.rng.uniform(0.75, 1.15), rot=self.rng.uniform(-18, 18),
                ))
        elif action in ('sleep', 'drowsy', 'sleepy_nod', 'yawn'):
            self.particles.append(dict(
                kind='zzz', x=cx + width * 0.16, y=height * 0.22,
                vx=self.rng.uniform(6, 13), vy=self.rng.uniform(-18, -12),
                size=self.rng.uniform(9.5, 12.5),
                color=self.rng.choice(('#a78bfa', '#818cf8', '#c4b5fd')),
                born=now, life=1.8, rot=0.0,
            ))
        elif action in ('working', 'head_tilt', 'curious', 'notice', 'attentive'):
            for _ in range(3):
                self.particles.append(dict(
                    kind='star', x=cx + self.rng.uniform(-width * 0.26, width * 0.26),
                    y=top_y + self.rng.uniform(-6, 16),
                    vx=self.rng.uniform(-12, 12), vy=self.rng.uniform(-20, -10),
                    size=self.rng.uniform(4.2, 6.4),
                    color=self.rng.choice(('#60a5fa', '#a78bfa', '#f472b6', '#fbbf24')),
                    born=now, life=self.rng.uniform(0.85, 1.3), rot=self.rng.uniform(0, 45),
                ))
        if len(self.particles) > 24:
            self.particles = self.particles[-24:]

    def burst_fx(self, fx: str, width: float, height: float, now: float):
        """Explicit particle effect burst requested by AI reply."""
        if not fx or fx == 'none':
            return
        cx = width * 0.5
        top_y = height * 0.22
        if fx == 'stars':
            for _ in range(6):
                self.particles.append(dict(
                    kind='star', x=cx + self.rng.uniform(-width * 0.32, width * 0.32),
                    y=top_y + self.rng.uniform(-10, 14),
                    vx=self.rng.uniform(-22, 22), vy=self.rng.uniform(-38, -16),
                    size=self.rng.uniform(5.0, 8.0),
                    color=self.rng.choice(('#fbbf24', '#f472b6', '#a78bfa', '#38bdf8')),
                    born=now, life=self.rng.uniform(0.95, 1.45), rot=self.rng.uniform(0, 45),
                ))
        elif fx == 'hearts':
            for _ in range(5):
                self.particles.append(dict(
                    kind='heart', x=cx + self.rng.uniform(-width * 0.28, width * 0.28),
                    y=height * 0.30 + self.rng.uniform(-8, 12),
                    vx=self.rng.uniform(-14, 14), vy=self.rng.uniform(-30, -14),
                    size=self.rng.uniform(5.0, 7.2),
                    color=self.rng.choice(('#f472b6', '#fb7185', '#f9a8d4', '#ec4899')),
                    born=now, life=self.rng.uniform(1.0, 1.5), rot=self.rng.uniform(-18, 18),
                ))
        elif fx == 'bolt':
            for _ in range(5):
                self.particles.append(dict(
                    kind='bolt', x=cx + self.rng.uniform(-width * 0.32, width * 0.32),
                    y=top_y + self.rng.uniform(-10, 12),
                    vx=self.rng.uniform(-28, 28), vy=self.rng.uniform(-38, -16),
                    size=self.rng.uniform(6.0, 8.6),
                    color=self.rng.choice(('#fbbf24', '#f59e0b', '#fb7185', '#f97316')),
                    born=now, life=self.rng.uniform(0.75, 1.15), rot=self.rng.uniform(-20, 20),
                ))
        elif fx == 'tears':
            for _ in range(5):
                self.particles.append(dict(
                    kind='tear', x=cx + self.rng.uniform(-width * 0.24, width * 0.24),
                    y=height * 0.28 + self.rng.uniform(-4, 12),
                    vx=self.rng.uniform(-14, 14), vy=self.rng.uniform(10, 28),
                    size=self.rng.uniform(5.0, 7.2),
                    color=self.rng.choice(('#60a5fa', '#818cf8', '#93c5fd')),
                    born=now, life=self.rng.uniform(0.95, 1.4), rot=0.0,
                ))
        elif fx == 'zzz':
            for idx in range(2):
                self.particles.append(dict(
                    kind='zzz', x=cx + width * (0.12 + idx * 0.08), y=height * (0.22 - idx * 0.04),
                    vx=self.rng.uniform(6, 13), vy=self.rng.uniform(-20, -12),
                    size=self.rng.uniform(9.5, 13.0),
                    color=self.rng.choice(('#a78bfa', '#818cf8', '#c4b5fd')),
                    born=now, life=1.7 + idx * 0.25, rot=0.0,
                ))
        elif fx == 'spark':
            for _ in range(6):
                self.particles.append(dict(
                    kind='star', x=cx + self.rng.uniform(-width * 0.32, width * 0.32),
                    y=top_y + self.rng.uniform(-8, 16),
                    vx=self.rng.uniform(-24, 24), vy=self.rng.uniform(-34, -14),
                    size=self.rng.uniform(4.4, 7.2),
                    color=self.rng.choice(('#22d3ee', '#38bdf8', '#a855f7', '#fbbf24')),
                    born=now, life=self.rng.uniform(0.8, 1.25), rot=self.rng.uniform(0, 60),
                ))
        if len(self.particles) > 28:
            self.particles = self.particles[-28:]

    def tick(self, now: float, action: str, mood: float, width: float, height: float, enabled: bool):
        self.particles = [p for p in self.particles if now - p['born'] < p['life']]
        if not enabled:
            self.particles.clear()
            return
        if action != self.last_action:
            self.last_action = action
            if action in ('happy', 'pat', 'content', 'perk_up', 'meme_smug', 'shy', 'bashful_smile',
                          'hurt', 'meme_pout', 'meme_tears', 'meme_shock', 'startled'):
                self.burst(action, width, height, now)
                self.last_emit = now
        # 持续状态周期性飘粒子
        interval = 0.72 if action in ('sleep', 'drowsy', 'sleepy_nod') else 0.55 if action == 'working' else 2.2
        if now - self.last_emit >= interval:
            if action in ('sleep', 'drowsy', 'sleepy_nod'):
                self.burst(action, width, height, now)
                self.last_emit = now
            elif action == 'working':
                self.burst('working', width, height, now)
                self.last_emit = now
            elif mood > 0.35 and action == 'idle' and self.rng.random() < 0.45:
                self.particles.append(dict(
                    kind='star', x=width * 0.5 + self.rng.uniform(-width * 0.30, width * 0.30),
                    y=height * self.rng.uniform(0.18, 0.42),
                    vx=self.rng.uniform(-6, 6), vy=self.rng.uniform(-14, -8),
                    size=self.rng.uniform(3.8, 5.6),
                    color=self.rng.choice(('#a78bfa', '#f472b6', '#fbbf24')),
                    born=now, life=1.35, rot=self.rng.uniform(0, 30),
                ))
                self.last_emit = now

    def paint(self, painter: QPainter, now: float, action: str, width: float, height: float, enabled: bool):
        if not enabled:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # 眩晕/思考中：头顶轻量旋转星芒光环
        if action == 'meme_dizzy':
            cx, cy = width * 0.5, height * 0.14
            for idx, col_hex in enumerate(('#fbbf24', '#f472b6', '#a78bfa')):
                ang = now * 4.2 + idx * (math.tau / 3.0)
                px = cx + math.cos(ang) * (width * 0.19)
                py = cy + math.sin(ang) * 7.5
                draw_four_point_star(painter, QPointF(px, py), 5.6, QColor(col_hex), rotation_deg=math.degrees(ang))
        elif action == 'working':
            cx, cy = width * 0.5, height * 0.13
            for idx, col_hex in enumerate(('#60a5fa', '#a78bfa', '#f472b6')):
                ang = now * 2.6 + idx * (math.tau / 3.0)
                px = cx + math.cos(ang) * (width * 0.16)
                py = cy + math.sin(ang) * 5.0
                c = QColor(col_hex)
                c.setAlpha(205)
                draw_four_point_star(painter, QPointF(px, py), 4.6, c)

        for p in self.particles:
            age = now - p['born']
            u = max(0.0, min(1.0, age / p['life']))
            fade = math.sin(math.pi * min(1.0, u / 0.22)) if u < 0.22 else max(0.0, 1.0 - (u - 0.22) / 0.78)
            x = p['x'] + p['vx'] * age + math.sin(age * 4.0) * 2.5
            y = p['y'] + p['vy'] * age
            col = QColor(p['color'])
            col.setAlpha(int(235 * fade))
            kind = p['kind']
            if kind == 'star':
                draw_four_point_star(painter, QPointF(x, y), p['size'] * (0.85 + 0.25 * fade), col, rotation_deg=p['rot'] + age * 40)
            elif kind == 'heart':
                draw_heart(painter, QPointF(x, y), p['size'] * (0.8 + 0.3 * fade), col, rotation_deg=p['rot'])
            elif kind == 'tear':
                draw_teardrop(painter, QPointF(x, y), p['size'], col)
            elif kind == 'bolt':
                draw_bolt(painter, QPointF(x, y), p['size'], col)
            elif kind == 'zzz':
                painter.setPen(col)
                font = QFont('Microsoft YaHei UI')
                font.setPointSizeF(p['size'] * (0.75 + 0.35 * u))
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(QPointF(x, y), 'Z' if u > 0.45 else 'z')
            elif kind == 'note':
                painter.setPen(col)
                font = QFont('Segoe UI Symbol')
                font.setPointSizeF(p['size'] * (0.85 + 0.25 * u))
                font.setBold(True)
                painter.setFont(font)
                painter.drawText(QPointF(x, y), p.get('glyph', '♪'))
        painter.restore()

    def emit_music_note(self, width: float, height: float, now: float):
        side = self.rng.choice((-1.0, 1.0))
        self.particles.append(dict(
            kind='note',
            glyph=self.rng.choice(('♪', '♫')),
            x=width * (0.5 + side * self.rng.uniform(0.16, 0.34)),
            y=height * self.rng.uniform(0.16, 0.32),
            vx=side * self.rng.uniform(6, 15),
            vy=self.rng.uniform(-26, -15),
            size=self.rng.uniform(9.5, 13.0),
            color=self.rng.choice(('#c084fc', '#f472b6', '#60a5fa', '#fbbf24')),
            born=now,
            life=1.55,
            rot=0.0,
        ))


NEIGHBOR_GAP=6
ART_FIT=.92

def damped_spring(value, velocity, target, stiffness, damping, dt):
    """Exact underdamped step, including after a slow paint or a suspended timer."""
    if dt <= 0 or (value == target and not velocity):
        return value, velocity
    half = damping * .5
    omega = math.sqrt(stiffness - half * half)
    offset = value - target
    phase = omega * dt
    decay, c, sn = math.exp(-half * dt), math.cos(phase), math.sin(phase)
    return (target + decay * (offset*c + (velocity + half*offset)*sn/omega),
            decay * (velocity*c - (half*velocity + stiffness*offset)*sn/omega))


HAKIMI_ACCESSORY_MENU = (
    ('auto', '自动（深夜/睡觉戴睡帽）'),
    ('sleepcap', '常戴星月小睡帽'),
    ('crown', '常戴星芒小皇冠'),
    ('beret', '常戴星夜画家贝雷帽'),
    ('bow', '常戴粉紫星芒蝴蝶结'),
    ('sprout', '常戴星芒小芽芽'),
    ('off', '关闭配饰'),
)
HAKIMI_ACCESSORY_KEYS = ('sleepcap', 'crown', 'beret', 'bow', 'sprout')
DEFAULT_ACCESSORY_SPECS = {
    'sleepcap': {'brim_x': 0.44, 'brim_y': 0.71, 'top_y': 0.27, 'width_scale': 1.00, 'dx': 0.00, 'dy': 0.00},
    'crown':    {'brim_x': 0.50, 'brim_y': 0.87, 'top_y': 0.45, 'width_scale': 0.44, 'dx': -0.01, 'dy': -0.070},
    'beret':    {'brim_x': 0.50, 'brim_y': 0.83, 'top_y': 0.40, 'width_scale': 0.72, 'dx': -0.01, 'dy': -0.018},
    'bow':      {'brim_x': 0.50, 'brim_y': 0.60, 'top_y': 0.28, 'width_scale': 0.52, 'dx': -0.01, 'dy': -0.088},
    'sprout':   {'brim_x': 0.45, 'brim_y': 0.87, 'top_y': 0.23, 'width_scale': 0.34, 'dx': -0.01, 'dy': -0.083},
}


def accessory_spec(pack, acc_name):
    base = dict(DEFAULT_ACCESSORY_SPECS.get(acc_name, DEFAULT_ACCESSORY_SPECS['sleepcap']))
    custom = pack.manifest.get('accessory_specs', {}) if hasattr(pack, 'manifest') else {}
    if isinstance(custom, dict) and isinstance(custom.get(acc_name), dict):
        for k in ('brim_x', 'brim_y', 'top_y', 'width_scale', 'dx', 'dy'):
            v = custom[acc_name].get(k)
            if isinstance(v, (int, float)) and math.isfinite(v):
                base[k] = float(v)
    return base


def sleepcap_anchor(pack, frame_name):
    # Unit coordinates: where the middle of the brim touches this pose's crown,
    # and the width of the whole accessory PNG relative to the source sprite.
    fallback = (.550, .348, .72)
    anchors = pack.manifest.get('sleepcap_anchors', {})
    if not isinstance(anchors, dict):
        return fallback
    data = anchors.get(frame_name, anchors.get('default', fallback))
    if (not isinstance(data, (list, tuple)) or len(data) != 3 or
            not all(isinstance(n, (float, int)) and math.isfinite(n) for n in data)):
        return fallback
    x, y, width = data
    return (x, y, width) if 0 <= x <= 1 and 0 <= y <= 1 and 0 < width <= 2 else fallback


def dock_position(area,size,neighbor=None):
    x=max(area.left(),area.right()+1-size.width())
    y=max(area.top(),area.bottom()+1-size.height())
    if neighbor is not None and QRect(QPoint(x,y),size).intersects(neighbor):
        x=max(area.left(),neighbor.left()-size.width()-NEIGHBOR_GAP)
    return QPoint(x,y)


class Pet(QWidget):
    chat_requested=Signal()
    settings_requested=Signal()
    exit_requested=Signal()
    moved=Signal()
    screenshot_requested=Signal()
    workbench_requested=Signal()
    reminder_requested=Signal()
    last_reply_requested=Signal()
    history_replay_requested=Signal(str)
    bubble_preview_requested=Signal(str)
    skin_changed=Signal(str)
    persona_changed=Signal(str)
    special_mode_changed=Signal(str)
    stage_clear_requested=Signal()
    auto_screen_changed=Signal()
    auto_screen_now_requested=Signal()
    music_action_done=Signal(str)

    def __init__(self,config,bridge):
        flags=Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint
        if config['topmost']:flags|=Qt.WindowType.WindowStaysOnTopHint
        super().__init__(None,flags)
        self.setWindowTitle('哈基米')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.config=config;self.bridge=bridge
        self.pack=AssetPack(config['pack']);self.player=AnimationPlayer(self.pack)
        self.emotion=Emotion(config)
        self.fx=PetEmotionFX()
        self.behavior=CompanionBehavior();self.system_idle=0;self.last_idle_probe=0
        self._scaled_cache=OrderedDict()
        self._scaled_cache_bytes=0
        self._acc_cache={}
        self.duck=DuckSound()
        self.natural_started=None
        self.mask_signature=None
        self.paused=False;self.chat_open=False;self.sleeping=False
        self.dock_open=False
        self.pending_impact=0
        self.dragging=False;self.pressed=False;self.press_point=QPoint();self.offset=QPoint()
        self.press_amount=0.0
        self.press_animation=QVariantAnimation(self)
        self.press_animation.setDuration(180)
        # Antigravity Cat Widget's active .agy-face scale transition.
        easing=QEasingCurve(QEasingCurve.Type.BezierSpline)
        easing.addCubicBezierSegment(QPointF(.2,.8),QPointF(.3,1.4),QPointF(1,1))
        self.press_animation.setEasingCurve(easing)
        self.press_animation.valueChanged.connect(self.update_press)
        self.samples=[];self.vx=self.vy=0.0;self.xpos=self.ypos=0.0
        self.drag_angle=0.0;self.drag_ang_vel=0.0;self.drag_lift=0.0
        self.drag_target_angle=0.0;self.drag_last_move=0.0
        self.bounce_val=0.0;self.bounce_vel=0.0
        self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
        self.ball_bounces=0;self.ball_peak_speed=0.0;self.ball_last_sfx=0.0
        self._smooth_angle=0.0;self._smooth_lift=0.0;self._smooth_sx=1.0;self._smooth_sy=1.0
        self._base_size=QSize(252,round(252*.84))
        self._drag_tall=False
        self._drag_pad_x=0
        self._ball_pad=False
        self._ball_pad_x=0;self._ball_pad_y=0
        self._hover_level=0.0;self._hover_tilt=0.0
        self.music_playing=False;self.music_title='';self.music_artist=''
        self._music_note_last=0.0
        self.radial_menu=RadialMenu()
        self.radial_menu.action_triggered.connect(self._on_radial_action)
        self.attached=None;self.attached_rect=None;self.supports=[]
        self.neighbor_rect=None;self.next_neighbor_probe=0.0
        self.last_support=0;self.last_tick=time.monotonic();self.roam_started=self.last_tick
        self.next_reminder=self.last_tick
        self.land_until=0;self.direction=1;self.hold_last=0
        self.single_timer=QTimer(self);self.single_timer.setSingleShot(True);self.single_timer.timeout.connect(self.single_click)
        self.hold_timer=QTimer(self);self.hold_timer.setSingleShot(True);self.hold_timer.timeout.connect(self.long_touch)
        self.timer=QTimer(self);self.timer.timeout.connect(self.safe_tick)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.tick_errors=0
        self.memory_pressure=False;self.last_memory=0
        self._was_fullscreen=False
        self.apply_settings(initial=True)
        area=self.screen_area(QApplication.primaryScreen())
        self.xpos=float(config['x']) if isinstance(config['x'],(int,float)) else area.right()-self.width()+1
        self.ypos=float(config['y']) if isinstance(config['y'],(int,float)) else area.bottom()-self.height()+1
        if config['mode']=='fixed':self.dock_bottom_right()
        else:self.clamp_position();self.place()
        self.show();click_through(self,config['click_through'])
        bridge.state_changed.connect(self.chat_state)

    def apply_settings(self,initial=False):
        if self._drag_tall:
            self._set_drag_tall(False)
        if self._ball_pad:
            self._set_ball_pad(False)
        old_bottom=self.y()+self.height()
        size=max(160,min(540,round(252*self.config['scale'])))
        self._base_size=QSize(size,round(size*.84))
        self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
        self.resize(self._base_size)
        self._scaled_cache.clear()
        self._scaled_cache_bytes=0
        self.setWindowOpacity(self.config['opacity'])
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint,self.config['topmost'])
        if not initial:
            self.ypos=old_bottom-self.height()
            if self.config['mode']=='fixed':self.dock_bottom_right()
            else:self.clamp_position();self.place()
            self.show();click_through(self,self.config['click_through'])
        self.timer.start(round(1000/int(self.config['fps'])))
        if self.config['pack']!=self.pack.manifest.get('id','default'):
            try:
                self.pack=AssetPack(self.config['pack']);self.player=AnimationPlayer(self.pack)
            except Exception:
                logging.exception('Pet pack load failed');self.config['pack']='default'
        self.next_reminder=time.monotonic()+self.config['reminder_minutes']*60
        self.mask_signature=None
        self.update_mask()

    def _set_drag_tall(self,enabled):
        enabled=bool(enabled)
        if enabled==self._drag_tall:
            return
        if enabled and self._ball_pad:
            self._set_ball_pad(False)
        self._drag_tall=enabled
        if enabled:
            pad_x=round(self._base_size.width()*0.48)
            tall_w=self._base_size.width()+pad_x*2
            tall_h=round(self._base_size.width()*1.52)
            self._drag_pad_x=pad_x
            self.xpos-=pad_x
            self.offset=QPoint(self.offset.x()+pad_x,self.offset.y())
            self.samples=[(t,x-pad_x,y) for t,x,y in self.samples]
            self.clearMask()
            self.setGeometry(round(self.xpos),round(self.ypos),tall_w,tall_h)
        else:
            pad_x=self._drag_pad_x
            self._drag_pad_x=0
            self.xpos+=pad_x
            self.samples=[(t,x+pad_x,y) for t,x,y in self.samples]
            self.setGeometry(round(self.xpos),round(self.ypos),self._base_size.width(),self._base_size.height())
            self.mask_signature=None
            self.update_mask()

    def _set_ball_pad(self,enabled):
        enabled=bool(enabled)
        if enabled==self._ball_pad:
            return
        if enabled and self._drag_tall:
            self._set_drag_tall(False)
        self._ball_pad=enabled
        bw,bh=self._base_size.width(),self._base_size.height()
        if enabled:
            canvas_d=round(bw*2.15)
            pad_x=max(round(bw*0.35),round((canvas_d-bw)/2))
            pad_y=max(round(bh*0.38),round((canvas_d-bh)/2))
            self._ball_pad_x=pad_x
            self._ball_pad_y=pad_y
            self.xpos-=pad_x
            self.ypos-=pad_y
            self.clearMask()
            self.setGeometry(round(self.xpos),round(self.ypos),bw+pad_x*2,bh+pad_y*2)
        else:
            pad_x,pad_y=self._ball_pad_x,self._ball_pad_y
            self._ball_pad_x=0;self._ball_pad_y=0
            self.xpos+=pad_x
            self.ypos+=pad_y
            self.setGeometry(round(self.xpos),round(self.ypos),bw,bh)
            self.mask_signature=None
            self.update_mask()

    def _ball_impact(self,impact,now,horizontal=False):
        self.ball_bounces+=1
        self.ball_peak_speed=max(self.ball_peak_speed,impact)
        strength=min(8.4,max(1.8,impact/155.0))
        if horizontal:
            self.bounce_vel-=strength
        else:
            self.bounce_vel+=strength
        if impact>260 and self.config['duck_sound'] and now-self.ball_last_sfx>0.09:
            self.duck.play('press')
            self.ball_last_sfx=now
        if impact>360:
            self.trigger_emotion_burst('meme_shock' if impact>620 else 'happy','stars' if impact<=620 else '')

    def update_mask(self):
        signature=(id(self.pack),self.width(),self.height())
        if signature==self.mask_signature:return
        # A stable union prevents native layered-window region churn on each expression.
        paths=[self.pack.actions['idle'].loop[0]]
        paths.extend(action.loop[0] for action in self.pack.actions.values()
                     if action.effect=='pose' and action.loop)
        region=QRegion()
        sprite_size=QSize(round(self.width()*ART_FIT),self.height())
        for path in list(dict.fromkeys(paths))[:12]:
            scaled=self.pack.load(path).scaled(sprite_size,Qt.AspectRatioMode.KeepAspectRatio,
                                               Qt.TransformationMode.SmoothTransformation)
            region|=QRegion(scaled.mask()).translated((self.width()-scaled.width())//2,
                                                     self.height()-scaled.height())
        pad=max(18,round(self.width()*.09))
        horizontal=QRegion(region)
        for dx in range(-pad,pad+1,3):horizontal|=region.translated(dx,0)
        expanded=QRegion(horizontal)
        for dy in range(-pad-14,pad+1,3):expanded|=horizontal.translated(0,dy)
        # 保留头顶情绪星芒/爱心/Zzz 安全绘制区
        expanded|=QRegion(QRect(round(self.width()*.10),0,round(self.width()*.80),round(self.height()*.42)),QRegion.RegionType.Ellipse)
        self.setMask(expanded);self.mask_signature=signature

    def trigger_emotion_burst(self,action,fx=''):
        if self.config['emotion_effects'] and not self.config['reduced_motion']:
            now=time.monotonic()
            if fx=='none':
                return
            if fx:
                self.fx.burst_fx(fx,self.width(),self.height(),now)
            else:
                self.fx.burst(action,self.width(),self.height(),now)

    def adjust_mood(self,delta):
        try:
            step=max(-0.35,min(0.35,float(delta)))
        except (TypeError,ValueError):
            return
        if abs(step)<1e-4:
            return
        self.emotion.mood=max(-1.0,min(1.0,self.emotion.mood+step))
        self.emotion.last=time.monotonic()
        self.config['mood']=self.emotion.mood
        try:
            self.config.save()
        except OSError:
            pass

    def set_music_state(self,playing,title='',artist=''):
        was_playing=self.music_playing
        self.music_playing=bool(playing)
        self.music_title=(title or '').strip()
        self.music_artist=(artist or '').strip()
        self.radial_menu.set_music_state(self.music_playing,self.music_title)
        if self.music_playing!=was_playing:
            if (self.music_playing and 'music' in self.pack.actions
                    and not self.dragging and not self.sleeping
                    and self.player.action.name in ('idle','sit','blink_slow','look_around')):
                self.player.play('music',0,True)
            elif not self.music_playing and self.player.action.name=='music':
                self.player.play('idle',0,True)

    def cycle_bubble_skin(self):
        cur=self.config['bubble_skin']
        try:
            idx=BUBBLE_SKIN_KEYS.index(cur)
        except ValueError:
            idx=0
        nxt=BUBBLE_SKIN_KEYS[(idx+1)%len(BUBBLE_SKIN_KEYS)]
        self.set_bubble_skin(nxt)
        label=dict(BUBBLE_SKINS).get(nxt,nxt)
        self.bubble_preview_requested.emit(f'[喜]换上「{label}」皮肤啦喵~')

    def _on_radial_action(self,key):
        if key=='chat':
            self.chat_requested.emit()
        elif key=='play_pause':
            self.run_music_action('play_pause')
        elif key=='next':
            self.run_music_action('next')
        elif key=='screenshot':
            self.screenshot_requested.emit()
        elif key=='cycle_skin':
            self.cycle_bubble_skin()
        elif key=='full_menu':
            self.menu().exec(QCursor.pos())

    def _load_accessory(self,name):
        if name in self._acc_cache:
            return self._acc_cache[name]
        p=ROOT/'assets'/'accessories'/f'acc-{name}.png'
        if not p.exists():
            return None
        pix=QPixmap(str(p))
        if pix.isNull():
            return None
        self._acc_cache[name]=pix
        return pix

    def _active_accessory(self):
        mode=self.config.values.get('accessories_mode','auto')
        if mode=='off':
            return None
        if mode in HAKIMI_ACCESSORY_KEYS:
            return mode
        # auto: 睡觉/困倦或深夜 23:00-06:00 自动戴上星月小睡帽（听歌切专属耳机立绘时不叠睡帽）
        if self.player.action.name=='music':
            return None
        hour=datetime.datetime.now().hour
        if self.player.action.name in ('sleep','drowsy') or hour>=23 or hour<6:
            return 'sleepcap'
        return None

    def draw_ambient_aura(self,painter,now):
        if not self.config.values.get('ambient_visuals',True):
            return
        skin=self.config['bubble_skin']
        glow_rgb=CHAT_DOCK_STYLES.get(skin,CHAT_DOCK_STYLES['aurora'])['glow_rgb']
        reduced=bool(self.config['reduced_motion'])
        base_h=self._base_size.height()
        cx=self.width()*0.5
        if self._ball_pad:
            cy=self.height()*0.5
        elif self._drag_tall:
            cy=base_h*0.62
        else:
            cy=self.height()*0.58
        radius=min(self.width(),base_h)*0.49
        hover_boost=int(14*self._hover_level)
        if self.music_playing and not reduced:
            pulse=0.5+0.5*math.sin(now*4.4)
            alpha=int(24+20*pulse)+hover_boost
        else:
            pulse=0.5+0.5*math.sin(now*2.0) if not reduced else 0.5
            alpha=int(16+10*pulse)+hover_boost
        grad=QRadialGradient(QPointF(cx,cy),radius)
        grad.setColorAt(0.0,QColor(*glow_rgb,min(90,alpha)))
        grad.setColorAt(0.58,QColor(*glow_rgb,int(min(90,alpha)*0.42)))
        grad.setColorAt(1.0,QColor(*glow_rgb,0))
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx,cy),radius,radius*0.88)
        painter.restore()

    def draw_contact_shadow(self,painter):
        if not self.config.values.get('ambient_visuals',True) or self._drag_tall or self._ball_pad:
            return
        air=max(self.drag_lift,0.65 if (not self.dragging and self.config['gravity'] and not self.attached and self.ypos+self.height()<self.screen_area().bottom()-6) else 0.0)
        squash=max(-0.25,min(0.35,self.press_amount*0.6+self.bounce_val*0.5))
        rx=self.width()*0.25*(1.0-0.36*air)*(1.0+0.15*squash)
        ry=max(4.0,self.height()*0.048*(1.0-0.32*air))
        cx=self.width()*0.5
        cy=self.height()-ry*1.05
        alpha=int(56*(1.0-0.62*air))
        if alpha<=4:
            return
        grad=QRadialGradient(QPointF(cx,cy),rx)
        grad.setColorAt(0.0,QColor(22,14,38,alpha))
        grad.setColorAt(0.62,QColor(22,14,38,int(alpha*0.42)))
        grad.setColorAt(1.0,QColor(22,14,38,0))
        painter.save()
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx,cy),rx,ry)
        painter.restore()

    def paintEvent(self,_):
        now=time.monotonic()
        frame=self.player.frame(now)
        if frame.isNull():return
        painter=QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw_ambient_aura(painter,now)
        self.draw_contact_shadow(painter)
        painter.save()
        self.sprite_transform(painter,now)
        self.draw_sprite(painter,frame,now)
        painter.restore()
        fx_on=bool(self.config['emotion_effects']) and not bool(self.config['reduced_motion'])
        self.fx.paint(painter,now,self.player.action.name,self.width(),self._base_size.height(),fx_on)

    def _sharp_frame(self,frame,width,height):
        ratio=max(1.0,self.devicePixelRatioF())
        pw=max(1,round(width*ratio*1.5))
        ph=max(1,round(height*ratio*1.5))
        key=(frame.cacheKey(),pw,ph)
        cache=self._scaled_cache
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
        limit=(1 if self.memory_pressure else 3)*1024*1024
        # Too large to retain? Draw the source with Qt's smooth painter rather
        # than allocating and throwing away an oversized resize on every tick.
        if pw*ph*4>limit or (pw>=frame.width() and ph>=frame.height()):
            return frame
        scaled=frame.scaled(pw,ph,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
        scaled.setDevicePixelRatio(ratio*1.5)
        cost=scaled.width()*scaled.height()*4
        while cache and self._scaled_cache_bytes+cost>limit:
            _,old=cache.popitem(last=False)
            self._scaled_cache_bytes-=old.width()*old.height()*4
        if cost<=limit:
            cache[key]=scaled
            self._scaled_cache_bytes+=cost
        return scaled

    def draw_sprite(self,painter,frame,now):
        frame_name=self.player.frame_name(now)
        acc_name=self._active_accessory()
        acc=self._load_accessory(acc_name) if acc_name else None
        anchor_x,anchor_y,acc_width=sleepcap_anchor(self.pack,frame_name)
        spec=accessory_spec(self.pack,acc_name) if acc else None
        fw,fh=frame.width(),frame.height()
        # Register each accessory's visible brim/base rather than transparent top-left.
        acc_aspect=acc.height()/acc.width() if acc else 1
        eff_acc_width=acc_width*spec['width_scale'] if spec else acc_width
        scale_ref=acc_width/0.72
        eff_ax=anchor_x+(spec['dx']*scale_ref if spec else 0.0)
        eff_ay=anchor_y+(spec['dy']*scale_ref if spec else 0.0)
        headroom=(max(0, (spec['brim_y']-spec['top_y'])*eff_acc_width*fw*acc_aspect/fh-eff_ay+.025)
                  if acc and spec else 0)
        base_w,base_h=self._base_size.width(),self._base_size.height()
        is_drag_sprite=(frame_name=='cat-drag.png' or self.player.action.name=='drag')
        if is_drag_sprite and (self._ball_pad or self._drag_tall):
            base_fit=min(base_w*ART_FIT/fw,base_h/fh)
            tall_h=round(base_w*1.52)
            fit=min(base_fit*1.68,(tall_h-12)/(fh*(1+headroom)))
            width,height=fw*fit,fh*fit
            top=(-height*(1-headroom)/2 if self._ball_pad
                 else -self.height()+8+height*headroom)
        else:
            fit=min(base_w*ART_FIT/fw,base_h/(fh*(1+headroom)))
            width,height=fw*fit,fh*fit
            top=(-height*(1-headroom)/2 if self._ball_pad else -height)
        target=QRectF(-width*.5,top,width,height)
        previous=self.player.previous
        mix=self.player.blend(now) if previous is not None else 1
        compatible=(previous is not None and mix<1 and not self.config['reduced_motion']
                    and not self._ball_pad and not self._drag_tall
                    and previous.cacheKey()!=frame.cacheKey()
                    and sleepcap_anchor(self.pack,self.player.previous_name)==(anchor_x,anchor_y,acc_width))
        if compatible:
            # Blend premultiplied RGBA on an isolated layer: two source-over
            # passes would dim opaque fur and flash the desktop at the midpoint.
            dpr=max(1.,self.devicePixelRatioF())
            bw,bh=max(1,round(width*dpr)),max(1,round(height*dpr))
            layer=QImage(bw,bh,QImage.Format.Format_ARGB32_Premultiplied)
            layer.fill(Qt.GlobalColor.transparent)
            overlay=QImage(layer.size(),layer.format())
            overlay.fill(Qt.GlobalColor.transparent)
            for image,sprite,opacity in ((layer,previous,1-mix),(overlay,frame,mix)):
                with QPainter(image) as part:
                    part.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                    part.setOpacity(opacity)
                    part.drawPixmap(QRectF(0,0,bw,bh),sprite,QRectF(sprite.rect()))
            with QPainter(layer) as blend:
                blend.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
                blend.drawImage(0,0,overlay)
            painter.drawImage(target,layer,QRectF(layer.rect()))
        else:
            self.player.previous=None
            sharp=self._sharp_frame(frame,width,height)
            painter.drawPixmap(target,sharp,QRectF(sharp.rect()))
        if acc and spec:
            aw=eff_acc_width*width
            ah=aw*acc_aspect
            sharp_acc=self._sharp_frame(acc,aw,ah)
            brim=QRectF(target.left()+width*eff_ax-aw*spec['brim_x'],
                        top+height*eff_ay-ah*spec['brim_y'],aw,ah)
            painter.drawPixmap(brim,sharp_acc,QRectF(sharp_acc.rect()))

    def sprite_transform(self,painter,now):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        reduced=bool(self.config['reduced_motion'])
        if self._ball_pad:
            cx=self.width()*0.5
            cy=self.height()*0.5
            sx=1.0;sy=1.0
            if not reduced and abs(self.bounce_val)>0.002:
                sx*=max(0.68,min(1.38,1.0+0.14*self.bounce_val))
                sy*=max(0.66,min(1.38,1.0-0.16*self.bounce_val))
            painter.translate(cx,cy)
            painter.scale(sx,sy)
            if not reduced:
                painter.rotate(self.throw_angle)
            return
        angle=self._smooth_angle
        lift=self._smooth_lift
        sx=self._smooth_sx
        sy=self._smooth_sy
        if not reduced:
            sx*=1+.08*self.press_amount;sy*=1-.12*self.press_amount
            if abs(self.bounce_val)>0.002:
                sx*=1+0.11*self.bounce_val
                sy*=1-0.13*self.bounce_val
            if not self.dragging and not self.sleeping:
                angle+=self._hover_tilt
            if self.music_playing and self.config.values.get('ambient_visuals',True) and not self.dragging and not self.sleeping:
                angle+=math.sin(now*4.2)*3.1
                sy*=1+math.sin(now*8.4)*0.022
                sx*=1-math.sin(now*8.4)*0.012
        if not reduced and (self.drag_lift>0.015 or abs(self.drag_angle)>0.15):
            # 拎起后颈悬空：以头顶/后颈为支点做阻尼钟摆摇晃 + 微微提拉弹性
            pivot_y=(self._base_size.height()*0.18) if self._drag_tall else (self.height()*(1.0-0.82*self.drag_lift))
            sx*=1.0-0.04*self.drag_lift
            sy*=1.0+0.055*self.drag_lift
            painter.translate(round(self.width()/2),pivot_y)
            painter.translate(0,lift-4.0*self.drag_lift)
            painter.rotate(angle+self.drag_angle)
            painter.scale(sx,sy)
            painter.translate(0,self.height()-pivot_y)
        else:
            painter.translate(round(self.width()/2),self.height());painter.translate(0,lift)
            painter.rotate(angle);painter.scale(sx,sy)

    def nearest_screen(self,x=None,y=None):
        point=QPoint(round(self.xpos+self.width()/2 if x is None else x),round(self.ypos+self.height()/2 if y is None else y))
        screen=QApplication.screenAt(point)
        if screen:return screen
        def distance(s):
            r=s.availableGeometry();dx=max(r.left()-point.x(),0,point.x()-r.right());dy=max(r.top()-point.y(),0,point.y()-r.bottom());return dx*dx+dy*dy
        return min(QApplication.screens(),key=distance)

    def screen_area(self,screen=None):
        s=screen or self.nearest_screen()
        if is_screen_fullscreen(s.name(),os.getpid()):
            return s.geometry()
        return s.availableGeometry()

    def clamp_position(self):
        area=self.screen_area()
        minx,maxx=area.left(),max(area.left(),area.right()-self.width()+1)
        miny,maxy=area.top(),max(area.top(),area.bottom()-self.height()+1)
        if self.xpos<minx:
            self.xpos=minx;self.vx=abs(self.vx)*.4;self.direction=1;self.edge_reaction()
        if self.xpos>maxx:
            self.xpos=maxx;self.vx=-abs(self.vx)*.4;self.direction=-1;self.edge_reaction()
        if self.ypos<miny:self.ypos=miny;self.vy=abs(self.vy)*.35
        if self.ypos>=maxy:
            impact=self.vy
            self.ypos=maxy
            self.vy=-impact*.25 if impact>180 else 0
            if impact>100:self.landing(impact)
        return maxy

    def dock_bottom_right(self,screen=None):
        if self._drag_tall:
            self._set_drag_tall(False)
        if self._ball_pad:
            self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
            self._set_ball_pad(False)
        area=self.screen_area(screen)
        now=time.monotonic()
        if now>=self.next_neighbor_probe:
            self.neighbor_rect=neighbor_pet_rect(os.getpid())
            self.next_neighbor_probe=now+.75
        target=dock_position(area,self.size(),self.neighbor_rect)
        self.xpos=target.x();self.ypos=target.y()
        self.vx=self.vy=0.0
        self.attached=None;self.attached_rect=None
        self.place()

    def edge_reaction(self):
        if self.dragging or self.paused or self.chat_open or self.sleeping or not self.config['spontaneous_actions']:return
        now=time.monotonic()
        if self.behavior.reaction('edge_peek',now,25):self.player.play('edge_peek')

    def place(self):
        target=QPoint(round(self.xpos),round(self.ypos))
        if target==self.pos():return
        self.move(target)
        self.moved.emit()

    def safe_tick(self):
        try:self.tick();self.tick_errors=0
        except Exception:
            self.tick_errors+=1;logging.exception('Desktop frame failed')
            if self.tick_errors>=3:
                self.paused=True;self.vx=self.vy=0;self.attached=None
                self.timer.setInterval(500)

    def tick(self):
        now=time.monotonic();dt=min(.25,max(0,now-self.last_tick));self.last_tick=now
        if not self.isVisible():
            if self.timer.interval()!=500:self.timer.setInterval(500)
            return
        if self._drag_tall and not self.dragging:
            self._set_drag_tall(False)
        if self._ball_pad and not self.ball_active:
            self._set_ball_pad(False)
        if not self._drag_tall and not self._ball_pad and self.size()!=self._base_size:
            self.resize(self._base_size)
            self.mask_signature=None
            self.update_mask()
        fps=int(self.config['fps'])
        if now-self.last_memory>3:
            self.last_memory=now;free=available_memory_mb()
            if free<1600 and not self.memory_pressure:
                self.memory_pressure=True
                self._scaled_cache.clear()
                self._scaled_cache_bytes=0
            elif free>1900:self.memory_pressure=False
            self.pack.trim(self.memory_pressure)
        if now-self.last_idle_probe>=1:
            self.last_idle_probe=now;idle=input_idle_seconds()
            self.system_idle=idle if idle is not None else now-self.emotion.last
        in_motion=(self.dragging or self.ball_active or abs(self.vx)>1 or abs(self.vy)>1
                   or abs(self.drag_angle)>0.15 or abs(self.drag_ang_vel)>0.5
                   or abs(self.bounce_val)>0.004 or abs(self.bounce_vel)>0.04
                   or self.drag_lift>0.02
                   or self.player.previous is not None
                   or self.player.action.name not in ('idle','sleep','drowsy','sit')
                   or abs(self._smooth_angle)>0.08 or abs(self._smooth_lift)>0.1)
        fixed=self.config['mode']=='fixed'
        free=self.config['mode']=='free'
        if in_motion:fps=max(fps,60)
        elif self.music_playing and self.config.values.get('ambient_visuals',True) and not self.config['reduced_motion']:fps=max(fps,30)
        elif self.player.action.name=='sleep' or self.paused:fps=min(fps,10)
        interval=round(1000/fps)
        if self.timer.interval()!=interval:self.timer.setInterval(interval)

        # 姿势角度/位移/缩放平滑插值：切动作/切图时彻底消除瞬移与角度跳变
        reduced=bool(self.config['reduced_motion'])
        if not reduced:
            t_ang,t_lift,t_sx,t_sy=reaction_pose(self.player.action.name,now-self.player.started,
                                                 False,self.player.action.duration or 2.4)
            if self.config['mode'] in ('fixed','free'):t_lift=0.0
            if self.press_animation.state()==QVariantAnimation.State.Running or self.pressed or self.dragging:
                t_ang,t_lift,t_sx,t_sy=0.0,0.0,1.0,1.0
            smooth_k=1.0-math.exp(-dt*14.5)
            self._smooth_angle+=(t_ang-self._smooth_angle)*smooth_k
            self._smooth_lift+=(t_lift-self._smooth_lift)*smooth_k
            self._smooth_sx+=(t_sx-self._smooth_sx)*smooth_k
            self._smooth_sy+=(t_sy-self._smooth_sy)*smooth_k
            if abs(self._smooth_angle)<0.02 and abs(t_ang)<0.02:self._smooth_angle=0.0
            if abs(self._smooth_lift)<0.04 and abs(t_lift)<0.04:self._smooth_lift=0.0
        else:
            self._smooth_angle=0.0;self._smooth_lift=0.0;self._smooth_sx=1.0;self._smooth_sy=1.0

        # 拎起阻尼钟摆 & 落地果冻弹簧物理
        if not self.config['reduced_motion']:
            if self.dragging:
                self.drag_lift=min(1.0,self.drag_lift+dt*9.5)
                if now-self.drag_last_move>0.07:
                    self.drag_target_angle*=math.exp(-dt*14.0)
                target_ang=self.drag_target_angle
                stiffness,damping=155.0,10.2
            else:
                self.drag_lift=max(0.0,self.drag_lift-dt*8.5)
                self.drag_target_angle=0.0
                target_ang=0.0
                stiffness,damping=185.0,13.5
            self.drag_angle,self.drag_ang_vel=damped_spring(
                self.drag_angle,self.drag_ang_vel,target_ang,stiffness,damping,dt)
            if not self.dragging and abs(self.drag_angle)<0.08 and abs(self.drag_ang_vel)<0.3:
                self.drag_angle=0.0;self.drag_ang_vel=0.0

            self.bounce_val,self.bounce_vel=damped_spring(
                self.bounce_val,self.bounce_vel,0.,240.,14.5,dt)
            if abs(self.bounce_val)<0.002 and abs(self.bounce_vel)<0.02:
                self.bounce_val=0.0;self.bounce_vel=0.0

            # 鼠标悬停微感知：不弹窗、不遮挡，仅柔和亮起微光 + 轻微歪头看鼠标
            cur_pt=QCursor.pos()
            hovered=(not self.dragging and not self.paused and not self.config['click_through']
                     and self.frameGeometry().contains(cur_pt))
            target_hov=1.0 if hovered else 0.0
            self._hover_level+=(target_hov-self._hover_level)*(1.0-math.exp(-dt*9.0))
            if hovered:
                rel_x=(cur_pt.x()-(self.xpos+self.width()*0.5))/max(40.0,self.width()*0.5)
                target_tilt=max(-2.8,min(2.8,rel_x*2.6))
            else:
                target_tilt=0.0
            self._hover_tilt+=(target_tilt-self._hover_tilt)*(1.0-math.exp(-dt*7.5))
        else:
            self.drag_angle=self.drag_ang_vel=self.drag_lift=0.0
            self.bounce_val=self.bounce_vel=0.0
            self._hover_level=self._hover_tilt=0.0
        needs_platforms=self.dragging or self.vy>0 or self.attached is not None
        if not fixed and not free and self.config['window_standing'] and needs_platforms and now-self.last_support>1.5:
            self.last_support=now
            self.supports=platforms(os.getpid())
        if not self.dragging:
            cur_screen=self.nearest_screen()
            is_fs=is_screen_fullscreen(cur_screen.name(),os.getpid())
            if is_fs!=self._was_fullscreen:
                if not fixed:
                    avail=cur_screen.availableGeometry()
                    full=cur_screen.geometry()
                    if is_fs:
                        if self.ypos+self.height()>=avail.bottom()-14:
                            self.ypos=float(full.bottom()-self.height()+1)
                            self.clamp_position();self.place()
                    else:
                        self.clamp_position();self.place()
                self._was_fullscreen=is_fs
        if fixed and not self.dragging:
            if self.ball_active:
                self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
                self._set_ball_pad(False)
            self.dock_bottom_right()
        elif self.ball_active and not self.dragging:
            self.attached=None;self.attached_rect=None
            bdt=min(0.035,dt)
            area=self.screen_area()
            bw,bh=self._base_size.width(),self._base_size.height()
            body_rx=round(bw*0.58)
            body_ry=round(bh*0.62)
            hw=self.width()*0.5;hh=self.height()*0.5
            minx=float(area.left()-(hw-body_rx))
            maxx=float(max(area.left()-(hw-body_rx),area.right()+1-(hw+body_rx)))
            miny=float(area.top()-(hh-body_ry))
            maxy=float(max(area.top()-(hh-body_ry),area.bottom()+1-(hh+body_ry)))
            # 抛球弹跳物理：重力抛物线 + 轻空气阻力 + 四边弹性反弹 + 旋转翻滚
            self.vy+=1950.0*bdt
            air_damp=math.exp(-bdt*0.32)
            self.vx*=air_damp;self.vy*=air_damp
            self.xpos+=self.vx*bdt;self.ypos+=self.vy*bdt
            self.throw_angle=(self.throw_angle+self.throw_spin*bdt)%360.0
            self.throw_spin*=math.exp(-bdt*0.42)
            if self.xpos<minx:
                impact=abs(self.vx)
                self.xpos=minx
                self.vx=impact*0.78
                self.throw_spin=max(-760.0,min(760.0,-self.vy*0.36+self.throw_spin*0.55))
                if impact>120.0:self._ball_impact(impact,now,horizontal=True)
            elif self.xpos>maxx:
                impact=abs(self.vx)
                self.xpos=maxx
                self.vx=-impact*0.78
                self.throw_spin=max(-760.0,min(760.0,self.vy*0.36+self.throw_spin*0.55))
                if impact>120.0:self._ball_impact(impact,now,horizontal=True)
            if self.ypos<miny:
                impact=abs(self.vy)
                self.ypos=miny
                self.vy=impact*0.74
                self.throw_spin=max(-760.0,min(760.0,-self.vx*0.34+self.throw_spin*0.6))
                if impact>120.0:self._ball_impact(impact,now,horizontal=False)
            if self.ypos>=maxy:
                impact=self.vy
                self.ypos=maxy
                if impact>135.0:
                    self.vy=-impact*0.72
                    self.vx*=0.89
                    self.throw_spin=max(-760.0,min(760.0,self.vx*0.48))
                    self._ball_impact(impact,now,horizontal=False)
                else:
                    self.vy=0.0
                    self.vx*=math.exp(-bdt*3.8)
                    if abs(self.vx)>24.0:
                        self.throw_spin=max(-760.0,min(760.0,self.vx*0.46))
                    else:
                        self.vx=0.0
                        # 滚停后弹簧平滑回正，彻底杜绝角度瞬移
                        err=((self.throw_angle+180.0)%360.0)-180.0
                        self.throw_spin+=(-err*105.0-self.throw_spin*11.5)*bdt
                        self.throw_angle=(self.throw_angle+self.throw_spin*bdt)%360.0
                        if abs(err)<2.5 and abs(self.throw_spin)<20.0:
                            bounces=self.ball_bounces;peak=self.ball_peak_speed
                            self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
                            self.ball_bounces=0;self.ball_peak_speed=0.0
                            self._set_ball_pad(False)
                            self.clamp_position();self.place();self.persist()
                            if bounces>=3 or peak>=850.0:
                                self.pending_impact=max(self.pending_impact,peak)
                                self.player.play('hurt',0.45,True)
                            else:
                                self.player.play('land',0.4,True)
            if self.ball_active:
                self.place()
        elif free and not self.dragging:
            self.attached=None;self.attached_rect=None
            if abs(self.vx)>6 or abs(self.vy)>6:
                self.xpos+=self.vx*dt;self.ypos+=self.vy*dt
                damp=math.exp(-dt*8.2)
                self.vx*=damp;self.vy*=damp
                area=self.screen_area()
                hit_edge=False
                if self.xpos<area.left():
                    self.xpos=float(area.left());self.vx=abs(self.vx)*0.42;hit_edge=True
                elif self.xpos>area.right()-self.width()+1:
                    self.xpos=float(area.right()-self.width()+1);self.vx=-abs(self.vx)*0.42;hit_edge=True
                if self.ypos<area.top():
                    self.ypos=float(area.top());self.vy=abs(self.vy)*0.38;hit_edge=True
                elif self.ypos>area.bottom()-self.height()+1:
                    self.ypos=float(area.bottom()-self.height()+1);self.vy=-abs(self.vy)*0.38;hit_edge=True
                if hit_edge:
                    self.bounce_vel+=2.8
                    self.drag_ang_vel+=(-self.vx*0.09)
                self.place()
                if abs(self.vx)<=6 and abs(self.vy)<=6:
                    self.vx=self.vy=0.0
                    self.persist()
            else:
                self.vx=self.vy=0.0
        elif not self.dragging and not self.paused and not self.chat_open:
            if self.attached:
                rect=window_rect(self.attached,os.getpid())
                if rect and self.attached_rect:
                    dx=rect.x()-self.attached_rect.x();dy=rect.y()-self.attached_rect.y()
                    if abs(dx)<800 and abs(dy)<600:
                        self.xpos+=dx;self.ypos+=dy;self.attached_rect=rect
                        if self.xpos+self.width()/2<rect.left() or self.xpos+self.width()/2>rect.right():self.attached=None
                    else:self.attached=None
                else:self.attached=None
            resting=self.dock_open or self.sleeping or self.player.action.effect=='pose' or (self.config['spontaneous_actions'] and self.behavior.rest!='idle')
            if self.config['mode']=='follow' and not resting:
                cursor=QCursor.pos();distance=cursor.x()-(self.xpos+self.width()/2)
                target=max(-100,min(100,distance*.6)) if abs(distance)>self.width()*.7 else 0
                self.vx+=(target-self.vx)*(1-math.exp(-dt*4))
            elif self.config['mode']=='roam' and not resting:
                cycle=(now-self.roam_started)%30
                target=(42*self.direction) if 8<cycle<14 and now-self.emotion.last>10 else 0
                self.vx+=(target-self.vx)*(1-math.exp(-dt*3))
                if 14<cycle<14+dt:self.direction*=-1
            else:self.vx*=math.exp(-dt*4)
            old_foot=self.ypos+self.height()
            self.xpos+=self.vx*dt
            if not self.attached and self.config['gravity']:
                self.ypos+=self.vy*dt+.5*1050*dt*dt;self.vy+=1050*dt
                new_foot=self.ypos+self.height()
                if self.config['window_standing'] and self.vy>0:
                    for hwnd,rect in self.supports:
                        center=self.xpos+self.width()/2
                        if rect.left()+25<center<rect.right()-25 and old_foot<=rect.top()+3<=new_foot:
                            if rect.top()<self.screen_area().top()+self.height():continue
                            self.ypos=rect.top()-self.height();self.attached=hwnd;self.attached_rect=rect;self.landing(self.vy);self.vy=0;break
            if self.attached:self.vy=0
            self.clamp_position();self.place()
        busy=self.bridge.state in (ChatState.SENDING,ChatState.GENERATING)
        moving=self.ball_active or abs(self.vx)>12 or abs(self.vy)>60
        airborne=self.ball_active or (not fixed and not free and self.config['gravity'] and not self.attached and self.ypos+self.height()<self.screen_area().bottom()-3)
        cursor=QCursor.pos()
        if self.pending_impact and not airborne and not moving and not self.dragging:
            if self.config['spontaneous_actions']:self.behavior.queue('meme_dizzy',now,.5)
            self.pending_impact=0
        if self.paused or self.chat_open or self.dragging or busy or airborne:
            self.behavior.interrupted()
        old_rest=self.behavior.rest
        reaction=self.behavior.observe(now,self.system_idle,(cursor.x(),cursor.y()),
            (self.xpos,self.ypos,self.width(),self.height()),
            blocked=self.paused or self.chat_open or self.pressed or self.dragging or busy or airborne,
            enabled=self.config['spontaneous_actions'],quiet=self.config['quiet'],moving=moving,
            explicit_sleep=self.sleeping,can_pet=not self.config['click_through'],mood=self.emotion.mood,
            reaction_busy=self.player.until>now)
        base='sleep' if self.sleeping else self.behavior.rest if self.config['spontaneous_actions'] else 'idle'
        if self.dragging or self.ball_active:base='drag'
        elif airborne and self.vy>90:base='fall'
        elif busy:base='working'
        elif moving and base not in ('sleep','drowsy','sit'):base='walk'
        elif self.music_playing and base in ('idle','sit') and 'music' in self.pack.actions:base='music'
        if self.chat_open and not self.sleeping and not busy:
            base='music' if (self.music_playing and 'music' in self.pack.actions) else 'idle'
        interrupted=self.dragging or moving or busy or self.chat_open or airborne
        returned=old_rest!='idle' and self.behavior.rest=='idle' and not self.sleeping
        if ((self.player.action.effect=='pose' and (interrupted or returned) or
                self.natural_started==self.player.started and interrupted) and
                (self.player.action.name!=base or self.player.until>now)):
            self.player.play(base,0,True)
            self.behavior.interrupted()
            if interrupted:reaction=None
            if returned:
                if not reaction:self.behavior.queue('perk_up',now,1)
                self.behavior.next_reaction=min(self.behavior.next_reaction,now+1)
        self.player.set_base(base);self.player.tick(now)
        if reaction and base=='music' and reaction in ('sit','blink_slow','look_around','stretch'):
            reaction=None
        if reaction:
            if reaction=='pat':
                self.emotion.mood=min(1,self.emotion.mood+.025);self.emotion.last=now
            fallback={'wake_up':'happy','notice':'curious','pat':'happy','content':'happy',
                      'yawn':'stretch','look_around':'curious','blink_slow':'idle'}
            name=reaction if reaction in self.pack.actions else fallback.get(reaction,'idle')
            duration=self.behavior.random.uniform(25,40) if reaction=='sit' else self.pack.actions[name].duration
            if self.player.play(name,duration):
                self.natural_started=self.player.started
                self.behavior.performed(name,now,duration)
        fx_on=bool(self.config['emotion_effects']) and not bool(self.config['reduced_motion'])
        if (fx_on and self.music_playing and self.config.values.get('ambient_visuals',True)
                and not self.dragging and not self.sleeping and now-self._music_note_last>=1.35):
            self.fx.emit_music_note(self.width(),self.height(),now)
            self._music_note_last=now
        self.fx.tick(now,self.player.action.name,self.emotion.mood,self.width(),self.height(),fx_on)
        self.update()
        if self.config['reminder_minutes'] and now>=self.next_reminder:
            self.next_reminder=now+self.config['reminder_minutes']*60
            if not self.config['quiet']:self.reminder_requested.emit()

    def landing(self,impact):
        if self.land_until>time.monotonic():return
        self.land_until=time.monotonic()+.24
        self.bounce_vel+=min(6.5,max(2.2,impact/145.0))
        if impact>650:
            self.pending_impact=max(impact,self.pending_impact)
            self.player.play('hurt',.5,True)
        else:self.player.play('land',.45,True)
        if self.config['spontaneous_actions'] and impact<=650:self.behavior.landed(time.monotonic())

    def chat_state(self,state,detail):
        if self.dragging or self.ball_active:
            return
        if state in (ChatState.SENDING.value,ChatState.GENERATING.value) and self.player.action.effect=='pose':
            self.player.play('working',0,True)
        elif state==ChatState.COMPLETED.value:self.player.play('happy',1.6)
        elif state==ChatState.FAILED.value:self.player.play('hurt',1.8)
        # Only status is animated. No local line impersonates a model response.

    def hit_region(self,position):
        x=position.x()/self.width();y=position.y()/self.height()
        for region in self.pack.regions:
            a,b,c,d=region['rect']
            if a<=x<=c and b<=y<=d:return region['name']
        return 'body'

    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.RightButton:
            if self.config.values.get('radial_menu',True):
                self.radial_menu.open_at(
                    self.geometry().center(),
                    skin=self.config['bubble_skin'],
                    reduced_motion=bool(self.config['reduced_motion']),
                )
            else:
                self.menu().exec(event.globalPosition().toPoint())
            return
        if event.button()==Qt.MouseButton.MiddleButton:
            self.chat_requested.emit()
            return
        if event.button()!=Qt.MouseButton.LeftButton:return
        if self.ball_active:
            # 空中/滚地一把接住！保留当前角度平滑过渡到拎起态，避免角度瞬移
            err=((self.throw_angle+180.0)%360.0)-180.0
            self.drag_angle=max(-32.0,min(32.0,err))
            self.drag_ang_vel=max(-120.0,min(120.0,self.throw_spin*0.35))
            self.ball_active=False;self.vx=self.vy=0.0
            self.throw_angle=0.0;self.throw_spin=0.0
            self.ball_bounces=0;self.ball_peak_speed=0.0
            self._set_ball_pad(False)
        if self.config['duck_sound']:self.duck.play('press')
        self.pressed=True;self.dragging=False;self.press_point=event.globalPosition().toPoint()
        self.animate_press(1.0)
        self.offset=self.press_point-QPoint(round(self.xpos),round(self.ypos))
        self.press_local=event.position().toPoint()
        self.samples=[(time.monotonic(),self.xpos,self.ypos)]
        self.hold_timer.start(600)

    def mouseMoveEvent(self,event):
        if not self.pressed:return
        point=event.globalPosition().toPoint()
        if not self.dragging and (point-self.press_point).manhattanLength()<QApplication.startDragDistance():return
        now=time.monotonic()
        if not self.dragging:
            self.animate_press(0.0)
            self.hold_timer.stop();self.single_timer.stop();self.attached=None;self.vx=self.vy=0
            self.drag_ang_vel+=18.0 if (point.x()>=self.press_point.x()) else -18.0
            self._set_drag_tall(True)
            self.player.play('drag',0,True)
        self.dragging=True
        new_x=point.x()-self.offset.x();new_y=point.y()-self.offset.y()
        if self.samples:
            dt_m=max(0.008,now-self.samples[-1][0])
            inst_vx=(new_x-self.samples[-1][1])/dt_m
            self.drag_target_angle=max(-28.0,min(28.0,-inst_vx*0.022))
        self.drag_last_move=now
        self.xpos=new_x;self.ypos=new_y
        self.samples.append((now,self.xpos,self.ypos));self.samples=self.samples[-8:]
        self.place()

    def mouseReleaseEvent(self,event):
        if event.button()!=Qt.MouseButton.LeftButton or not self.pressed:return
        if self.config['duck_sound']:self.duck.play('release')
        self.hold_timer.stop();self.pressed=False
        self.animate_press(0.0)
        if self.dragging:
            self.dragging=False;now=time.monotonic();self.emotion.last=now
            self._set_drag_tall(False)
            self.behavior.released(now)
            self.bounce_vel+=3.0
            if self.config['mode']=='fixed':
                self.dock_bottom_right(QApplication.screenAt(event.globalPosition().toPoint()))
                self.player.play('idle',0,True)
                return
            recent=[s for s in self.samples if now-s[0]<.10]
            if len(recent)>1 and now-recent[-1][0]<.075:
                elapsed=max(.016,recent[-1][0]-recent[0][0])
                raw_vx=(recent[-1][1]-recent[0][1])/elapsed
                raw_vy=(recent[-1][2]-recent[0][2])/elapsed
            else:
                raw_vx=raw_vy=0.0
            throw_speed=math.hypot(raw_vx,raw_vy)
            if (self.config.values.get('ball_physics',True)
                    and not self.config['reduced_motion']
                    and throw_speed>=240.0):
                # 拎起快速甩手 -> 像球一样抛飞、旋转、四边弹跳！
                self.ball_active=True
                self.ball_bounces=0
                self.ball_peak_speed=throw_speed
                self.ball_last_sfx=0.0
                self.vx=max(-2400.0,min(2400.0,raw_vx*1.15))
                self.vy=max(-2200.0,min(2200.0,raw_vy*1.15))
                self.throw_angle=max(-35.0,min(35.0,self.drag_angle))
                spin=self.vx*0.42+self.drag_ang_vel*1.8
                if abs(spin)<120.0:
                    spin=140.0 if self.vx>=0 else -140.0
                self.throw_spin=max(-760.0,min(760.0,spin))
                self._set_ball_pad(True)
                self.player.play('drag',0,True)
                self.place()
                return
            if self.config['mode']=='free':
                # 轻轻放下：保留短距果冻阻尼，停在 master 放的位置不乱掉
                self.vx=max(-480.0,min(480.0,raw_vx*0.45))
                self.vy=max(-420.0,min(420.0,raw_vy*0.42))
                self.clamp_position();self.place()
                if abs(self.vx)<=12 and abs(self.vy)<=12:
                    self.vx=self.vy=0.0;self.persist()
                self.player.play('land',0.38,True)
                return
            self.vx=max(-1000,min(1000,raw_vx))
            self.vy=max(-1100,min(1100,raw_vy))
            airborne=self.config['gravity'] and self.ypos+self.height()<self.screen_area().bottom()-4
            self.player.play('fall' if airborne else 'land',0 if airborne else .4,True)
            self.clamp_position();self.place()
        elif time.monotonic()-self.hold_last>.5:
            self.single_timer.start(QApplication.doubleClickInterval())

    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self.single_timer.stop();self.hold_timer.stop()
            self.pressed=False;self.dragging=False
            if self._drag_tall:
                self._set_drag_tall(False)
            if self.ball_active or self._ball_pad:
                self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
                self._set_ball_pad(False)
            self.animate_press(0.0)
            self.bounce_vel+=2.4
            self.wake()
            self.chat_requested.emit()
            self.hold_last=time.monotonic()

    def animate_press(self,target):
        self.press_animation.stop()
        if self.config['reduced_motion']:
            self.update_press(0.0)
            return
        self.press_animation.setStartValue(self.press_amount)
        self.press_animation.setEndValue(target)
        self.press_animation.start()

    def update_press(self,amount):
        self.press_amount=float(amount)
        self.update()

    def event(self,event):
        etype=event.type()
        if etype==QEvent.Type.UngrabMouse and (getattr(self,'pressed',False) or getattr(self,'_drag_tall',False)):
            self.pressed=False;self.dragging=False
            self._set_drag_tall(False)
            self.hold_timer.stop()
            self.animate_press(0.0)
        elif etype==QEvent.Type.Hide:
            if getattr(self,'pressed',False) or getattr(self,'dragging',False) or getattr(self,'_drag_tall',False):
                self.pressed=False;self.dragging=False
                self._set_drag_tall(False)
                self.hold_timer.stop()
                self.animate_press(0.0)
            if getattr(self,'ball_active',False) or getattr(self,'_ball_pad',False):
                self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
                self._set_ball_pad(False)
        return super().event(event)

    def single_click(self):
        self.wake();self.touch(self.hit_region(self.press_local))

    def long_touch(self):
        if self.pressed and not self.dragging:
            self.hold_last=time.monotonic();self.wake();self.touch('head')

    def touch(self,region):
        self.behavior.interrupted()
        action=self.emotion.touch(region)
        if action=='hurt' and 'meme_pout' in self.pack.actions:action='meme_pout'
        elif action!='hurt':
            specific={'head':'meme_smug' if self.emotion.mood>.65 else 'pat','cheek':'shy','horn':'meme_shock','wing':'wing_adjust','tail':'tail_flick'}
            candidate=specific.get(region,action)
            if candidate in self.pack.actions:action=candidate
        duration=self.pack.actions[action].duration or 1.7
        self.player.play(action,duration,True)
        self.behavior.performed(action,time.monotonic(),duration)

    def wheelEvent(self,event):
        if not (event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            return
        if self.dragging or self.ball_active:
            return
        dy=event.angleDelta().y()
        if not dy:
            return
        self.config['scale']=round(max(.5,min(2.5,self.config['scale']+(.1 if dy>0 else -.1))),2)
        self.apply_settings();self.config.save()

    def wake(self):
        self.sleeping=False;self.emotion.last=time.monotonic();self.system_idle=0
        self.behavior.rest='idle';self.player.play('idle',0,True)

    def set_mode(self,mode):
        self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
        self._set_ball_pad(False)
        self.config['mode']=mode;self.vx=self.vy=0;self.wake()
        if mode=='fixed':self.dock_bottom_right()
        self.config.save()

    def recover(self):
        self.config['click_through']=False;self.paused=False
        self.pressed=False;self.dragging=False
        if self._drag_tall:
            self._set_drag_tall(False)
        if self.ball_active or self._ball_pad:
            self.ball_active=False;self.throw_angle=0.0;self.throw_spin=0.0
            self._set_ball_pad(False)
        if self.size()!=self._base_size:
            self.resize(self._base_size)
            self.mask_signature=None
            self.update_mask()
        self.show();click_through(self,False)
        self.clamp_position();self.place();self.raise_()

    def set_bubble_skin(self,skin):
        if skin not in BUBBLE_SKIN_KEYS:return
        self.config['bubble_skin']=skin
        self.config.save()
        self.skin_changed.emit(skin)

    def set_persona_mode(self,mode,*,preview=True):
        key=normalize_persona(mode)
        self.config['persona_mode']=key
        self.config.save()
        sync_style_rule_file(DATA/'style-rule.txt',key)
        self.persona_changed.emit(key)
        p=get_persona(key)
        if self.config.values.get('emotion_effects',True):
            self.fx.burst_fx(p.preview_fx,float(self.width()),float(self.height()),time.monotonic())
        if preview:
            self.bubble_preview_requested.emit(p.switch_preview)

    def set_special_mode(self,mode,*,preview=True):
        key=normalize_special_mode(mode)
        self.config['special_mode']=key
        self.config.save()
        sync_special_mode_file(DATA/'special-mode.txt',key)
        self.special_mode_changed.emit(key)
        sm=get_special_mode(key)
        if self.config.values.get('emotion_effects',True):
            self.fx.burst_fx(sm.preview_fx,float(self.width()),float(self.height()),time.monotonic())
        if preview:
            self.bubble_preview_requested.emit(sm.switch_preview)

    def toggle_auto_screen_read(self,checked=None):
        self.config['auto_screen_read']=not bool(self.config['auto_screen_read']) if checked is None else bool(checked)
        self.config.save()
        self.auto_screen_changed.emit()

    def set_auto_screen_interval(self,seconds):
        seconds=max(15,min(3600,int(seconds)))
        self.config['auto_screen_interval']=seconds
        self.config.save()
        self.auto_screen_changed.emit()

    def prompt_auto_screen_interval(self):
        current=max(15,min(3600,int(self.config['auto_screen_interval'])))
        value,ok=QInputDialog.getInt(
            self,'自动读屏幕间隔','设置自动发送屏幕截图的间隔（秒，15 ~ 3600）：',
            current,15,3600,15
        )
        if ok:
            self.set_auto_screen_interval(value)

    def menu(self):
        dark=self.config['bubble_skin'] in DARK_SKINS
        menu=QMenu()
        menu.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint,True)
        menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground,True)
        if dark:
            menu.setStyleSheet(
                'QMenu{background:#1d1636;color:#efe8ff;border:1px solid #8b5cf6;border-radius:10px;padding:6px;}'
                'QMenu::item{padding:7px 22px;border-radius:6px;}'
                'QMenu::item:selected{background:#342561;color:#f9a8d4;}'
                'QMenu::item:disabled{color:#c4b5fd;font-weight:700;}'
                'QMenu::separator{height:1px;background:rgba(167,139,250,70);margin:4px 10px;}'
            )
        else:
            menu.setStyleSheet(
                'QMenu{background:#fdfaff;color:#4a3366;border:1px solid #d4b8ef;border-radius:10px;padding:6px;}'
                'QMenu::item{padding:7px 22px;border-radius:6px;}'
                'QMenu::item:selected{background:#efe2ff;color:#6d39d6;}'
                'QMenu::item:disabled{color:#7c4dff;font-weight:700;}'
                'QMenu::separator{height:1px;background:#eadcf7;margin:4px 10px;}'
            )
        mood_label,_=mood_summary(self.emotion.mood,self.emotion.count)
        mood_item=menu.addAction(mood_label);mood_item.setEnabled(False)
        menu.addSeparator()
        menu.addAction('和哈基米说话',self.chat_requested.emit)
        menu.addAction('再看上一条回复（含动画）',self.last_reply_requested.emit)
        hist_entries=self.history_provider() if callable(getattr(self,'history_provider',None)) else []
        if hist_entries:
            from .stage_history import StageHistoryStore
            hist_menu=menu.addMenu(f'🕰️ 历史回放（{len(hist_entries)}）')
            for entry in hist_entries[:12]:
                eid=str(entry.get('id') or '')
                if not eid:
                    continue
                hact=hist_menu.addAction(StageHistoryStore.format_menu_label(entry))
                hact.triggered.connect(lambda checked=False,entry_id=eid:self.history_replay_requested.emit(entry_id))
        shortcut=self.config['hotkey_screenshot']
        text='截屏请哈基米评论' + (f'\t{shortcut}' if shortcut else '')
        menu.addAction(text,self.screenshot_requested.emit)
        cur_persona=get_persona(self.config.values.get('persona_mode','normal'))
        persona_menu=menu.addMenu(f'🎭 人格模式：{cur_persona.name}')
        for p in PERSONAS:
            pact=persona_menu.addAction(p.menu_label)
            pact.setCheckable(True)
            pact.setChecked(p.key==cur_persona.key)
            pact.setToolTip(p.description)
            pact.triggered.connect(lambda checked=False,k=p.key:self.set_persona_mode(k))
        cur_special=get_special_mode(self.config.values.get('special_mode',DEFAULT_SPECIAL_MODE))
        special_menu=menu.addMenu(f'✨ 特殊模式：{cur_special.name}')
        for sm in list_special_modes():
            sact=special_menu.addAction(sm.menu_label)
            sact.setCheckable(True)
            sact.setChecked(sm.key==cur_special.key)
            sact.setToolTip(sm.description)
            sact.triggered.connect(lambda checked=False,k=sm.key:self.set_special_mode(k))
        special_menu.addSeparator()
        special_menu.addAction('🧹 清空屏幕弹幕 / 剧情气泡',self.stage_clear_requested.emit)
        auto_on=bool(self.config['auto_screen_read'])
        auto_sec=max(15,min(3600,int(self.config['auto_screen_interval'])))
        auto_title=f'自动读屏幕：开（{auto_sec}秒）' if auto_on else f'自动读屏幕：关（{auto_sec}秒）'
        auto_menu=menu.addMenu(auto_title)
        auto_toggle=auto_menu.addAction('开启自动读屏（黑话锐评）')
        auto_toggle.setCheckable(True)
        auto_toggle.setChecked(auto_on)
        auto_toggle.triggered.connect(lambda checked=False:self.toggle_auto_screen_read(checked))
        auto_menu.addAction('立即黑话读屏一次',self.auto_screen_now_requested.emit)
        auto_menu.addSeparator()
        for sec,label in [(30,'每 30 秒'),(60,'每 60 秒（1 分钟）'),(120,'每 120 秒（2 分钟）'),(300,'每 300 秒（5 分钟）'),(600,'每 600 秒（10 分钟）')]:
            act=auto_menu.addAction(label)
            act.setCheckable(True)
            act.setChecked(auto_sec==sec)
            act.triggered.connect(lambda checked=False,s=sec:self.set_auto_screen_interval(s))
        auto_menu.addSeparator()
        auto_menu.addAction(f'自定义间隔秒数…（当前 {auto_sec} 秒）',self.prompt_auto_screen_interval)
        music_menu=menu.addMenu('🎵 网易云音乐')
        music_menu.addAction('播放 / 暂停',lambda checked=False:self.run_music_action('play_pause'))
        music_menu.addAction('下一首',lambda checked=False:self.run_music_action('next'))
        music_menu.addAction('上一首',lambda checked=False:self.run_music_action('prev'))
        music_menu.addSeparator()
        music_menu.addAction('搜歌点播…',self.prompt_play_song)
        vol_menu=music_menu.addMenu('独立音量（仅网易云）')
        for pct in (20,40,60,80,100):
            vol_menu.addAction(f'{pct}%',lambda checked=False,v=pct:self.run_music_action('set_volume',volume=v))
        vol_menu.addSeparator()
        vol_menu.addAction('静音 / 取消静音',lambda checked=False:self.run_music_action('toggle_mute'))
        menu.addSeparator()
        skins=menu.addMenu('气泡主题皮肤')
        for key,label in BUBBLE_SKINS:
            act=skins.addAction(label);act.setCheckable(True);act.setChecked(self.config['bubble_skin']==key)
            act.triggered.connect(lambda checked=False,k=key:self.set_bubble_skin(k))
        feel_menu=menu.addMenu('✨ 美化与交互手感')
        act_amb=feel_menu.addAction('动态阴影、微光与听歌律动')
        act_amb.setCheckable(True);act_amb.setChecked(bool(self.config.values.get('ambient_visuals',True)))
        act_amb.triggered.connect(lambda checked=False:self._toggle_flag('ambient_visuals',checked))
        act_ball=feel_menu.addAction('拎起抛球弹跳物理（甩手可扔来扔去）')
        act_ball.setCheckable(True);act_ball.setChecked(bool(self.config.values.get('ball_physics',True)))
        act_ball.triggered.connect(lambda checked=False:self._toggle_flag('ball_physics',checked))
        act_rad=feel_menu.addAction('右键毛玻璃环形轮盘')
        act_rad.setCheckable(True);act_rad.setChecked(bool(self.config.values.get('radial_menu',True)))
        act_rad.triggered.connect(lambda checked=False:self._toggle_flag('radial_menu',checked))
        act_hov=feel_menu.addAction('鼠标悬停自动弹输入栏（默认关闭防遮挡）')
        act_hov.setCheckable(True);act_hov.setChecked(bool(self.config.values.get('hover_chat',False)))
        act_hov.triggered.connect(lambda checked=False:self._toggle_flag('hover_chat',checked))
        acc_menu=feel_menu.addMenu('头顶小配饰')
        cur_acc=self.config.values.get('accessories_mode','auto')
        for akey,alabel in HAKIMI_ACCESSORY_MENU:
            aact=acc_menu.addAction(alabel);aact.setCheckable(True);aact.setChecked(cur_acc==akey)
            aact.triggered.connect(lambda checked=False,k=akey:self._set_acc_mode(k))
        previews=menu.addMenu('情绪气泡预览')
        preview_samples=[
            ('♥ 开心喵','[喜]好耶！今天的状态超级棒，给 master 撒一把粉金星芒喵~'),
            ('☀ 暖心贴贴','[暖]master 辛苦啦，歇一会喝口水，猫猫安静陪着你喵。'),
            ('✿ 害羞','[羞]讨厌啦 master，突然一直摸猫猫头会脸红的……'),
            ('★ 得意哼哼','[傲][样式:星芒]哼哼，这种小难题对哈基米来说轻轻松松拿捏喵！'),
            ('✦ 极其惊人','[惊][样式:星芒]这真是一个极其惊人的发现！快看这里喵！'),
            ('✧ 思考云泡泡','[想][样式:思考]让猫猫歪头分析一下这里面的底层逻辑……'),
            ('⌘ 技术猫猫（赛博夜）','[码][样式:赛博]已定位核心模块，准备执行 `py_compile` 与离屏渲染验证喵。'),
            ('☁ 委屈巴巴','[委屈]呜呜，刚才点太快把猫猫戳晕了啦……'),
            ('☾ 困困摸鱼','[困]哈欠……有点困困的，再摸鱼五分钟喵……'),
            ('◈ 重要提醒','[提醒][样式:星芒]注意！别忘了保存手头的进度喵！'),
        ]
        for label,sample in preview_samples:
            previews.addAction(label,lambda checked=False,s=sample:self.bubble_preview_requested.emit(s))
        menu.addSeparator()
        if self.config['backend_mode']=='gemini_mcp':
            menu.addAction('显示 Gemini 后台窗口',self.bridge.open_conversation)
            menu.addAction('隐藏 Gemini 后台窗口',self.bridge.hide_conversation)
        menu.addAction('重建哈基米会话',self.bridge.new_chat)
        menu.addSeparator()
        modes=menu.addMenu('活动模式')
        for key,label in [('free','自由停放（可随意拖动）'),('fixed','固定右下角'),('follow','跟随鼠标'),('roam','自由漫游')]:
            action=modes.addAction(label);action.setCheckable(True);action.setChecked(self.config['mode']==key);action.triggered.connect(lambda checked=False,k=key:self.set_mode(k))
        menu.addAction('复位右下角', self.reset_bottom_right)
        menu.addAction('暂停动作' if not self.paused else '继续动作',self.toggle_pause)
        menu.addSeparator();menu.addAction('设置',self.settings_requested.emit)
        menu.addAction('隐藏',self.hide_pet)
        menu.addAction('鼠标穿透',self.toggle_through)
        plugins=[cmd for cmd in getattr(self,'plugin_commands',[]) if cmd.get('kind') not in ('animation','local_bubble')]
        if plugins:
            extension=menu.addMenu('小工具')
            for cmd in plugins:extension.addAction(str(cmd.get('label','工具'))[:40],lambda checked=False,c=cmd:self.run_plugin(c))
        menu.addSeparator();menu.addAction('退出',self.exit_requested.emit)
        return menu

    def reset_bottom_right(self):
        self.dock_bottom_right()
        self.persist()

    def _toggle_flag(self,key,checked):
        self.config[key]=bool(checked)
        self.config.save()
        self.update()

    def _set_acc_mode(self,mode):
        self.config['accessories_mode']=mode
        self.config.save()
        self.update()

    def toggle_pause(self):self.paused=not self.paused
    def run_music_action(self,action,**kwargs):
        def _worker():
            try:
                res=control_music(action,**kwargs)
                logging.info('Music menu action %s -> %s',action,res.get('status'))
            except Exception:
                logging.exception('Music menu action %s failed',action)
            finally:
                self.music_action_done.emit(action)
        threading.Thread(target=_worker,name=f'hakimi-music-{action}',daemon=True).start()

    def prompt_play_song(self):
        text,ok=QInputDialog.getText(self,'网易云搜歌点播','输入想放的歌名或歌手（例如：雨爱 杨丞琳）：')
        q=text.strip()
        if ok and q:
            self.run_music_action('play_song',query=q)

    def hide_pet(self):self.hide()
    def toggle_through(self):
        self.config['click_through']=not self.config['click_through'];click_through(self,self.config['click_through']);self.config.save()
    def run_plugin(self,cmd):
        kind=cmd.get('kind')
        if kind=='animation':self.player.play(cmd.get('action','idle'),float(cmd.get('seconds',2)))
        elif kind=='chat_entry':self.bridge.open_conversation()
        elif kind=='reminder':
            self.config['reminder_minutes']=max(0,min(240,int(cmd.get('minutes',0))));self.next_reminder=time.monotonic()+self.config['reminder_minutes']*60
    def persist(self):
        self.config['x']=round(self.xpos);self.config['y']=round(self.ypos)
        self.config['mood']=self.emotion.mood;self.config['touch_count']=self.emotion.count;self.config.save()
    def shutdown(self):
        self.timer.stop();self.duck.close()
        self.radial_menu.close()
        if self._ball_pad:
            self._set_ball_pad(False)
        self.persist()


from .bridge import ChatState
