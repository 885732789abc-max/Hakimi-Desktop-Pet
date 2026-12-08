from __future__ import annotations

import json
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from .personas import DEFAULT_PERSONA, normalize_persona
from .special_modes import DEFAULT_SPECIAL_MODE, normalize_special_mode

ROOT = Path(getattr(sys, '_MEIPASS', Path(__file__).resolve().parents[2]))
HOME = Path(sys.executable).parent if getattr(sys, 'frozen', False) else ROOT
DATA = HOME / 'data'

DEFAULT_AUTO_SCREEN_PROMPT = (
    '【自动读屏】请看主人当前的屏幕截图，用高浓度中文黑话/公式弹幕方式锐评一下：'
    '识别到具体游戏优先查 query_game_memes 本地黑话库，甩1句精准公式弹幕或圈内黑话开炮 + 1~2句油嘴滑舌的短辣猫猫拆台吐槽，绝不无脑吹捧媚主、绝不端 AI 助手腔。'
    '如遇特别有节目效果的高光或惨烈翻车瞬间（例如残血名场面），也可酌情顺手调用 control_music 切一首应景 BGM 整活，但平时别频繁切歌打扰听歌。'
)

DEFAULTS = dict(
    scale=1.0, opacity=1.0, mode='free', topmost=True,
    click_through=False, gravity=False, window_standing=False,
    quiet=True, duck_sound=True, reminder_minutes=0, fps=30, x=None, y=None,
    startup=False, chat_on_single=False,
    hotkey_show='Ctrl+Alt+Shift+H', hotkey_chat='Ctrl+Alt+Shift+J',
    hotkey_screenshot='F8',
    auto_screen_read=False, auto_screen_interval=120,
    auto_screen_prompt=DEFAULT_AUTO_SCREEN_PROMPT,
    pack='default', mood=0.0, touch_count=0, todos=[],
    reduced_motion=False,
    spontaneous_actions=True,
    bubble_skin='aurora',
    persona_mode=DEFAULT_PERSONA,
    special_mode=DEFAULT_SPECIAL_MODE,
    emotion_effects=True,
    hover_chat=False,
    ambient_visuals=True,
    accessories_mode='auto',
    radial_menu=True,
    ball_physics=True,
    # Dual-mode backend settings
    backend_mode='api',
    api_provider='openai',
    api_base_url='https://api.openai.com/v1',
    api_key='',
    api_model='gpt-4o-mini',
    api_timeout=60,
    mcp_port=17645,
    mcp_public_url='',
    mcp_browser_exe='',
    cloudmusic_exe='',
)


def atomic_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + '.tmp')
    with temp.open('w', encoding='utf-8') as f:
        json.dump(value, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(temp, path)


class Config:
    def __init__(self):
        DATA.mkdir(parents=True, exist_ok=True)
        self.path = DATA / 'settings.json'
        self.values = DEFAULTS.copy()
        self.problem = ''
        prune_saved = False
        if self.path.exists():
            try:
                saved = json.loads(self.path.read_text(encoding='utf-8'))
                if not isinstance(saved, dict):
                    raise ValueError('settings must be an object')
                self.values.update({k: v for k, v in saved.items() if k in DEFAULTS})
                prune_saved = any(k not in DEFAULTS for k in saved)
            except (ValueError, OSError):
                self.problem = '设置暂时读不出来，猫猫先用默认配置顶上。'
                logging.exception('Could not load settings')
        for k, low, high, default in [
            ('scale', .5, 2.5, 1), ('opacity', .25, 1, 1),
            ('fps', 10, 60, 30), ('reminder_minutes', 0, 240, 0),
            ('mood', -1, 1, 0),
        ]:
            try:
                self.values[k] = max(low, min(high, float(self.values[k])))
            except (ValueError, TypeError):
                self.values[k] = default
        if self.values['mode'] not in ('free', 'fixed', 'follow', 'roam'):
            self.values['mode'] = 'free'
        if self.values.get('bubble_skin') not in (
            'aurora', 'cyber_night', 'dreamy', 'mint_soda',
            'sunset_peach', 'sakura_mist', 'obsidian_gold', 'ocean_abyss',
        ):
            self.values['bubble_skin'] = 'aurora'
        if self.values.get('backend_mode') not in ('api', 'gemini_mcp'):
            self.values['backend_mode'] = 'api'
        self.values['persona_mode'] = normalize_persona(self.values.get('persona_mode'))
        self.values['special_mode'] = normalize_special_mode(self.values.get('special_mode'))
        self.values['emotion_effects'] = bool(self.values.get('emotion_effects', True))
        self.values['hover_chat'] = bool(self.values.get('hover_chat', False))
        self.values['ambient_visuals'] = bool(self.values.get('ambient_visuals', True))
        self.values['radial_menu'] = bool(self.values.get('radial_menu', True))
        self.values['ball_physics'] = bool(self.values.get('ball_physics', True))
        if self.values.get('accessories_mode') not in ('auto', 'sleepcap', 'crown', 'beret', 'bow', 'sprout', 'off'):
            self.values['accessories_mode'] = 'auto'
        self.values['auto_screen_read'] = bool(self.values.get('auto_screen_read', False))
        for k, low, high, default in [
            ('auto_screen_interval', 15, 3600, DEFAULTS['auto_screen_interval']),
            ('api_timeout', 10, 300, DEFAULTS['api_timeout']),
            ('mcp_port', 1024, 65535, DEFAULTS['mcp_port']),
        ]:
            try:
                self.values[k] = max(low, min(high, int(round(float(self.values.get(k, default))))))
            except (ValueError, TypeError):
                self.values[k] = default
        for k in (
            'pack', 'hotkey_show', 'hotkey_chat', 'hotkey_screenshot', 'auto_screen_prompt',
            'api_provider', 'api_base_url', 'api_key', 'api_model',
            'mcp_public_url', 'mcp_browser_exe', 'cloudmusic_exe',
        ):
            if not isinstance(self.values.get(k), str):
                self.values[k] = DEFAULTS[k]
        if not self.values['auto_screen_prompt'].strip():
            self.values['auto_screen_prompt'] = DEFAULT_AUTO_SCREEN_PROMPT
        if self.values['hotkey_screenshot'].replace(' ', '').upper() == 'CTRL+ALT+SHIFT+K':
            self.values['hotkey_screenshot'] = DEFAULTS['hotkey_screenshot']
            prune_saved = True
        if not isinstance(self.values['todos'], list):
            self.values['todos'] = []
        if prune_saved:
            try:
                self.save()
            except OSError:
                self.problem = '设置清理暂时没能保存，哈基米稍后再试。'
                logging.exception('Could not prune obsolete settings')

    def __getitem__(self, key):
        return self.values[key]

    def __setitem__(self, key, value):
        self.values[key] = value

    def save(self):
        atomic_json(self.path, self.values)


def setup_logging():
    DATA.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(DATA / 'hakimi.log', maxBytes=512000,
                                  backupCount=3, encoding='utf-8')
    logging.basicConfig(level=logging.INFO, handlers=[handler],
                        format='%(asctime)s %(levelname)s %(message)s')
