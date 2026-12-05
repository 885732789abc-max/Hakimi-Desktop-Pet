"""Offline renderer regressions. No account, sound, desktop window or network needed."""
import math
import os
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QApplication

from hakimi import pet
from hakimi.config import DEFAULTS


class Settings(dict):
    @property
    def values(self):
        return self


class Bridge(QObject):
    state_changed = Signal(str, str)
    state = None


class Recorder:
    def __init__(self):
        self.rects = []

    def drawPixmap(self, dest, pixmap, source):
        self.rects.append(dest)


class RenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.cfg = Settings(DEFAULTS)
        self.cfg.update(accessories_mode="sleepcap", ambient_visuals=False,
                        emotion_effects=False, mode="free")
        for name in ("DuckSound", "click_through", "is_screen_fullscreen"):
            mock = patch.object(pet, name, return_value=False)
            mock.start()
            self.addCleanup(mock.stop)
        self.bridge = Bridge()
        self.widget = pet.Pet(self.cfg, self.bridge)
        self.widget.timer.stop()
        self.addCleanup(self.widget.close)

    def test_real_pet_geometry_and_paint_at_three_scales(self):
        w = self.widget
        for scale in (.65, 1., 2.15):
            self.cfg["scale"] = scale
            w.apply_settings()
            w.timer.stop()
            for name, mode, xy in [
                ("idle", "normal", (.550, .348)), ("sleep", "normal", (.550, .348)),
                ("music", "normal", (.550, .348)), ("drag", "drag", (.525, .185)),
                ("drag", "ball", (.525, .185))]:
                with self.subTest(scale=scale, mode=mode, name=name):
                    w._set_ball_pad(False)
                    w._set_drag_tall(False)
                    if mode == "drag":
                        w._set_drag_tall(True)
                    elif mode == "ball":
                        w._set_ball_pad(True)
                    w.player.play(name, 0, True)
                    w.player.started -= 1
                    recorder = Recorder()
                    w.draw_sprite(recorder, w.player.frame(), time.monotonic())
                    body, cap = recorder.rects
                    self.assertAlmostEqual((cap.x()+.44*cap.width()-body.x())/body.width(), xy[0])
                    self.assertAlmostEqual((cap.y()+.71*cap.height()-body.y())/body.height(), xy[1])
                    # The opaque tip of the hat starts at 0.28 of the PNG.
                    origin_y = w.height()*.5 if mode == "ball" else w.height()
                    self.assertGreaterEqual(origin_y+cap.y()+.275*cap.height(), -.25)
                    image = QImage(w.size(), QImage.Format.Format_ARGB32_Premultiplied)
                    image.fill(Qt.GlobalColor.transparent)
                    w.render(image)
                    self.assertFalse(image.isNull())
                    self.assertTrue(any(image.pixelColor(w.width()//2, y).alpha() > 220
                                        for y in range(w.height())))
            w._set_ball_pad(False)

    def test_disabled_and_auto_music_hide_cap(self):
        w = self.widget
        for mode, action in [("off", "idle"), ("auto", "music")]:
            self.cfg["accessories_mode"] = mode
            w.player.play(action, 0, True)
            w.player.started -= 1
            recorder = Recorder()
            w.draw_sprite(recorder, w.player.frame(), time.monotonic())
            self.assertEqual(len(recorder.rects), 1)

    def test_expression_dissolve_preserves_fur_opacity(self):
        w = self.widget
        self.cfg["accessories_mode"] = "off"
        source, dest = QPixmap(32, 32), QPixmap(32, 32)
        source.fill(QColor("red"))
        dest.fill(QColor("blue"))
        w.player.play("happy", 0, True)
        w.player.previous = source
        w.player.previous_name = "cat-idle.png"
        image = QImage(w.size(), QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        with QPainter(image) as painter:
            painter.translate(w.width()/2, w.height())
            w.draw_sprite(painter, dest, w.player.started + w.player.transition/2)
        pixel = image.pixelColor(w.width()//2, w.height()//2)
        self.assertGreaterEqual(pixel.alpha(), 252)
        self.assertTrue(121 <= pixel.red() <= 134 and 121 <= pixel.blue() <= 134, pixel)
        self.cfg["reduced_motion"] = True
        recorder = Recorder()
        w.draw_sprite(recorder, dest, w.player.started + w.player.transition/2)
        self.assertEqual(len(recorder.rects), 1)
        self.assertIsNone(w.player.previous)

    def test_uncacheable_size_does_not_resample_every_paint(self):
        w = self.widget
        src = w.pack.load("cat-idle.png")
        self.assertEqual(w._sharp_frame(src, 1600, 1300).cacheKey(), src.cacheKey())

    def test_spring_after_late_frame_matches_many_timely_frames(self):
        for stiffness, damping in [(155., 10.2), (185., 13.5), (240., 14.5)]:
            slow = pet.damped_spring(10., -17., 0., stiffness, damping, .25)
            fine = (10., -17.)
            for _ in range(15):
                fine = pet.damped_spring(*fine, 0., stiffness, damping, 1/60)
            for a, b in zip(slow, fine):
                self.assertTrue(math.isclose(a, b, abs_tol=1e-9))
            self.assertLess(abs(slow[0]), 10.)

    def test_bad_custom_anchors_use_default(self):
        for spec in [{"default": ["bad", 0, 1]}, {"default": [9, .3, .6]}, None]:
            with patch.dict(self.widget.pack.manifest, {"sleepcap_anchors": spec}):
                self.assertEqual(pet.sleepcap_anchor(self.widget.pack, "x"), (.550, .348, .72))


if __name__ == "__main__":
    unittest.main()
