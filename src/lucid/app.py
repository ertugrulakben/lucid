"""Main QApplication wiring: tray icon, hotkey, overlay, mode router."""

from __future__ import annotations

import logging
import signal
import sys
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal, Slot
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from lucid.agent.state_machine import Mode, ModeRouter
from lucid.capture import ContextSnapshot
from lucid.config.settings import Settings, get_settings
from lucid.hotkey.esc_watch import DoubleEscWatcher
from lucid.hotkey.listener import HotkeyListener
from lucid.i18n import _ as t
from lucid.privacy import apply_retention
from lucid.ui.cursor_halo import CursorHalo
from lucid.ui.overlay import OverlayWindow

log = logging.getLogger("lucid.app")


class AppController(QObject):
    """Wires hotkey → snapshot → overlay → mode router → back to overlay."""

    toggle_overlay = Signal()
    toggle_voice = Signal()

    def __init__(self, settings: Settings) -> None:
        super().__init__()
        self.settings = settings
        self.overlay = OverlayWindow(settings)
        self.router = ModeRouter(settings)
        self._tray: QSystemTrayIcon | None = None
        self._tray_icon: QIcon | None = None
        self._reopen_after_stream = False

        # Reusable cursor flash widget. One instance is enough -- each flash
        # repositions the same window. Constructed lazily in case the user
        # turned the feature off in settings.
        self._halo: CursorHalo | None = None
        if getattr(settings.overlay, "cursor_halo", True):
            self._halo = CursorHalo(
                radius_px=getattr(settings.overlay, "halo_radius_px", 48),
                duration_ms=getattr(settings.overlay, "halo_duration_ms", 450),
            )

        # MCP bridge -- optional. When `settings.mcp.enabled` is True and the
        # `mcp` extra is installed, each configured server is spawned and its
        # tools are registered into the action registry so ExecuteMode can
        # call them just like any built-in action.
        self._mcp_bridge = None
        if getattr(settings.mcp, "enabled", False):
            try:
                from lucid.mcp import MCPBridge

                if MCPBridge is not None:
                    self._mcp_bridge = MCPBridge(settings)
                    self._mcp_bridge.start()
                else:
                    log.warning("MCP enabled but mcp extra not installed; skipping")
            except Exception as exc:
                log.warning("MCP bridge failed to start: %s", exc)

        # Background scheduler — fires saved cron/one-shot tasks while the
        # tray app is up. Optional: if croniter isn't installed we skip
        # silently so headless test environments still boot.
        self._scheduler = None
        try:
            from lucid.scheduler import SchedulerDaemon, ScheduleStore

            store = ScheduleStore(settings.data_dir)
            self._scheduler = SchedulerDaemon(
                store,
                log_dir=settings.data_dir / "schedule_logs",
                on_task_finished=self._notify_scheduled_task,
            )
            self._scheduler.start()
        except Exception as exc:
            log.warning("scheduler daemon disabled: %s", exc)

        self.overlay.submitted.connect(self._on_submitted)
        self.overlay.cancelled.connect(self._on_cancelled)
        self.overlay.new_conversation_requested.connect(self.router.new_conversation)
        self.overlay.stop_requested.connect(self._on_stop)
        self.overlay.run_workflow_requested.connect(self._on_run_workflow)
        self.overlay.run_schedule_requested.connect(self._on_run_schedule)
        self.overlay.open_schedule_file_requested.connect(self._on_open_schedule_file)
        self.overlay.halo_requested.connect(
            self._on_halo_requested, Qt.ConnectionType.QueuedConnection
        )
        self.toggle_overlay.connect(self._on_toggle, Qt.ConnectionType.QueuedConnection)

        self.hotkey = HotkeyListener(settings.hotkey)
        self.hotkey.triggered.connect(self.toggle_overlay.emit)
        self.hotkey.start()

        self.router.stream_chunk.connect(self.overlay.append_result)
        self.router.stream_done.connect(self._on_stream_done)
        self.router.error.connect(self.overlay.show_error)

        # Voice mode. Heard sentences come here first (stop word, open
        # confirmation, Teach recording) before reaching the overlay's normal
        # submit path. Double Esc is watched only while listening.
        self.overlay.voice.utterance.connect(self._on_voice_heard)
        self.overlay.voice.listening_changed.connect(self._on_listening_changed)
        self._esc_watch = DoubleEscWatcher(parent=self)
        self._esc_watch.triggered.connect(self._on_double_esc, Qt.ConnectionType.QueuedConnection)
        self.toggle_voice.connect(self.overlay.toggle_listening, Qt.ConnectionType.QueuedConnection)
        self._voice_hotkey: HotkeyListener | None = None
        voice = settings.voice
        if voice.enabled and voice.mode != "push_to_talk" and voice.toggle_hotkey:
            self._voice_hotkey = HotkeyListener(voice.toggle_hotkey)
            self._voice_hotkey.triggered.connect(self.toggle_voice.emit)
            try:
                self._voice_hotkey.start()
            except (ValueError, OSError) as exc:
                log.warning("voice shortcut not registered (%s)", type(exc).__name__)
                self._voice_hotkey = None

    def set_tray(self, tray: QSystemTrayIcon) -> None:
        self._tray = tray
        self._tray_icon = tray.icon()

    @Slot()
    def _on_toggle(self) -> None:
        # If a Teach recording is in progress, the hotkey stops it.
        if self.router.is_teach_recording():
            log.info("Hotkey pressed during Teach recording → stopping")
            self._set_tray_tooltip()
            self.router.stop_teach()
            return

        if self.overlay.isVisible():
            # Don't hide while a task is running — the user needs to watch.
            if self.router.is_busy():
                self.overlay.raise_()
                self.overlay.activateWindow()
                self.overlay.prompt.setFocus()
                return
            self.overlay.hide()
            return

        self._present_overlay()

    def _present_overlay(self) -> None:
        snapshot = ContextSnapshot.capture(self.settings)
        transcript = self.router.conversation.transcript()
        self.overlay.present(snapshot, transcript)

    @Slot(str, str, list)
    def _on_submitted(self, prompt: str, mode_name: str, attachments: list) -> None:
        mode = Mode(mode_name)
        snapshot = self.overlay.current_snapshot
        # Stash reference images so the ModeRouter forwards them into the
        # first user turn of Execute mode. Answer/Teach ignore them today.
        self.router.pending_attachments = list(attachments or [])
        # If a task is running and the user submits again, stop the old run
        # first and start a fresh dispatch with the new prompt.
        if self.router.is_busy():
            log.info("New prompt submitted while busy → cancelling prior run")
            self.router.cancel()
        if mode is Mode.TEACH:
            # Teach needs the user's mouse/keyboard free — get out of the way.
            self.overlay.hide()
            self._reopen_after_stream = True
            self._set_tray_tooltip(recording=True)
        elif mode is Mode.EXECUTE:
            # Keep the overlay visible but dock it to the corner so the user can
            # watch progress. Claude is instructed to ignore the dock.
            self.overlay.setProperty("keep_open", True)
            self.overlay.dock_to_corner()
            self.overlay.set_running(True)
            self._reopen_after_stream = False
            self._set_tray_tooltip(executing=True)
        else:
            self._reopen_after_stream = False
        self.router.dispatch(prompt, mode, snapshot)

    @Slot()
    def _on_stop(self) -> None:
        self._stop_run("button")

    def _stop_run(self, source: str) -> None:
        """Stop the running task. ``source`` is "button", "esc" or "voice"."""
        log.info("Stop (%s)", source)
        was_execute = self.router.is_busy() and self.router.active_mode is Mode.EXECUTE
        self.router.cancel()
        self.overlay.set_running(False)
        self.overlay.setProperty("keep_open", False)
        self._set_tray_tooltip()
        # Safety net: if Lucid was typing into the user's document, undo the
        # last edit so no half-written text is left behind. Opt-in via the
        # top-level settings.auto_undo_on_stop. A spoken stop never undoes:
        # room audio must not edit the user's document.
        if not (self.settings.auto_undo_on_stop and was_execute and source != "voice"):
            return
        import os

        pid = _foreground_pid()
        if pid is None or pid == os.getpid():
            # Ctrl+Z would land in Lucid's own window (or nowhere known).
            log.info("auto_undo_on_stop: skipped, no other app's window in front")
            self.overlay.append_result(
                "\n[auto-undo] skipped: no other app's window was in front.\n"
            )
            return
        try:
            import pyautogui

            pyautogui.hotkey("ctrl", "z")
            log.info("auto_undo_on_stop: sent Ctrl+Z to active window")
            self.overlay.append_result("\n[auto-undo] Ctrl+Z sent to the active window.\n")
        except Exception as exc:
            log.warning("auto_undo_on_stop failed: %s", exc)

    @Slot(str)
    def _on_stream_done(self, mode_name: str) -> None:
        self.overlay.mark_done()
        self.overlay.set_running(False)
        self._set_tray_tooltip()
        if mode_name == Mode.EXECUTE.value:
            # Stay docked + open so the user can chain follow-up steps without
            # re-pressing the hotkey. Esc or hotkey will close it.
            self.overlay.setProperty("keep_open", True)
        else:
            self.overlay.setProperty("keep_open", False)
        if self._reopen_after_stream:
            self._reopen_after_stream = False
            self._present_overlay()

    @Slot()
    def _on_cancelled(self) -> None:
        self.router.cancel()

    # ---------- voice mode ----------

    @Slot(str, str)
    def _on_voice_heard(self, text: str, language: str) -> None:
        """Route one heard sentence. Order matters; see docs/voice.md."""
        from lucid.ui.confirm_modal import get_broker
        from lucid.voice import intents

        if self.router.is_teach_recording():
            # The user is demonstrating with mouse and keyboard; speech would
            # only end up in the recording.
            log.info("voice: sentence dropped during Teach recording")
            return
        broker = get_broker()
        if broker is not None and broker.has_open_dialog():
            # A confirmation is waiting. By default it can only be refused by
            # voice: room audio must never say "yes" for the user.
            if intents.is_deny(text):
                broker.answer_open_dialog(allow=False)
                log.info("voice: confirmation denied by voice")
                if intents.is_stop(text) and self.router.is_busy():
                    self._stop_run("voice")
            elif self.overlay.voice.confirm_by_voice and intents.is_confirm(text):
                broker.answer_open_dialog(allow=True)
                log.info("voice: confirmation allowed once by voice")
            else:
                log.info("voice: sentence dropped while a confirmation is open")
            return
        if intents.is_stop(text):
            self.overlay.note_spoken_command(text)
            self.overlay.voice.stop_speaking()
            if self.router.is_busy():
                self._stop_run("voice")
            return
        if not self.overlay.isVisible():
            self._present_overlay()
        self.overlay.submit_spoken(text)

    @Slot(bool)
    def _on_listening_changed(self, on: bool) -> None:
        try:
            if on:
                self._esc_watch.start()
            else:
                self._esc_watch.stop()
        except (ImportError, OSError, ValueError) as exc:
            log.warning("double-Esc watch unavailable (%s)", type(exc).__name__)
        if self._tray is not None and self._tray_icon is not None:
            self._tray.setIcon(_listening_icon(self._tray_icon) if on else self._tray_icon)
        self._set_tray_tooltip(executing=self.router.is_busy())

    @Slot()
    def _on_double_esc(self) -> None:
        """Two Esc presses within a second: stop listening and the running task."""
        log.info("double Esc: voice off and task stopped")
        self.overlay.voice.stop_listening("voice-esc-off")
        if self.router.is_busy():
            self._stop_run("esc")

    @Slot(str)
    def _on_run_workflow(self, slug: str) -> None:
        """Overlay toolbar asked us to replay a saved workflow headlessly."""
        import subprocess
        import sys as _sys

        cmd = [_sys.executable, "-m", "lucid", "run", slug, "--timeout", "300"]
        try:
            subprocess.Popen(cmd, creationflags=_detach_flags())
            self.overlay.append_result(f"\n[workflow] running {slug}…\n")
        except OSError as exc:
            self.overlay.show_error(f"workflow launch failed: {exc}")

    @Slot(str)
    def _on_run_schedule(self, slug: str) -> None:
        """Overlay toolbar asked us to fire a scheduled task immediately."""
        if self._scheduler is None:
            self.overlay.show_error("scheduler daemon not running")
            return
        store = self._scheduler.store
        task = store.get(slug)
        if task is None:
            self.overlay.show_error(f"scheduled task not found: {slug}")
            return
        import subprocess

        from lucid.scheduler.daemon import _build_exec_command

        cmd = _build_exec_command(task)
        try:
            subprocess.Popen(cmd, creationflags=_detach_flags())
            self.overlay.append_result(f"\n[schedule] {slug} triggered…\n")
        except OSError as exc:
            self.overlay.show_error(f"schedule launch failed: {exc}")

    @Slot(str, int, int)
    def _on_halo_requested(self, action_name: str, screen_x: int, screen_y: int) -> None:
        """Forward a stream `[halo]` event to the reusable Cursor Halo widget."""
        if self._halo is None:
            return
        try:
            self._halo.flash(action_name, screen_x, screen_y)
        except Exception as exc:
            log.debug("cursor halo flash failed: %s", exc)

    @Slot()
    def _on_open_schedule_file(self) -> None:
        """Open data/scheduled_tasks.json in the OS default editor."""
        import os

        from lucid.scheduler.store import SCHEDULE_FILE

        path = self.settings.data_dir / SCHEDULE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        if not path.exists():
            path.write_text('{"tasks": []}', encoding="utf-8")
        try:
            if sys.platform == "win32":
                os.startfile(str(path))
            else:
                import subprocess

                subprocess.Popen(["xdg-open", str(path)])
        except Exception as exc:
            self.overlay.show_error(f"could not open file: {exc}")

    @Slot(object)
    def reload_settings(self, new_settings: Settings) -> None:
        """Settings dialog saved — refresh live overlay + log a restart note.

        Backend/provider swaps can't be hot-swapped cleanly (the router
        holds an active LLM client), so we show a small notice: user
        needs to quit the tray for provider/model changes.
        """
        old_backend = self.settings.backend.mode
        self.settings = new_settings
        # Hot-swappable: overlay appearance
        self.overlay.apply_settings(new_settings)
        # Cursor halo: re-spin the singleton so radius/duration changes apply
        # immediately, and honour the on/off toggle without a restart.
        want_halo = getattr(new_settings.overlay, "cursor_halo", True)
        if want_halo and self._halo is None:
            self._halo = CursorHalo(
                radius_px=getattr(new_settings.overlay, "halo_radius_px", 48),
                duration_ms=getattr(new_settings.overlay, "halo_duration_ms", 450),
            )
        elif want_halo and self._halo is not None:
            self._halo.configure(
                radius_px=getattr(new_settings.overlay, "halo_radius_px", 48),
                duration_ms=getattr(new_settings.overlay, "halo_duration_ms", 450),
            )
        elif not want_halo and self._halo is not None:
            self._halo.hide()
            self._halo.deleteLater()
            self._halo = None
        if new_settings.backend.mode != old_backend and self._tray is not None:
            try:
                from PySide6.QtWidgets import QSystemTrayIcon as _T

                self._tray.showMessage(
                    t("tray-settings-saved-title"),
                    t("tray-settings-saved-body"),
                    _T.MessageIcon.Information,
                    5000,
                )
            except Exception:
                pass

    def _notify_scheduled_task(self, slug: str, exit_code: int, log_path) -> None:
        """Scheduler callback — Windows toast when a task finishes.

        We notify on any non-zero exit (typical: 124 = timeout, 1 = error,
        137 = killed) AND on exit-0 to confirm success for user feedback.
        Signals are Qt-thread-safe via QSystemTrayIcon.showMessage.
        """
        if self._tray is None:
            return
        try:
            from PySide6.QtWidgets import QSystemTrayIcon as _Tray

            if exit_code == 0:
                title = f"✓ Lucid: {slug}"
                body = f"Scheduled task completed (log: {log_path.name})"
                icon = _Tray.MessageIcon.Information
            elif exit_code == 124:
                title = f"⏱ Lucid: {slug} timed out"
                body = f"Resilient budget exhausted (log: {log_path.name})"
                icon = _Tray.MessageIcon.Warning
            else:
                title = f"✗ Lucid: {slug} failed"
                body = f"Exit code {exit_code} (log: {log_path.name})"
                icon = _Tray.MessageIcon.Critical
            self._tray.showMessage(title, body, icon, 5000)
        except Exception as exc:
            log.warning("tray notification failed: %s", exc)

    def _set_tray_tooltip(self, recording: bool = False, executing: bool = False) -> None:
        if self._tray is None:
            return
        if recording:
            tip = t("tray-tooltip-recording", hotkey=self.settings.hotkey)
        elif executing:
            tip = t("tray-tooltip-executing", hotkey=self.settings.safety.kill_switch_hotkey)
        else:
            tip = t("tray-tooltip-base", hotkey=self.settings.hotkey)
        if self.overlay.voice.listening:
            tip += "\n" + t("tray-tooltip-listening", shortcut=self.settings.voice.toggle_hotkey)
        self._tray.setToolTip(tip)

    def shutdown(self) -> None:
        self.hotkey.stop()
        if self._voice_hotkey is not None:
            self._voice_hotkey.stop()
        self.overlay.voice.stop_listening()
        self._esc_watch.stop()
        self.router.cancel()
        if self._scheduler is not None:
            try:
                self._scheduler.stop(timeout=3.0)
            except Exception:
                pass
        if self._halo is not None:
            try:
                self._halo.hide()
                self._halo.deleteLater()
            except Exception:
                pass
            self._halo = None
        # Make sure the Playwright runtime is gone before the QApplication
        # quits -- otherwise the Chromium subprocess can outlive the tray.
        try:
            from lucid.actions.browser.runtime import BrowserRuntime

            BrowserRuntime.reset()
        except Exception:
            pass
        # Tear down the MCP supervisor (its background loop + every spawned
        # server subprocess) the same way.
        if self._mcp_bridge is not None:
            try:
                self._mcp_bridge.stop()
            except Exception as exc:
                log.debug("MCP bridge stop failed: %s", exc)
            self._mcp_bridge = None


