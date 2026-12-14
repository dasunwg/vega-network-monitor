from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

_SESSION_APP: QApplication | None = None


@pytest.fixture(scope="session", autouse=True)
def qapp() -> QApplication:
    """Keeps a single QApplication alive for the entire pytest session so Qt's event dispatcher stays valid."""
    global _SESSION_APP
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _SESSION_APP = app
    return app
