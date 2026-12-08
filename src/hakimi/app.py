from __future__ import annotations

import ctypes
import logging
import os
import sys
import threading
from ctypes import wintypes

from PySide6.QtCore import QObject,QTimer,Qt,Signal
from PySide6.QtGui import QCursor,QIcon,QPixmapCache
from PySide6.QtNetwork import QLocalServer,QLocalSocket
from PySide6.QtWidgets import QApplication,QFileDialog,QSystemTrayIcon,QMessageBox

from .config import Config,ROOT,DATA,DEFAULT_AUTO_SCREEN_PROMPT,setup_logging
from .bridge import DesktopConversationBridge
from .music import get_playback_status, set_custom_cloudmusic_exe
from .personas import sync_style_rule_file
from .pet import Pet
from .special_modes import DEFAULT_SPECIAL_MODE, get_special_mode, sync_special_mode_file
from .stage_fx import StageDirector
from .stage_history import StageHistoryStore
from .platform_win import Hotkeys,monitor_rects,capture_screen_fast
from .ui import ChatPanel,Settings,ScreenshotPrompt,capture_screen
from .plugins import PluginRegistry
from .widgets_fx import MusicCapsule


class _CaptureSignals(QObject):
    finished = Signal(bool, bytes, bool)
    preview_ready = Signal(bool, bytes)
    music_status = Signal(bool, str, str, bool)


