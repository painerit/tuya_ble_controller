"""System tray icon and context menu."""

from __future__ import annotations

from PySide6.QtCore import Qt, QObject, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap, QBrush
from PySide6.QtWidgets import QMenu, QSystemTrayIcon


def make_icon(color: str = "#17E0C4") -> QIcon:
    """Draw a simple rounded LED glyph so we ship without binary assets."""
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pix)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setBrush(QBrush(QColor(color)))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.drawEllipse(8, 8, 48, 48)
    painter.setBrush(QBrush(QColor("#0F1117")))
    painter.drawEllipse(24, 24, 16, 16)
    painter.end()
    return QIcon(pix)


class Tray(QObject):
    power_on_requested = Signal()
    power_off_requested = Signal()
    preset_requested = Signal(str)
    open_requested = Signal()
    quit_requested = Signal()

    def __init__(self, presets: list[dict], parent=None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(make_icon(), parent)
        self._tray.setToolTip("Tuya BLE Controller")
        self._menu = QMenu()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
        self._presets = presets
        self._power_on = False
        self._rebuild()

    def show(self) -> None:
        self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def set_power_state(self, on: bool) -> None:
        self._power_on = on
        self._rebuild()

    def set_presets(self, presets: list[dict]) -> None:
        self._presets = presets
        self._rebuild()

    def update_status(self, text: str) -> None:
        self._tray.setToolTip(f"Tuya BLE Controller\n{text}")

    def message(self, title: str, text: str, ms: int = 2500) -> None:
        try:
            self._tray.showMessage(title, text, QSystemTrayIcon.MessageIcon.Information, ms)
        except Exception:  # noqa: BLE001
            pass

    def _rebuild(self) -> None:
        self._menu.clear()

        power = QAction("Выкл" if self._power_on else "Вкл", self._menu)
        if self._power_on:
            power.triggered.connect(self.power_off_requested.emit)
        else:
            power.triggered.connect(self.power_on_requested.emit)
        self._menu.addAction(power)

        self._menu.addSeparator()

        presets_menu = self._menu.addMenu("Пресеты")
        for preset in self._presets:
            action = QAction(preset.get("name", "?"), presets_menu)
            action.triggered.connect(
                lambda _checked=False, pid=preset.get("id", ""): self.preset_requested.emit(pid)
            )
            presets_menu.addAction(action)
        if not self._presets:
            empty = presets_menu.addAction("— нет —")
            empty.setEnabled(False)

        self._menu.addSeparator()
        open_action = QAction("Открыть окно", self._menu)
        open_action.triggered.connect(self.open_requested.emit)
        self._menu.addAction(open_action)

        quit_action = QAction("Выход", self._menu)
        quit_action.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(quit_action)

    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.open_requested.emit()
