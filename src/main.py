from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from src.core.app_controller import AppController
from src.system.single_instance import SingleInstanceGuard
from src.system.theme_detector import detect_windows_app_theme
from src.ui.main_window import MainWindow
from src.ui.theme import build_app_qss


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("VEGA")
    app.setOrganizationName("VEGA")
    app.setStyleSheet(build_app_qss(detect_windows_app_theme()))

    guard = SingleInstanceGuard()
    if not guard.acquire():
        return 0

    controller = AppController()
    window = MainWindow(controller)
    guard.activate_requested.connect(window.restore_from_external_launch)
    app.aboutToQuit.connect(window.cleanup_on_quit)
    app.aboutToQuit.connect(guard.release)

    controller.start()

    start_minimized = "--minimized" in sys.argv or bool(controller.settings.get("start_minimized", False))
    if not start_minimized:
        window.show()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
