"""Application entry point."""

from __future__ import annotations

import sys

from PyQt6.QtWidgets import QApplication

from .gui import MainWindow, app_icon


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Plasma ASUS Monitor Support")
    app.setApplicationDisplayName("Plasma ASUS Monitor Support")
    # app_id for Wayland: matches plasma-asus-monitor-support.desktop so the
    # compositor shows the monitor icon in the task switcher / panel.
    app.setDesktopFileName("plasma-asus-monitor-support")
    app.setWindowIcon(app_icon())
    # keep running when the last window is hidden to the tray
    app.setQuitOnLastWindowClosed(False)
    window = MainWindow()
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