def _listening_icon(base: QIcon) -> QIcon:
    """The tray icon with a red dot: visible sign that the microphone is on."""
    size = 32
    pixmap = base.pixmap(size, size) if not base.isNull() else QPixmap(size, size)
    if base.isNull():
        pixmap.fill(QColor(0, 0, 0, 0))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(QColor(255, 255, 255))
    painter.setBrush(QColor(220, 38, 38))
    painter.drawEllipse(size - 15, size - 15, 13, 13)
    painter.end()
    return QIcon(pixmap)


def _foreground_pid() -> int | None:
    """Process id that owns the foreground window; None when it cannot be told."""
    if sys.platform != "win32":
        return None
    try:
        import win32gui  # type: ignore[import-not-found]
        import win32process  # type: ignore[import-not-found]

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return None
        _thread, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid)
    except Exception as exc:
        log.warning("auto_undo_on_stop: foreground window unknown (%s)", type(exc).__name__)
        return None


def _detach_flags() -> int:
    """Windows DETACHED_PROCESS flags so spawned subprocesses outlive the tray."""
    if sys.platform != "win32":
        return 0
    import subprocess

    return getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(
        subprocess, "DETACHED_PROCESS", 0
    )


def _install_tray(app: QApplication, controller: AppController) -> QSystemTrayIcon:
    icon_path = Path(__file__).parent.parent.parent / "assets" / "icon.ico"
    icon = QIcon(str(icon_path)) if icon_path.exists() else QIcon()
    tray = QSystemTrayIcon(icon, app)
    tray.setToolTip(t("tray-tooltip-base", hotkey=controller.settings.hotkey))

    menu = QMenu()
    act_open = QAction(t("tray-open"), menu)
    act_open.triggered.connect(controller.toggle_overlay.emit)
    menu.addAction(act_open)

    act_new = QAction(t("tray-new-conversation"), menu)
    act_new.triggered.connect(controller.router.new_conversation)
    menu.addAction(act_new)

    # Dynamic submenu — rebuilt on every hover so newly-recorded workflows
    # appear without a tray restart.
    workflows_menu = QMenu(t("tray-saved-workflows"), menu)
    menu.addMenu(workflows_menu)

    def _refresh_workflows() -> None:
        workflows_menu.clear()
        try:
            from lucid.recorder.registry import WorkflowRegistry

            entries = WorkflowRegistry(controller.settings.workflows_dir).list_all()
        except Exception:
            entries = []
        if not entries:
            stub = workflows_menu.addAction(t("tray-no-workflows"))
            stub.setEnabled(False)
            return
        for entry in entries:
            label = entry.name or entry.slug
            action = workflows_menu.addAction(label)
            action.triggered.connect(lambda _=False, s=entry.slug: controller._on_run_workflow(s))

    workflows_menu.aboutToShow.connect(_refresh_workflows)

    schedules_menu = QMenu(t("tray-scheduled-tasks"), menu)
    menu.addMenu(schedules_menu)

    def _refresh_schedules() -> None:
        schedules_menu.clear()
        try:
            from lucid.scheduler import ScheduleStore

            tasks = ScheduleStore(controller.settings.data_dir).list_all()
        except Exception:
            tasks = []
        if not tasks:
            stub = schedules_menu.addAction(t("tray-no-schedules"))
            stub.setEnabled(False)
        else:
            from datetime import datetime

            for task in tasks:
                when = task.cron or task.run_at or "(manual)"
                nxt = (
                    datetime.fromtimestamp(task.next_run_at).strftime("%d %b %H:%M")
                    if task.next_run_at
                    else "-"
                )
                tag = "✓" if task.enabled else "✗"
                action = schedules_menu.addAction(f"{tag} {task.slug}  ·  {when}  ·  {nxt}")
                action.triggered.connect(
                    lambda _=False, s=task.slug: controller._on_run_schedule(s)
                )
        schedules_menu.addSeparator()
        open_file = schedules_menu.addAction(t("menu-open-schedule-file"))
        open_file.triggered.connect(controller._on_open_schedule_file)

    schedules_menu.aboutToShow.connect(_refresh_schedules)

    def _open_settings_dialog() -> None:
        from lucid.ui.settings_dialog import SettingsDialog

        dlg = SettingsDialog(controller.settings)
        dlg.settings_saved.connect(controller.reload_settings)
        dlg.exec()

    act_settings = QAction(t("tray-settings"), menu)
    act_settings.triggered.connect(_open_settings_dialog)
    menu.addAction(act_settings)

    act_settings_file = QAction(t("tray-open-settings-file"), menu)
    act_settings_file.triggered.connect(
        lambda: QMessageBox.information(None, "Lucid", str(controller.settings.config_path))
    )
    menu.addAction(act_settings_file)

    menu.addSeparator()
    act_quit = QAction(t("tray-quit"), menu)
    act_quit.triggered.connect(app.quit)
    menu.addAction(act_quit)

    tray.setContextMenu(menu)
    tray.activated.connect(
        lambda reason: (
            controller.toggle_overlay.emit()
            if reason == QSystemTrayIcon.ActivationReason.Trigger
            else None
        )
    )
    tray.show()
    controller.set_tray(tray)
    return tray


