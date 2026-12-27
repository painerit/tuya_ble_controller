"""Reusable widgets: live lamp preview, preset cards, labeled sliders, swatches."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPaintEvent, QBrush
from PySide6.QtWidgets import (
    QColorDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)


def _qcolor(rgb) -> QColor:
    return QColor(int(rgb[0]), int(rgb[1]), int(rgb[2]))


class LivePreview(QWidget):
    """Small lamp preview showing one colour or a top/bottom gradient."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(34)
        self.setMinimumWidth(150)
        self._top = (255, 160, 60)
        self._bottom = (255, 90, 40)
        self._gradient = True

    def set_colors(self, top, bottom, gradient: bool = True) -> None:
        self._top = tuple(int(v) for v in top[:3])
        self._bottom = tuple(int(v) for v in bottom[:3])
        self._gradient = gradient
        self.update()

    def set_single(self, rgb) -> None:
        self.set_colors(rgb, rgb, gradient=False)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect().adjusted(0, 0, -1, -1)
        if self._gradient:
            grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            grad.setColorAt(0.0, _qcolor(self._top))
            grad.setColorAt(1.0, _qcolor(self._bottom))
            painter.setBrush(QBrush(grad))
        else:
            painter.setBrush(_qcolor(self._top))
        painter.setPen(QColor(38, 43, 56))
        painter.drawRoundedRect(rect, 8, 8)


class PresetStripe(QWidget):
    """Coloured stripe used on a preset card."""

    def __init__(self, colors, parent=None) -> None:
        super().__init__(parent)
        self.colors = [tuple(int(c) for c in col[:3]) for col in colors] or [(80, 80, 80)]
        self.setFixedWidth(10)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        grad = QLinearGradient(0, rect.top(), 0, rect.bottom())
        n = len(self.colors)
        for i, col in enumerate(self.colors):
            grad.setColorAt(i / max(1, n - 1), _qcolor(col))
        painter.setBrush(QBrush(grad))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawRoundedRect(rect, 4, 4)


class PresetCard(QFrame):
    clicked = Signal(dict)
    delete_requested = Signal(str)

    def __init__(self, preset: dict, colors, parent=None) -> None:
        super().__init__(parent)
        self.preset = preset
        self.setObjectName("Card")
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(8)

        lay.addWidget(PresetStripe(colors, self))

        text = QVBoxLayout()
        text.setSpacing(0)
        name = QLabel(preset.get("name", "?"))
        name.setObjectName("Title")
        cat = QLabel(preset.get("category", ""))
        cat.setObjectName("Muted")
        text.addWidget(name)
        text.addWidget(cat)
        lay.addLayout(text, 1)

        if not preset.get("builtin", True):
            btn = QPushButton("×")
            btn.setObjectName("Icon")
            btn.setFixedSize(22, 22)
            btn.setToolTip("Удалить пресет")
            btn.clicked.connect(lambda: self.delete_requested.emit(preset.get("id", "")))
            lay.addWidget(btn)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.preset)


class LabeledSlider(QWidget):
    """A row with a name, a slider and a formatted value readout."""

    valueChanged = Signal(float)

    def __init__(
        self,
        name: str,
        minimum: float = 0.0,
        maximum: float = 1.0,
        value: float = 0.0,
        step: float = 0.01,
        decimals: int = 2,
        suffix: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._min = minimum
        self._max = maximum
        self._step = step
        self._decimals = decimals
        self._suffix = suffix

        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        self.name_label = QLabel(name)
        self.name_label.setFixedWidth(110)

        self.slider = QSlider(Qt.Orientation.Horizontal)
        self._scale = 1.0 / step
        self.slider.setMinimum(0)
        self.slider.setMaximum(int(round((maximum - minimum) / step)))
        self.slider.valueChanged.connect(self._on_slider)

        self.value_label = QLabel("")
        self.value_label.setFixedWidth(52)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.value_label.setObjectName("Muted")

        lay.addWidget(self.name_label)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.value_label)

        self.set_value(value)

    def _fmt(self, value: float) -> str:
        return f"{value:.{self._decimals}f}{self._suffix}"

    def _on_slider(self, raw: int) -> None:
        value = self._min + raw * self._step
        value = max(self._min, min(self._max, value))
        self.value_label.setText(self._fmt(value))
        self.valueChanged.emit(value)

    def value(self) -> float:
        return self._min + self.slider.value() * self._step

    def set_value(self, value: float) -> None:
        value = max(self._min, min(self._max, value))
        raw = int(round((value - self._min) / self._step))
        self.slider.blockSignals(True)
        self.slider.setValue(raw)
        self.slider.blockSignals(False)
        self.value_label.setText(self._fmt(self.value()))


class ColorButton(QPushButton):
    """Button that opens a colour picker and shows the chosen colour."""

    colorChanged = Signal(tuple)

    def __init__(self, rgb=(255, 255, 255), parent=None) -> None:
        super().__init__(parent)
        self._rgb = tuple(int(v) for v in rgb[:3])
        self.setFixedHeight(28)
        self.clicked.connect(self._pick)
        self._refresh()

    def _refresh(self) -> None:
        r, g, b = self._rgb
        self.setText(f"#{r:02X}{g:02X}{b:02X}")
        lum = (0.299 * r + 0.587 * g + 0.114 * b)
        fg = "#0b0d12" if lum > 140 else "#ffffff"
        self.setStyleSheet(
            f"background: rgb({r},{g},{b}); color: {fg}; border-radius: 6px;"
            "border: 1px solid #262B38; font-weight: 600;"
        )

    def color(self) -> tuple[int, int, int]:
        return self._rgb

    def set_color(self, rgb) -> None:
        rgb = tuple(int(v) for v in rgb[:3])
        if rgb != self._rgb:
            self._rgb = rgb
            self._refresh()
            self.colorChanged.emit(self._rgb)

    def _pick(self) -> None:
        col = QColorDialog.getColor(_qcolor(self._rgb), self, "Выбор цвета")
        if col.isValid():
            self.set_color((col.red(), col.green(), col.blue()))


class Swatch(QPushButton):
    picked = Signal(tuple)

    def __init__(self, rgb, parent=None) -> None:
        super().__init__(parent)
        self._rgb = tuple(int(v) for v in rgb[:3])
        r, g, b = self._rgb
        self.setFixedSize(24, 24)
        self.setToolTip(f"#{r:02X}{g:02X}{b:02X}")
        self.setStyleSheet(
            f"background: rgb({r},{g},{b}); border-radius: 12px; border: 1px solid #262B38;"
        )
        self.clicked.connect(lambda: self.picked.emit(self._rgb))
