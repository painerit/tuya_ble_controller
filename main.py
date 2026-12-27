"""Entry point for the Tuya BLE Controller desktop app.

Usage:
    python main.py               # normal window
    python main.py --minimized   # start hidden in the tray
    python main.py --autostart   # autostart: tray + BT-stack warmup delay
"""

from __future__ import annotations

import argparse
import logging
import os
import sys

# Make ``src`` importable when launched directly / by pythonw.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtNetwork import QLocalServer, QLocalSocket  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from src.config import PROJECT_ROOT, AppState, DeviceConfig  # noqa: E402
from src.presets_manager import PresetManager  # noqa: E402
from src.protocol.reconnect import STARTUP_WARMUP  # noqa: E402
from src.ui.main_window import MainWindow  # noqa: E402

# Name of the single-instance IPC endpoint.
INSTANCE_KEY = "TuyaBLEController"


def _acquire_single_instance() -> QLocalServer | None:
    """Return a QLocalServer if we are the first instance, else None.

    A second instance (e.g. the autostart copy plus a manual launch) would open
    a second BLE scan and fight the connected one over the adapter, which shows
    up as ambilight lag. So we allow only one.
    """
    socket = QLocalSocket()
    socket.connectToServer(INSTANCE_KEY)
    if socket.waitForConnected(300):
        socket.write(b"show")
        socket.flush()
        socket.waitForBytesWritten(300)
        socket.disconnectFromServer()
        return None
    QLocalServer.removeServer(INSTANCE_KEY)  # clear a stale endpoint
    server = QLocalServer()
    server.listen(INSTANCE_KEY)
    return server


def parse_args(argv):
    parser = argparse.ArgumentParser(description="Tuya BLE Controller")
    parser.add_argument("--minimized", action="store_true",
                        help="Start hidden in the system tray")
    parser.add_argument("--autostart", action="store_true",
                        help="Autostart mode: tray + delay first BLE scan "
                             "so the Windows Bluetooth stack is ready")
    return parser.parse_args(argv)


def _setup_logging() -> None:
    """Log to a file next to the app (works for the windowed .exe too)."""
    log_dir = os.path.join(PROJECT_ROOT, "config")
    try:
        os.makedirs(log_dir, exist_ok=True)
    except OSError:
        log_dir = PROJECT_ROOT
    handlers: list[logging.Handler] = [
        logging.FileHandler(os.path.join(log_dir, "app.log"), encoding="utf-8"),
    ]
    if not getattr(sys, "frozen", False):
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        handlers=handlers,
    )

    def _excepthook(exc_type, exc, tb):
        logging.getLogger("app").error("uncaught exception",
                                       exc_info=(exc_type, exc, tb))
    sys.excepthook = _excepthook


def main(argv=None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    _setup_logging()

    app = QApplication(sys.argv)
    app.setApplicationName("Tuya BLE Controller")
    app.setQuitOnLastWindowClosed(False)

    device_config = DeviceConfig.load()
    state = AppState.load()
    preset_manager = PresetManager()
    preset_manager.load()

    startup_delay = STARTUP_WARMUP if args.autostart else 0.0
    minimized = args.minimized or args.autostart

    # Only one instance may run: a second one would scan for BLE while the
    # first holds the link, which degrades ambilight.
    server = _acquire_single_instance()
    if server is None:
        logging.getLogger("app").info("another instance is already running; exiting")
        return 0

    window = MainWindow(device_config, state, preset_manager, startup_delay=startup_delay)

    def _on_second_instance() -> None:
        conn = server.nextPendingConnection()
        if conn is not None:
            conn.disconnected.connect(conn.deleteLater)
        window.showNormal()
        window.raise_()
        window.activateWindow()

    server.newConnection.connect(_on_second_instance)

    missing = device_config.validate()
    logger = logging.getLogger("app")
    logger.info("app dir: %s", PROJECT_ROOT)
    if missing:
        env_path = os.path.join(PROJECT_ROOT, ".env")
        logger.warning("missing .env keys %s; expected file: %s", missing, env_path)
        text = (
            "Не заданы параметры в .env: " + ", ".join(missing) +
            "\n\nСоздайте файл .env рядом с приложением:\n" + env_path +
            "\n\n(скопируйте .env.example и заполните своими данными)"
        )
        if not minimized:
            QMessageBox.warning(window, "Tuya BLE Controller", text)
        else:
            window.tray.message("Tuya BLE Controller", text, 8000)

    if not minimized:
        screen = app.primaryScreen().availableGeometry()
        geo = window.frameGeometry()
        geo.moveCenter(screen.center())
        window.move(geo.topLeft())
        window.show()
    else:
        note = "Запущено свёрнутым в трей"
        if args.autostart:
            note += f" (прогрев BT {int(startup_delay)}с)"
        window.tray.message("Tuya BLE Controller", note, 2500)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