def _setup_logging(settings: Settings) -> None:
    settings.log_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler(settings.log_dir / "lucid.log", encoding="utf-8"),
            logging.StreamHandler(sys.stdout),
        ],
    )


def _notify_persist(tray: QSystemTrayIcon, settings: Settings) -> bool:
    """Tell the user once per start that every captured screen is being kept.

    0.6.2 turned ``screenshot.persist`` off by default, but Lucid writes the
    full settings on first start, so an install from an earlier version still
    says ``true``. A notice leaves the user's settings file untouched. The
    warning always goes to the log; returns whether the tray showed it.
    """
    if not settings.screenshot.persist:
        return False
    log.warning(
        "screenshot.persist is on: every captured screen is kept in %s", settings.screenshot_dir
    )
    if not tray.supportsMessages():
        return False
    tray.showMessage(
        t("tray-persist-on-title"),
        t("tray-persist-on-body", hours=max(0, settings.screenshot.retention_hours)),
        QSystemTrayIcon.MessageIcon.Information,
        10000,
    )
    return True


def run_app() -> int:
    settings = get_settings()
    _setup_logging(settings)
    log.info("Lucid starting, hotkey=%s", settings.hotkey)
    try:
        removed = apply_retention(settings)
        if any(removed.values()):
            log.info("retention: removed %s", removed)
    except Exception as exc:  # housekeeping never blocks start-up
        log.debug("retention pass failed: %s", exc)

    app = QApplication(sys.argv)
    app.setApplicationName("Lucid")
    app.setQuitOnLastWindowClosed(False)

    controller = AppController(settings)
    tray = _install_tray(app, controller)
    _notify_persist(tray, settings)

    signal.signal(signal.SIGINT, lambda *_: app.quit())

    try:
        return app.exec()
    finally:
        controller.shutdown()