class Application:
    def __init__(self,app):
        self.app=app;self.config=Config()
        set_custom_cloudmusic_exe(self.config['cloudmusic_exe'])
        self.stage=StageDirector()
        self.stage_history=StageHistoryStore()
        self.bridge=DesktopConversationBridge(self.config,on_stage_action=self._dispatch_stage)
        self.pet=Pet(self.config,self.bridge)
        self.pet.history_provider=lambda: self.stage_history.list_recent(12)
        self.settings=Settings(self.config,self.bridge)
        self.chat=ChatPanel(self.bridge,self.show_settings)
        self.chat.pet=self.pet
        self.chat.apply_skin(self.config['bubble_skin'])
        self.chat.apply_persona(self.config['persona_mode'])
        self.music_capsule=MusicCapsule()
        self.music_capsule.apply_skin(self.config['bubble_skin'])
        self.music_capsule.music_action_requested.connect(self.pet.run_music_action)
        self.plugins=PluginRegistry();self.pet.plugin_commands=self.plugins.commands
        self.pet.chat_requested.connect(self.show_chat)
        self.pet.settings_requested.connect(self.show_settings)
        self.pet.screenshot_requested.connect(self.show_screenshot)
        self.pet.last_reply_requested.connect(self.replay_reply)
        self.pet.history_replay_requested.connect(self.replay_history_entry)
        self.pet.bubble_preview_requested.connect(lambda txt: self.chat.preview(txt, self.pet))
        self.pet.skin_changed.connect(self.on_skin_changed)
        self.pet.persona_changed.connect(self.on_persona_changed)
        self.pet.special_mode_changed.connect(self.on_special_mode_changed)
        self.pet.stage_clear_requested.connect(lambda: self.stage.dispatch('clear'))
        self.bridge.history.connect(self._on_bridge_history)
        self.bridge.skin_change_requested.connect(self.pet.set_bubble_skin)
        self.bridge.mood_delta_requested.connect(self.pet.adjust_mood)
        self.pet.auto_screen_changed.connect(self.on_auto_screen_changed)
        self.pet.auto_screen_now_requested.connect(lambda: self.trigger_auto_screen_read(manual=True))
        self.pet.music_action_done.connect(lambda _act: QTimer.singleShot(550, lambda: self.poll_music_status(force_capsule=True)))
        self.capture_pending=False
        self.screenshot_dialog=None
        self.pet.exit_requested.connect(app.quit)
        self.settings.applied.connect(self.apply)
        self.tray=QSystemTrayIcon(QIcon(str(ROOT/'assets/cat.ico')),app)
        self.tray.setToolTip('哈基米 · 双击唤出')
        self.tray.setContextMenu(self.pet.menu())
        self.tray.activated.connect(self.tray_activated)
        self.pet.reminder_requested.connect(lambda:self.tray.showMessage('休息一下','起来活动一下肩颈。'))
        self.tray.show()
        self.hotkeys=Hotkeys([self.pet.recover,self.show_chat,self.show_screenshot]);app.installNativeEventFilter(self.hotkeys)
        self.configure_hotkeys()
        self.save_timer=QTimer();self.save_timer.timeout.connect(self.save);self.save_timer.start(30000)
        self.ui_timer=QTimer();self.ui_timer.timeout.connect(self.update_ui_state);self.ui_timer.start(100)
        self._capture_signals=_CaptureSignals()
        self._capture_signals.finished.connect(self._on_auto_capture_done)
        self._capture_signals.preview_ready.connect(self.show_capture_preview)
        self._capture_signals.music_status.connect(self._on_music_status)
        self._music_polling=False
        self._last_music_key=('', False)
        self.music_timer=QTimer();self.music_timer.timeout.connect(self.poll_music_status);self.music_timer.start(2500)
        QTimer.singleShot(1200, self.poll_music_status)
        self._auto_black_retries=0
        self.auto_screen_timer=QTimer();self.auto_screen_timer.timeout.connect(self.trigger_auto_screen_read)
        self.sync_auto_screen_timer()
        app.aboutToQuit.connect(self.shutdown)
        self.bridge.start()
        if self.config.problem:self.settings.feedback.setText(self.config.problem)

    def configure_hotkeys(self):
        failed=self.hotkeys.configure(self.config['hotkey_show'],self.config['hotkey_chat'],self.config['hotkey_screenshot'])
        if failed:self.settings.feedback.setText('这些快捷键暂时不能登记：'+', '.join(failed)+'。托盘仍可唤回哈基米。')
    def tray_activated(self,reason):
        if reason in (QSystemTrayIcon.ActivationReason.DoubleClick,QSystemTrayIcon.ActivationReason.Trigger):self.pet.recover()
    def show_chat(self):
        self.pet.wake();self.chat.show_near(self.pet)
    def show_settings(self):
        self.settings.show();self.settings.raise_();self.settings.activateWindow()
    def _dispatch_stage(self, action, payload=None):
        res = self.stage.dispatch(action, payload)
        if str(action or '').strip().lower() != 'clear':
            self.stage_history.record_stage(action, payload or {}, message_id=self.bridge.pending)
        return res

    def _on_bridge_history(self, messages):
        self.stage_history.sync_messages(messages)

    def _replay_stage_events(self, events):
        if not events:
            return
        self.stage.dispatch('clear')
        for ev in events:
            act = ev.get('action')
            pl = ev.get('payload')
            if act and isinstance(pl, dict):
                try:
                    self.stage.dispatch(act, pl)
                except Exception:
                    logging.debug('Stage replay skipped for %s', act, exc_info=True)

    def _show_history_entry(self, entry):
        self.pet.recover()
        self.chat.pet = self.pet
        events = entry.get('events') or []
        self._replay_stage_events(events)
        reply_text = (entry.get('reply_text') or '').strip()
        if reply_text:
            self.chat.preview(reply_text, self.pet)
        elif events:
            summary = str(entry.get('summary') or '屏幕动画演出')
            self.chat.preview(f'[喜]正在重放历史动画：{summary}', self.pet)

    def replay_reply(self):
        entries = self.stage_history.list_recent(24)
        if entries:
            self._show_history_entry(entries[0])
            return
        self.pet.recover()
        self.chat.pet=self.pet
        self.chat.render(replay=True)

    def replay_history_entry(self, entry_id: str):
        entry = self.stage_history.get(entry_id)
        if entry is not None:
            self._show_history_entry(entry)
            return
        self.replay_reply()
    def show_screenshot(self):
        if self.capture_pending:return
        if self.screenshot_dialog is not None:
            self.screenshot_dialog.raise_();self.screenshot_dialog.activateWindow()
            return
        screen=QApplication.screenAt(QCursor.pos()) or self.pet.screen()
        self.capture_pending=True
        was_visible=self.pet.isVisible()
        self.chat.hide()
        self.chat.answers.hide()
        if was_visible:self.pet.hide()
        QTimer.singleShot(120,lambda:self.finish_capture(screen,was_visible))
    def finish_capture(self,screen,was_visible):
        bbox=monitor_rects().get(screen.name())
        if bbox:
            def worker():
                try:
                    image,_=capture_screen_fast(bbox,allow_black=True,max_edge=1560)
                except Exception:
                    logging.exception('Screenshot capture failed')
                    image=b''
                self._capture_signals.preview_ready.emit(was_visible,image)
            threading.Thread(target=worker,name='hakimi-screenshot',daemon=True).start()
            return
        try:
            image=capture_screen(screen)
        except RuntimeError:
            image=b''
        self.show_capture_preview(was_visible,image)
    def show_capture_preview(self,was_visible,image):
        self.capture_pending=False
        if was_visible:self.pet.show()
        if not image:
            QMessageBox.information(self.pet,'哈基米截图','这块屏幕暂时抓不到。')
            return
        dialog=ScreenshotPrompt(image,self.bridge.send,None)
        self.screenshot_dialog=dialog
        def finish(_):
            self.screenshot_dialog=None
            dialog.deleteLater()
        dialog.finished.connect(finish)
        dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
    def sync_auto_screen_timer(self):
        enabled=bool(self.config['auto_screen_read'])
        interval_s=max(15,min(3600,int(self.config['auto_screen_interval'])))
        interval_ms=interval_s*1000
        if enabled:
            if not self.auto_screen_timer.isActive() or self.auto_screen_timer.interval()!=interval_ms:
                self.auto_screen_timer.start(interval_ms)
        else:
            self.auto_screen_timer.stop()
    def on_auto_screen_changed(self):
        self.sync_auto_screen_timer()
        self.tray.setContextMenu(self.pet.menu())
        if self.config['auto_screen_read']:
            sec=int(self.config['auto_screen_interval'])
            self.chat.preview(f'[喜]自动读屏已开启，每 {sec} 秒给主人整一句黑话锐评喵~',self.pet)
        else:
            self.chat.preview('[暖]自动读屏已关闭，猫猫安静陪着主人喵。',self.pet)
    def trigger_auto_screen_read(self,manual=False):
        if not manual and not self.config['auto_screen_read']:
            self.auto_screen_timer.stop()
            return
        if self.capture_pending or self.screenshot_dialog is not None:
            return
        if not manual and self.pet.paused:
            return
        host=self.bridge.host
        if host and not host.generating:
            dropped=(self.bridge.mailbox.drop_pending_auto(15.0) if manual
                     else self.bridge.mailbox.expire_stale_auto(90.0))
            if dropped:
                self.bridge.pending=self.bridge.pending_message()
                if host.command and host.command.get('kind')=='wake' and host.command.get('request')!=self.bridge.pending:
                    host.command=None
                    host.dispatched=None
        if not self.bridge.ready:
            if manual:
                self.chat.preview(f'[想]Gemini 还没就绪（{self.bridge.detail}），稍等一下喵。',self.pet)
            return
        if self.bridge.pending is not None:
            if manual:
                self.chat.preview('[想]上一条还在等哈基米回传，马上就好喵~',self.pet)
            return
        if not manual and self.chat.isVisible() and self.chat.input.hasFocus():
            return
        screen=QApplication.screenAt(QCursor.pos()) or self.pet.screen() or QApplication.primaryScreen()
        if screen is None:
            return
        bbox=monitor_rects().get(screen.name())
        self.capture_pending=True
        def worker():
            try:
                image,is_black=capture_screen_fast(bbox,allow_black=False,max_edge=1280)
            except Exception:
                logging.exception('Background auto screen capture failed')
                image,is_black=b'',False
            self._capture_signals.finished.emit(bool(manual),image,bool(is_black))
        threading.Thread(target=worker,name='hakimi-auto-capture',daemon=True).start()
    def _on_auto_capture_done(self,manual,image,is_black):
        self.capture_pending=False
        if is_black:
            logging.info('Auto screen read skipped pure-black/transition frame (manual=%s, retries=%d)',
                         manual,self._auto_black_retries)
            if manual:
                self.chat.preview('[想]刚才抓到的是纯黑切幕画面，等画面亮了再点一次喵~',self.pet)
            elif self._auto_black_retries<2 and self.config['auto_screen_read']:
                self._auto_black_retries+=1
                QTimer.singleShot(4000,lambda:self.trigger_auto_screen_read(manual=False))
            return
        self._auto_black_retries=0
        if not image:
            logging.warning('Auto screen read failed to capture screen')
            if manual:
                self.chat.preview('[委屈]这块屏幕暂时抓不到喵……',self.pet)
            return
        special=get_special_mode(self.config['special_mode'])
        if special.key!=DEFAULT_SPECIAL_MODE and special.auto_screen_prompt:
            prompt_text=special.auto_screen_prompt
        else:
            prompt_text=(self.config['auto_screen_prompt'] or '').strip() or DEFAULT_AUTO_SCREEN_PROMPT
        if not prompt_text.startswith('【自动读屏'):
            prompt_text='【自动读屏】'+prompt_text
        if self.bridge.send(prompt_text,image=image):
            self.bridge.pending=self.bridge.pending_message()
            logging.info('Auto screen read queued (manual=%s, bytes=%d, interval=%ds)',
                         manual,len(image),int(self.config['auto_screen_interval']))
        elif manual:
            self.chat.preview('[委屈]截图没能塞进队列，稍后再试一下喵。',self.pet)
    def poll_music_status(self,force_capsule=False):
        if self._music_polling:
            return
        self._music_polling=True
        def worker():
            playing=False;title='';artist=''
            try:
                info=get_playback_status()
                playing=bool(info.get('playing'))
                title=str(info.get('title') or '').strip()
                artist=str(info.get('artist') or '').strip()
            except Exception:
                logging.debug('Music poll skipped',exc_info=True)
            finally:
                self._capture_signals.music_status.emit(playing,title,artist,bool(force_capsule))
        threading.Thread(target=worker,name='hakimi-music-poll',daemon=True).start()

    def _on_music_status(self,playing,title,artist,force_capsule):
        self._music_polling=False
        self.pet.set_music_state(playing,title,artist)
        key=(title,playing)
        changed=(key!=self._last_music_key)
        self._last_music_key=key
        if (force_capsule or (changed and playing and title)) and self.pet.isVisible() and not self.pet.paused:
            if not self.chat.answers.isVisible():
                self.music_capsule.show_track(self.pet,title or '网易云音乐',artist,playing)

    def on_skin_changed(self,skin):
        self.chat.apply_skin(skin)
        self.music_capsule.apply_skin(skin)
        self.tray.setContextMenu(self.pet.menu())
        if self.chat.answers.isVisible() and self.chat.answers.raw:
            self.chat.preview(self.chat.answers.raw,self.pet)
    def on_persona_changed(self,mode):
        sync_style_rule_file(DATA/'style-rule.txt',mode)
        self.chat.apply_persona(mode)
        self.tray.setContextMenu(self.pet.menu())
    def on_special_mode_changed(self,mode):
        sync_special_mode_file(DATA/'special-mode.txt',mode)
        if mode==DEFAULT_SPECIAL_MODE:
            self.stage.dispatch('clear')
        self.tray.setContextMenu(self.pet.menu())
    def apply(self):
        set_custom_cloudmusic_exe(self.config['cloudmusic_exe'])
        self.bridge.reload_backend()
        self.pet.apply_settings();self.configure_hotkeys()
        self.chat.apply_skin(self.config['bubble_skin'])
        self.chat.apply_persona(self.config['persona_mode'])
        sync_style_rule_file(DATA/'style-rule.txt',self.config['persona_mode'])
        sync_special_mode_file(DATA/'special-mode.txt',self.config['special_mode'])
        self.music_capsule.apply_skin(self.config['bubble_skin'])
        self.sync_auto_screen_timer()
        self.tray.setContextMenu(self.pet.menu())
    def update_ui_state(self):
        self.chat.update_hover(self.pet,blocked=self.settings.isVisible() or self.pet.paused
                               or self.capture_pending or self.screenshot_dialog is not None)
        self.pet.chat_open=(self.chat.isVisible() and ((self.chat.input.hasFocus() and self.chat.isActiveWindow()) or bool(self.chat.input.toPlainText().strip()) or self.bridge.pending is not None)) or self.settings.isVisible()
        if not self.pet.isVisible() or self.pet.paused:
            self.chat.answers.hide()
            self.music_capsule.hide()
    def save(self):
        try:self.pet.persist()
        except OSError:logging.exception('Settings save failed')
    def shutdown(self):
        self.save_timer.stop();self.ui_timer.stop();self.auto_screen_timer.stop();self.music_timer.stop();self.hotkeys.close()
        self.bridge.stop();self.bridge.timer.stop()
        self.stage.close()
        if self.screenshot_dialog:self.screenshot_dialog.close()
        self.music_capsule.close()
        self.chat.messages.clear();self.chat.answers.close();self.chat.close();self.settings.close()
        self.pet.shutdown();self.tray.hide()
        (DATA/'running.json').unlink(missing_ok=True)


