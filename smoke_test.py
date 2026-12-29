"""Headless smoke test: builds the MainWindow offscreen, toggles theme, exits."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

import main

app = QApplication(sys.argv)
window = main.MainWindow()
window.show()
window._toggle_theme()
window._toggle_theme()
QTimer.singleShot(800, app.quit)
code = app.exec()
print("smoke ok, pages:", window.stack.count(), "| theme:", window.settings.get("theme"))
raise SystemExit(code)
