"""Application bootstrap: logging, single instance, tray, hotkey, startup."""

from __future__ import annotations

import logging
import sys
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QInputDialog, QSystemTrayIcon

from snaptext.config import Settings
from snaptext.core.capture import CaptureService, ensure_dpi_awareness
from snaptext.logging_setup import setup_logging
from snaptext.services import startup as startup_service
from snaptext.services.capture_flow import CaptureFlow
from snaptext.services.hotkey import HotkeyError, HotkeyService
from snaptext.services.hotkey_spec import register_with_prompt
from snaptext.services.pipeline import ExtractionResult, PipelineService
from snaptext.services.settings import SettingsService
from snaptext.ui.tray import TrayIcon

logger = logging.getLogger(__name__)

PromptFn = Callable[[str], str | None]


class AppController(QObject):
    """Wires tray, hotkey, settings, and startup behavior for the running app."""

    capture_requested = Signal()
    open_requested = Signal()
    settings_requested = Signal()
    hotkey_triggered = Signal()

    def __init__(
        self,
        app: QApplication,
        tray: TrayIcon,
        settings_service: SettingsService,
        hotkey_service: HotkeyService,
        *,
        prompt_hotkey: PromptFn | None = None,
        startup_module: Any = startup_service,
        capture_flow: CaptureFlow | None = None,
        pipeline: PipelineService | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        super().__init__(tray)
        self._app = app
        self._tray = tray
        self._settings_service = settings_service
        self._hotkey = hotkey_service
        self._prompt_hotkey = prompt_hotkey or self._prompt_for_hotkey
        self._startup = startup_module
        self._startup_error: str | None = None
        self._capture_flow = capture_flow
        self._pipeline = pipeline
        self._clock = clock
        self._shutdown = False

        tray.capture_requested.connect(self._on_capture_requested)
        tray.open_requested.connect(self._on_open_requested)
        tray.settings_requested.connect(self._on_settings_requested)
        hotkey_service.triggered.connect(self._on_hotkey_triggered)
        if capture_flow is not None:
            capture_flow.error.connect(self._on_flow_error)
            if pipeline is not None:
                capture_flow.selection_made.connect(self._on_selection_made)
        if pipeline is not None:
            pipeline.busy_changed.connect(tray.set_busy)
            pipeline.succeeded.connect(self._on_extraction_succeeded)
            pipeline.empty.connect(self._on_extraction_empty)
            pipeline.failed.connect(self._on_pipeline_failed)

    @property
    def settings_service(self) -> SettingsService:
        return self._settings_service

    @property
    def settings(self) -> Settings:
        return self._settings_service.settings

    @property
    def hotkey(self) -> HotkeyService:
        return self._hotkey

    @property
    def tray(self) -> TrayIcon:
        return self._tray

    @property
    def capture_flow(self) -> CaptureFlow | None:
        return self._capture_flow

    @property
    def pipeline(self) -> PipelineService | None:
        return self._pipeline

    @property
    def startup_error(self) -> str | None:
        return self._startup_error

    def start(self) -> None:
        """Reconcile the startup registry entry and register the hotkey."""
        self._reconcile_startup(self.settings.launch_at_startup)
        spec = self.settings.hotkey
        resolved = self._apply_hotkey(spec)
        if resolved is not None and resolved != spec:
            self._settings_service.update(replace(self.settings, hotkey=resolved))
            logger.info("replaced conflicting hotkey %r with %r", spec, resolved)

    def apply_settings(self, new_settings: Settings) -> Settings:
        """Persist and apply settings live, re-registering the hotkey if needed.

        Returns the effective settings (they may differ from ``new_settings`` if
        a conflicting hotkey was replaced through the prompt or registration
        was cancelled and the previous hotkey kept).
        """
        current = self.settings
        effective = new_settings
        if effective.hotkey != current.hotkey or effective.hotkey != self._hotkey.hotkey:
            resolved = self._apply_hotkey(effective.hotkey)
            effective = replace(
                effective,
                hotkey=resolved if resolved is not None else current.hotkey,
            )
        if effective.launch_at_startup != current.launch_at_startup:
            self._reconcile_startup(effective.launch_at_startup)
        self._settings_service.update(effective)
        return self.settings

    def shutdown(self) -> None:
        """Unregister the global hotkey and release native hooks (idempotent)."""
        if self._shutdown:
            return
        self._shutdown = True
        if self._capture_flow is not None:
            self._capture_flow.cancel()
        if self._pipeline is not None:
            self._pipeline.close()
        self._hotkey.close()

    def _apply_hotkey(self, spec: str) -> str | None:
        try:
            resolved = register_with_prompt(self._hotkey, spec, self._prompt_hotkey)
        except HotkeyError as exc:
            logger.error("could not register hotkey %r: %s", spec, exc)
            self._notify(f"Could not register hotkey {spec}: {exc}")
            return None
        if resolved is None:
            logger.warning("hotkey %r was not registered", spec)
            self._notify(f"No global hotkey is active ({spec}). Choose a new one in Settings.")
            return None
        logger.info("registered global hotkey %r", resolved)
        return resolved

    def _reconcile_startup(self, enabled: bool) -> None:
        self._startup_error = None
        try:
            changed = self._startup.reconcile(enabled)
        except Exception as exc:  # registry/OS failures must not crash startup
            self._startup_error = str(exc)
            logger.warning("startup reconciliation failed: %s", exc)
            self._notify(f"Could not update launch-at-startup: {exc}")
            return
        if changed:
            logger.info("launch-at-startup %s", "enabled" if enabled else "disabled")

    def _notify(
        self,
        message: str,
        icon: QSystemTrayIcon.MessageIcon = QSystemTrayIcon.MessageIcon.Information,
    ) -> None:
        if self.settings.notifications:
            self._tray.showMessage("SnapText", message, icon, 5000)

    def _on_flow_error(self, message: str) -> None:
        self._notify(message, QSystemTrayIcon.MessageIcon.Warning)

    def _on_selection_made(self, selection: Any) -> None:
        if self._pipeline is None:
            return
        if not self._pipeline.submit(selection, self.settings):
            logger.warning("extraction was not queued")

    def _on_pipeline_failed(self, message: str) -> None:
        self._notify(message, QSystemTrayIcon.MessageIcon.Warning)

    def _on_extraction_empty(self, _result: ExtractionResult) -> None:
        logger.info("extraction produced no text; clipboard unchanged")
        self._notify(
            "No text recognized in the selection — clipboard unchanged.",
            QSystemTrayIcon.MessageIcon.Warning,
        )

    def _on_extraction_succeeded(self, result: ExtractionResult) -> None:
        count = len(result.text)
        self._notify(f"Copied {count} character{'s' if count != 1 else ''} to the clipboard.")

    def _prompt_for_hotkey(self, message: str) -> str | None:
        text, ok = QInputDialog.getText(None, "SnapText — Hotkey", message)
        return text if ok and text.strip() else None

    def _on_capture_requested(self) -> None:
        logger.info("capture requested from tray")
        self.capture_requested.emit()
        if self._capture_flow is not None:
            self._capture_flow.start()

    def _on_open_requested(self) -> None:
        logger.info("open requested from tray")
        self.open_requested.emit()

    def _on_settings_requested(self) -> None:
        logger.info("settings requested from tray")
        self.settings_requested.emit()

    def _on_hotkey_triggered(self) -> None:
        hotkey_at = self._clock()
        logger.info("global hotkey triggered")
        self.hotkey_triggered.emit()
        if self._capture_flow is not None:
            self._capture_flow.start(hotkey_at=hotkey_at)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv if argv is None else argv)
    setup_logging()
    ensure_dpi_awareness()

    from snaptext.single_instance import SingleInstanceGuard

    app = QApplication.instance() or QApplication(args)
    app.setApplicationName("SnapText")
    app.setOrganizationName("SnapText")
    app.setQuitOnLastWindowClosed(False)

    guard = SingleInstanceGuard()
    if not guard.try_start():
        logger.info("another SnapText instance is already running")
        return 0

    settings_service = SettingsService()
    hotkey_service = HotkeyService()
    capture_flow = CaptureFlow(CaptureService())
    pipeline = PipelineService()
    tray = TrayIcon(app)
    controller = AppController(
        app,
        tray,
        settings_service,
        hotkey_service,
        capture_flow=capture_flow,
        pipeline=pipeline,
    )
    tray.show()
    guard.activated.connect(
        lambda: tray.showMessage("SnapText", "SnapText is already running in the system tray.")
    )

    try:
        logger.info("SnapText started")
        controller.start()
        return app.exec()
    finally:
        logger.info("SnapText exiting")
        controller.shutdown()
        tray.hide()
        guard.close()


if __name__ == "__main__":
    raise SystemExit(main())
