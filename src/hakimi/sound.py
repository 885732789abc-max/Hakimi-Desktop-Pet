"""Zero-dependency cute pop/squish sound feedback for Hakimi desktop pet.

Synthesizes lightweight CC0 WAV sound effects into `data/audio/` on first run
using Python stdlib (`wave`, `math`, `struct`), or uses custom user-provided
`assets/audio/press.wav` & `release.wav` if present.
"""
from __future__ import annotations

import logging
import math
import struct
import sys
import wave
from pathlib import Path

from .config import DATA, ROOT

if sys.platform == "win32":
    import winsound
else:
    winsound = None


def _synthesize_pop(path: Path, *, f_start: float, f_end: float, duration: float = 0.085, volume: float = 0.28):
    sample_rate = 22050
    n_samples = int(sample_rate * duration)
    path.parent.mkdir(parents=True, exist_ok=True)
    frames = bytearray()
    phase = 0.0
    for i in range(n_samples):
        t = i / sample_rate
        progress = i / max(1, n_samples - 1)
        freq = f_start + (f_end - f_start) * (progress ** 0.75)
        phase += 2.0 * math.pi * freq / sample_rate
        env = math.sin(math.pi * progress) ** 0.65 * math.exp(-3.2 * progress)
        sample = (math.sin(phase) * 0.78 + math.sin(phase * 2.0) * 0.22) * env * volume
        val = max(-32767, min(32767, int(sample * 32767)))
        frames.extend(struct.pack("<h", val))
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))


class DuckSound:
    def __init__(self):
        self._files: dict[str, Path] = {}
        self._ensure_sounds()

    def _ensure_sounds(self):
        custom_dir = ROOT / "assets" / "audio"
        synth_dir = DATA / "audio"
        specs = {
            "press": (540.0, 920.0, 0.075),
            "release": (820.0, 520.0, 0.080),
        }
        for phase, (f0, f1, dur) in specs.items():
            custom = custom_dir / f"{phase}.wav"
            if custom.is_file():
                self._files[phase] = custom
                continue
            target = synth_dir / f"pop-{phase}.wav"
            if not target.is_file():
                try:
                    _synthesize_pop(target, f_start=f0, f_end=f1, duration=dur)
                except OSError:
                    logging.debug("Could not synthesize sound %s", phase, exc_info=True)
                    continue
            self._files[phase] = target

    def play(self, phase: str):
        if winsound is None:
            return
        file = self._files.get(phase)
        if not file or not file.is_file():
            return
        try:
            winsound.PlaySound(str(file), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except RuntimeError:
            pass

    def close(self):
        if winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except RuntimeError:
                pass