def main():
    setup_logging()
    app=QApplication(sys.argv);app.setApplicationName('HakimiCompanion');app.setQuitOnLastWindowClosed(False)
    QPixmapCache.setCacheLimit(2048)
    if sys.platform=='win32':
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('Hakimi.Companion.1')
    probe=QLocalSocket();probe.connectToServer('HakimiCompanion-v1')
    if probe.waitForConnected(250):
        probe.write(b'show');probe.waitForBytesWritten(250);return 0
    server=QLocalServer();server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    if not server.listen('HakimiCompanion-v1'):
        QMessageBox.information(None,'哈基米','桌面上已经有一只哈基米在跑啦。');return 0
    config=Config()
    marker=DATA/'running.json'
    from .config import atomic_json
    atomic_json(marker,dict(pid=os.getpid()))
    try:
        application=Application(app)
    except Exception:
        logging.exception('Hakimi could not start')
        marker.unlink(missing_ok=True)
        return 1
    def activate():
        while server.hasPendingConnections():
            socket=server.nextPendingConnection();application.pet.recover();socket.disconnectFromServer()
    server.newConnection.connect(activate)
    def fatal(kind,error,tb):
        logging.error('Unhandled error',exc_info=(kind,error,tb))
        application.pet.paused=True
    sys.excepthook=fatal
    result=app.exec();server.close();return result
