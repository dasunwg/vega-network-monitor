from __future__ import annotations

import sys

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from src.core.app_controller import AppController, load_installed_version
from src.storage.settings_manager import SettingsManager
from src.system.single_instance import SingleInstanceGuard
from src.system.theme_detector import detect_windows_app_theme
from src.ui.main_window import MainWindow
from src.ui.splash import VegaSplashScreen
from src.ui.theme import build_app_qss


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("VEGA")
    app.setOrganizationName("VEGA")

    theme = detect_windows_app_theme()
    app.setStyleSheet(build_app_qss(theme))

    guard = SingleInstanceGuard()
    if not guard.acquire():
        return 0

    cli_minimized = "--minimized" in sys.argv
    pre_settings = SettingsManager()
    start_minimized = cli_minimized or bool(pre_settings.get("start_minimized", False))

    splash: VegaSplashScreen | None = None
    if not start_minimized:
        splash = VegaSplashScreen(version=load_installed_version(), theme=theme)
        splash.show()
        splash.set_stage("Loading settings and database...")
        app.processEvents()

    controller = AppController()

    if splash is not None:
        splash.set_stage("Starting network monitoring engine...")
        app.processEvents()

    controller.start(check_updates=False)

    if splash is not None:
        splash.set_stage("Preparing interface...")
        app.processEvents()

    window = MainWindow(controller)
    guard.activate_requested.connect(window.restore_from_external_launch)
    app.aboutToQuit.connect(window.cleanup_on_quit)
    app.aboutToQuit.connect(guard.release)

    if not start_minimized:
        if splash is not None:
            splash.set_stage("Ready")
            app.processEvents()
        window.show()
        if splash is not None:
            splash.close()
            splash.deleteLater()

    if controller.settings.get("auto_check_updates", True):
        QTimer.singleShot(1500, controller.update_manager.check_for_updates)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
