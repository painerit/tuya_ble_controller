"""Main window: fixed 520x580, header + 5 tabs, tray, WM_POWERBROADCAST."""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QColor
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src import autostart
from src.config import ALL_MODES, MODE_AMBI_1Z, MODE_AMBI_2Z, MODE_SCENE, MODE_STATIC_1Z, MODE_STATIC_2Z
from src.presets_manager import PresetManager, apply_to_state, preview_colors
from src.protocol.ble_worker import BleWorker
from src.protocol.tuya_packets import (
    SCENE_BREATH,
    SCENE_BLINK,
    SCENE_FLOW,
    SCENE_GRADIENT,
    SCENE_JUMP,
    SCENE_RAINBOW,
)
from src.ui.styles import STYLESHEET, ACCENT, ACCENT_2, BORDER, DANGER, MUTED, OK, WARN
from src.ui.tray import Tray
from src.ui.widgets import ColorButton, LabeledSlider, LivePreview, PresetCard, Swatch

SCENE_MODES = [
    ("Прыжок", SCENE_JUMP),
    ("Дыхание", SCENE_BREATH),
    ("Мигание", SCENE_BLINK),
    ("Течение", SCENE_FLOW),
    ("Радуга", SCENE_RAINBOW),
    ("Плавный градиент", SCENE_GRADIENT),
]

QUICK_SWATCHES = [
    (255, 255, 255), (255, 180, 107), (255, 90, 40), (255, 20, 147),
    (255, 0, 0), (255, 200, 0), (0, 200, 90), (0, 180, 255),
    (0, 130, 255), (120, 0, 255), (0, 220, 200), (255, 255, 0),
]

STATUS_COLORS = {
    "connected": OK,
    "connecting": WARN,
    "reconnecting": WARN,
    "error": DANGER,
    "stopped": MUTED,
    "disconnected": MUTED,
}


class MainWindow(QMainWindow):
    def __init__(self, device_config, state, preset_manager: PresetManager,
                 startup_delay: float = 0.0) -> None:
        super().__init__()
        self.cfg = device_config
        self.state = state
        self.presets = preset_manager
        self._really_quit = False

        self.setWindowTitle("Tuya BLE Controller")
        self.setFixedSize(520, 580)

        # Worker is created first so header widgets can connect to it.
        self.worker = BleWorker(self.cfg, self.state, startup_delay=startup_delay)
        self.worker.status_changed.connect(self._on_status)
        self.worker.connected_changed.connect(self._on_connected)
        self.worker.preview_updated.connect(self._on_preview)
        self.worker.power_changed.connect(self._on_power)
        self.worker.error_occurred.connect(self._on_error)

        central = QWidget()
        central.setObjectName("Root")
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        root.addWidget(self._build_header())
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_presets_tab(), "Пресеты")
        self.tabs.addTab(self._build_ambilight_tab(), "Ambilight")
        self.tabs.addTab(self._build_static_tab(), "Статика")
        self.tabs.addTab(self._build_scene_tab(), "Сцены")
        self.tabs.addTab(self._build_settings_tab(), "Настройки")
        root.addWidget(self.tabs, 1)

        self.setStyleSheet(STYLESHEET)

        # ---- tray ---------------------------------------------------------
        self.tray = Tray(self.presets.favorite_presets())
        self.tray.open_requested.connect(self._toggle_window)
        self.tray.quit_requested.connect(self._quit)
        self.tray.power_on_requested.connect(lambda: self._set_power(True))
        self.tray.power_off_requested.connect(lambda: self._set_power(False))
        self.tray.preset_requested.connect(self.apply_preset_by_id)
        self.tray.show()

        # debounced live static send
        self._static_timer = QTimer(self)
        self._static_timer.setSingleShot(True)
        self._static_timer.setInterval(70)
        self._static_timer.timeout.connect(self.worker.apply_static)

        # ---- restore state into widgets -----------------------------------
        self._sync_widgets_from_state()
        self._refresh_preset_grid()

        # Pick up monitors plugged/unplugged while the app is running.
        self._watch_screens()

        # Self-heal the autostart registry entry: on every launch with the
        # setting on, re-register the *current* executable (venv python vs the
        # packaged .exe), so the .exe "adopts" autostart automatically.
        if self.state.autostart:
            autostart.set_enabled(True)

        self.worker.start()
        self.worker.update_config(self.snapshot())
        QTimer.singleShot(150, lambda: self.worker.set_mode(self.state.mode))

    # ==================================================================== #
    # Header
    # ==================================================================== #
    def _build_header(self) -> QFrame:
        frame = QFrame()
        frame.setObjectName("Header")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)

        self.status_dot = QLabel("●")
        self.status_dot.setStyleSheet(f"color: {MUTED}; font-size: 14px;")
        self.status_text = QLabel("Не подключено")
        self.status_text.setObjectName("Muted")
        self.reconnect_btn = QPushButton("↻")
        self.reconnect_btn.setObjectName("Icon")
        self.reconnect_btn.setFixedSize(28, 28)
        self.reconnect_btn.setToolTip("Переподключить")
        self.reconnect_btn.clicked.connect(self.worker.reconnect)

        top.addWidget(self.status_dot)
        top.addWidget(self.status_text)
        top.addStretch(1)
        top.addWidget(self.reconnect_btn)

        self.power_btn = QPushButton("ВЫКЛ")
        self.power_btn.setObjectName("PowerOff")
        self.power_btn.setFixedSize(72, 28)
        self.power_btn.clicked.connect(self._toggle_power)
        top.addWidget(self.power_btn)
        lay.addLayout(top)

        bright_row = QHBoxLayout()
        bright_row.setSpacing(8)
        bright_row.addWidget(QLabel("Яркость"))
        self.brightness_slider = LabeledSlider(
            "", 0.05, 1.0, self.state.brightness, 0.01, 0, "", self
        )
        self.brightness_slider.name_label.hide()
        self.brightness_slider.valueChanged.connect(self._on_brightness)
        bright_row.addWidget(self.brightness_slider, 1)
        self.brightness_value = QLabel(f"{int(self.state.brightness * 100)}%")
        self.brightness_value.setFixedWidth(40)
        self.brightness_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        bright_row.addWidget(self.brightness_value)
        lay.addLayout(bright_row)

        self.preview = LivePreview()
        self.preview.setFixedHeight(30)
        lay.addWidget(self.preview)
        return frame

    # ==================================================================== #
    # Tab 1: Presets
    # ==================================================================== #
    def _build_presets_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        search_row = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Поиск пресетов…")
        self.search.textChanged.connect(self._refresh_preset_grid)
        search_row.addWidget(self.search, 1)
        lay.addLayout(search_row)

        filt_row = QHBoxLayout()
        filt_row.setSpacing(4)
        self._cat_group = QButtonGroup(self)
        self._cat_group.setExclusive(True)
        for key, label in [
            ("all", "Все"), ("ambilight", "Ambilight"),
            ("static", "Статика"), ("scene", "Сцены"), ("user", "Мои"),
        ]:
            btn = QPushButton(label)
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.clicked.connect(lambda _c=False, k=key: self._set_category(k))
            self._cat_group.addButton(btn)
            filt_row.addWidget(btn)
        filt_row.addStretch(1)
        lay.addLayout(filt_row)
        self._category = "all"

        self.preset_scroll = QScrollArea()
        self.preset_scroll.setWidgetResizable(True)
        self.preset_host = QWidget()
        self.preset_grid = QGridLayout(self.preset_host)
        self.preset_grid.setContentsMargins(2, 2, 2, 2)
        self.preset_grid.setSpacing(6)
        self.preset_scroll.setWidget(self.preset_host)
        lay.addWidget(self.preset_scroll, 1)

        self.save_preset_btn = QPushButton("Сохранить текущие настройки как пресет")
        self.save_preset_btn.setObjectName("Accent")
        self.save_preset_btn.clicked.connect(self._save_current_preset)
        lay.addWidget(self.save_preset_btn)
        return page

    def _set_category(self, key: str) -> None:
        self._category = key
        self._refresh_preset_grid()

    def _refresh_preset_grid(self) -> None:
        while self.preset_grid.count():
            item = self.preset_grid.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        presets = self.presets.filter(self._category, self.search.text())
        for index, preset in enumerate(presets):
            card = PresetCard(preset, preview_colors(preset))
            card.clicked.connect(self.apply_preset)
            card.delete_requested.connect(self._delete_preset)
            row, col = divmod(index, 2)
            self.preset_grid.addWidget(card, row, col)
        self.preset_grid.setRowStretch(self.preset_grid.rowCount(), 1)

    # ==================================================================== #
    # Tab 2: Ambilight
    # ==================================================================== #
    def _build_ambilight_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        zone_row = QHBoxLayout()
        zone_row.addWidget(QLabel("Зоны"))
        self.ambi_1z = QPushButton("1 зона")
        self.ambi_2z = QPushButton("2 зоны (верх-низ)")
        for b in (self.ambi_1z, self.ambi_2z):
            b.setCheckable(True)
        self.ambi_1z.clicked.connect(lambda: self._set_ambilight_zones(1))
        self.ambi_2z.clicked.connect(lambda: self._set_ambilight_zones(2))
        zone_row.addWidget(self.ambi_1z)
        zone_row.addWidget(self.ambi_2z)
        zone_row.addStretch(1)
        lay.addLayout(zone_row)

        mon_row = QHBoxLayout()
        mon_row.addWidget(QLabel("Монитор"))
        self.monitor_combo = QComboBox()
        self.monitor_combo.currentIndexChanged.connect(self._on_monitor)
        mon_row.addWidget(self.monitor_combo, 1)
        lay.addLayout(mon_row)

        self.ambi_smoothing = self._slider("Сглаживание", 0.0, 1.0, self.state.smoothing, 0.01, 2)
        self.ambi_saturation = self._slider("Насыщенность", 0.5, 2.0, self.state.saturation_boost, 0.01, 2)
        self.ambi_dark = self._slider("Порог темноты", 0.0, 0.5, self.state.dark_threshold, 0.005, 3)
        self.ambi_minbright = self._slider("Мин. яркость", 0.0, 0.5, self.state.min_brightness, 0.005, 3)
        self.ambi_capture = self._slider("Захват (FPS)", 1, 30, self.state.capture_fps, 1, 0)
        self.ambi_blefps = self._slider("Отправка (FPS)", 1, 40, self.state.ble_fps, 1, 0)
        self.ambi_step = self._slider("Шаг выборки", 8, 128, self.state.sample_step, 1, 0)
        for s in (self.ambi_smoothing, self.ambi_saturation, self.ambi_dark,
                  self.ambi_minbright, self.ambi_capture, self.ambi_blefps, self.ambi_step):
            lay.addWidget(s)
            s.valueChanged.connect(self._on_ambi_param)
        lay.addStretch(1)
        return page

    def _set_ambilight_zones(self, zones: int) -> None:
        mode = MODE_AMBI_2Z if zones == 2 else MODE_AMBI_1Z
        self._switch_mode(mode)

    def _on_monitor(self, index: int) -> None:
        if index >= 0:
            self.state.monitor_index = index
            self._push_config()

    # ==================================================================== #
    # Tab 3: Static
    # ==================================================================== #
    def _build_static_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        zone_row = QHBoxLayout()
        zone_row.addWidget(QLabel("Зоны"))
        self.static_1z = QPushButton("1 зона")
        self.static_2z = QPushButton("2 зоны (верх-низ)")
        for b in (self.static_1z, self.static_2z):
            b.setCheckable(True)
        self.static_1z.clicked.connect(lambda: self._switch_mode(MODE_STATIC_1Z))
        self.static_2z.clicked.connect(lambda: self._switch_mode(MODE_STATIC_2Z))
        zone_row.addWidget(self.static_1z)
        zone_row.addWidget(self.static_2z)
        zone_row.addStretch(1)
        lay.addLayout(zone_row)

        self.static_single_box = QWidget()
        sb = QVBoxLayout(self.static_single_box)
        sb.setContentsMargins(0, 0, 0, 0)
        sb.addWidget(self._color_row("Цвет", self.state.static_color_1z, "_static_single"))
        sb.addLayout(self._swatch_row("_static_single"))
        lay.addWidget(self.static_single_box)

        self.static_dual_box = QWidget()
        db = QVBoxLayout(self.static_dual_box)
        db.setContentsMargins(0, 0, 0, 0)
        db.addWidget(QLabel("Верх"))
        db.addWidget(self._color_row("HEX", self.state.static_top_2z, "_static_top", show_label=False))
        db.addLayout(self._swatch_row("_static_top"))
        db.addWidget(QLabel("Низ"))
        db.addWidget(self._color_row("HEX", self.state.static_bottom_2z, "_static_bottom", show_label=False))
        db.addLayout(self._swatch_row("_static_bottom"))
        lay.addWidget(self.static_dual_box)

        self.static_brightness = self._slider("Яркость", 0.05, 1.0, self.state.brightness, 0.01, 2)
        self.static_brightness.valueChanged.connect(self._on_brightness)
        lay.addWidget(self.static_brightness)
        lay.addStretch(1)
        return page

    def _color_row(self, label_text: str, rgb, attr: str, show_label: bool = True) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        if show_label:
            h.addWidget(QLabel(label_text))
        btn = ColorButton(rgb)
        setattr(self, attr + "_btn", btn)
        btn.colorChanged.connect(lambda rgbv, a=attr: self._on_static_color(a, rgbv))
        h.addWidget(btn)
        hexedit = QLineEdit(f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}")
        setattr(self, attr + "_hex", hexedit)
        hexedit.setMaxLength(7)
        hexedit.setFixedWidth(84)
        hexedit.returnPressed.connect(lambda a=attr: self._on_hex_enter(a))
        h.addWidget(hexedit)
        h.addStretch(1)
        return row

    def _swatch_row(self, attr: str) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(4)
        for rgb in QUICK_SWATCHES:
            sw = Swatch(rgb)
            sw.picked.connect(lambda rgbv, a=attr: self._on_static_color(a, rgbv))
            row.addWidget(sw)
        row.addStretch(1)
        return row

    def _on_static_color(self, attr: str, rgb) -> None:
        rgb = tuple(int(v) for v in rgb[:3])
        if attr == "_static_single":
            self.state.static_color_1z = rgb
        elif attr == "_static_top":
            self.state.static_top_2z = rgb
        else:
            self.state.static_bottom_2z = rgb
        btn = getattr(self, attr + "_btn")
        btn.set_color(rgb)
        hexedit = getattr(self, attr + "_hex")
        hexedit.setText(f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}")
        self._push_config()
        self._static_timer.start()

    def _on_hex_enter(self, attr: str) -> None:
        hexedit = getattr(self, attr + "_hex")
        text = hexedit.text().strip().lstrip("#")
        if len(text) == 6:
            try:
                rgb = (int(text[0:2], 16), int(text[2:4], 16), int(text[4:6], 16))
            except ValueError:
                return
            self._on_static_color(attr, rgb)

    # ==================================================================== #
    # Tab 4: Scenes
    # ==================================================================== #
    def _build_scene_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Эффект"))
        self.scene_combo = QComboBox()
        for label, value in SCENE_MODES:
            self.scene_combo.addItem(label, value)
        self.scene_combo.currentIndexChanged.connect(self._on_scene_mode)
        mode_row.addWidget(self.scene_combo, 1)
        lay.addLayout(mode_row)

        self.scene_speed = self._slider("Скорость", 1, 100, self.state.scene_speed, 1, 0)
        self.scene_brightness = self._slider("Яркость", 1, 100, self.state.scene_brightness, 1, 0)
        self.scene_speed.valueChanged.connect(self._on_scene_param)
        self.scene_brightness.valueChanged.connect(self._on_scene_param)
        lay.addWidget(self.scene_speed)
        lay.addWidget(self.scene_brightness)

        palette_head = QHBoxLayout()
        palette_head.addWidget(QLabel("Палитра (2–6 цветов)"))
        palette_head.addStretch(1)
        self.add_color_btn = QPushButton("+ Цвет")
        self.add_color_btn.clicked.connect(self._add_palette_color)
        palette_head.addWidget(self.add_color_btn)
        lay.addLayout(palette_head)

        self.palette_host = QWidget()
        self.palette_layout = QVBoxLayout(self.palette_host)
        self.palette_layout.setContentsMargins(0, 0, 0, 0)
        self.palette_layout.setSpacing(6)
        pal_scroll = QScrollArea()
        pal_scroll.setWidgetResizable(True)
        pal_scroll.setWidget(self.palette_host)
        pal_scroll.setMinimumHeight(120)
        lay.addWidget(pal_scroll, 1)

        apply_btn = QPushButton("Применить на лампу")
        apply_btn.setObjectName("Accent")
        apply_btn.setMinimumHeight(38)
        apply_btn.clicked.connect(self._apply_scene)
        lay.addWidget(apply_btn)
        return page

    def _rebuild_palette(self) -> None:
        while self.palette_layout.count():
            item = self.palette_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()
        for idx, rgb in enumerate(list(self.state.scene_palette)):
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            btn = ColorButton(rgb)
            btn.colorChanged.connect(lambda rgbv, i=idx: self._on_palette_color(i, rgbv))
            h.addWidget(btn, 1)
            del_btn = QPushButton("−")
            del_btn.setObjectName("Icon")
            del_btn.setFixedWidth(28)
            del_btn.clicked.connect(lambda _c=False, i=idx: self._remove_palette_color(i))
            h.addWidget(del_btn)
            self.palette_layout.addWidget(row)

    def _add_palette_color(self) -> None:
        if len(self.state.scene_palette) >= 6:
            return
        self.state.scene_palette.append((255, 255, 255))
        self._rebuild_palette()
        self._on_scene_param()

    def _remove_palette_color(self, index: int) -> None:
        if len(self.state.scene_palette) <= 2:
            return
        if 0 <= index < len(self.state.scene_palette):
            self.state.scene_palette.pop(index)
        self._rebuild_palette()
        self._on_scene_param()

    def _on_palette_color(self, index: int, rgb) -> None:
        if 0 <= index < len(self.state.scene_palette):
            self.state.scene_palette[index] = tuple(int(v) for v in rgb[:3])
        self._on_scene_param()

    def _on_scene_mode(self, index: int) -> None:
        value = self.scene_combo.itemData(index)
        if value is not None:
            self.state.scene_mode = int(value)
            self._on_scene_param()

    def _on_scene_param(self, *_args) -> None:
        self.state.scene_speed = int(self.scene_speed.value())
        self.state.scene_brightness = int(self.scene_brightness.value())
        self._push_config()
        self._schedule_save()

    def _apply_scene(self) -> None:
        self.state.mode = MODE_SCENE
        self.worker.set_mode(MODE_SCENE)
        self._push_config()
        self.worker.apply_scene()
        self._schedule_save()

    # ==================================================================== #
    # Tab 5: Settings
    # ==================================================================== #
    def _build_settings_tab(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        self.autostart_cb = QCheckBox("Запускать вместе с Windows (в трее)")
        self.autostart_cb.setChecked(self.state.autostart or autostart.is_enabled())
        self.autostart_cb.toggled.connect(self._on_autostart)
        lay.addWidget(self.autostart_cb)

        self.sleep_cb = QCheckBox("Выключать лампу при уходе ПК в сон")
        self.sleep_cb.setChecked(self.state.sleep_power_off)
        self.sleep_cb.toggled.connect(self._on_sleep_toggle)
        lay.addWidget(self.sleep_cb)

        cal_card = QFrame()
        cal_card.setObjectName("Card")
        cal = QVBoxLayout(cal_card)
        cal.addWidget(self._section("Калибровка ленты"))
        cb = self.state.color_balance
        self.cal_r = self._slider("Баланс R", 0.10, 1.0, cb[0], 0.01, 2)
        self.cal_g = self._slider("Баланс G", 0.10, 1.0, cb[1], 0.01, 2)
        self.cal_b = self._slider("Баланс B", 0.10, 1.0, cb[2], 0.01, 2)
        for s in (self.cal_r, self.cal_g, self.cal_b):
            s.valueChanged.connect(self._on_calibration)
            cal.addWidget(s)
        self.swap_cb = QCheckBox("Поменять местами R и G (GRB-лента)")
        self.swap_cb.setChecked(self.state.swap_rg)
        self.swap_cb.toggled.connect(self._on_calibration)
        cal.addWidget(self.swap_cb)
        reset = QPushButton("Сбросить калибровку")
        reset.clicked.connect(self._reset_calibration)
        cal.addWidget(reset)
        lay.addWidget(cal_card)
        lay.addStretch(1)
        return page

    def _section(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setObjectName("Section")
        return lbl

    def _reset_calibration(self) -> None:
        self.state.color_balance = (1.0, 0.55, 1.0)
        self.state.swap_rg = True
        self.cal_r.set_value(1.0)
        self.cal_g.set_value(0.55)
        self.cal_b.set_value(1.0)
        self.swap_cb.setChecked(True)
        self._on_calibration()

    def _on_calibration(self, *_args) -> None:
        self.state.color_balance = (
            self.cal_r.value(), self.cal_g.value(), self.cal_b.value()
        )
        self.state.swap_rg = self.swap_cb.isChecked()
        self._push_config()
        self._schedule_save()

    def _on_autostart(self, checked: bool) -> None:
        self.state.autostart = checked
        ok = autostart.set_enabled(checked)
        if not ok and checked:
            self._on_error("Не удалось включить автозапуск (реестр недоступен)")
        self._schedule_save()

    def _on_sleep_toggle(self, checked: bool) -> None:
        self.state.sleep_power_off = checked
        self._schedule_save()

    # ==================================================================== #
    # Slider helper
    # ==================================================================== #
    def _slider(self, name, mn, mx, val, step, decimals) -> LabeledSlider:
        return LabeledSlider(name, mn, mx, val, step, decimals)

    # ==================================================================== #
    # State <-> widgets
    # ==================================================================== #
    def _sync_widgets_from_state(self) -> None:
        s = self.state
        self._populate_monitors()
        # ambilight widgets
        self.ambi_smoothing.set_value(s.smoothing)
        self.ambi_saturation.set_value(s.saturation_boost)
        self.ambi_dark.set_value(s.dark_threshold)
        self.ambi_minbright.set_value(s.min_brightness)
        self.ambi_capture.set_value(s.capture_fps)
        self.ambi_blefps.set_value(s.ble_fps)
        self.ambi_step.set_value(s.sample_step)
        # static
        self.static_brightness.set_value(s.brightness)
        self._rebuild_palette()
        self.scene_speed.set_value(s.scene_speed)
        self.scene_brightness.set_value(s.scene_brightness)
        for i in range(self.scene_combo.count()):
            if self.scene_combo.itemData(i) == s.scene_mode:
                self.scene_combo.setCurrentIndex(i)
                break
        self._update_zone_buttons()
        self._update_power_button(self.state.power_on)
        self._update_static_visibility()
        self.preview.set_colors(s.static_top_2z, s.static_bottom_2z)

    def _populate_monitors(self) -> None:
        self.monitor_combo.blockSignals(True)
        self.monitor_combo.clear()
        try:
            import mss

            with mss.mss() as sct:
                monitors = sct.monitors
            for idx, mon in enumerate(monitors):
                name = "Все экраны" if idx == 0 else f"Монитор {idx}"
                self.monitor_combo.addItem(f"{name} ({mon['width']}×{mon['height']})")
        except Exception:  # noqa: BLE001
            self.monitor_combo.addItem("Монитор 1")
        if 0 <= self.state.monitor_index < self.monitor_combo.count():
            self.monitor_combo.setCurrentIndex(self.state.monitor_index)
        self.monitor_combo.blockSignals(False)

    def _watch_screens(self) -> None:
        """React to monitor hotplug (a monitor added/removed while running)."""
        app = QApplication.instance()
        if app is None:
            return
        app.screenAdded.connect(lambda _screen: self._on_screens_changed())
        app.screenRemoved.connect(lambda _screen: self._on_screens_changed())

    def _on_screens_changed(self) -> None:
        # Small delay so Windows finishes re-enumerating the display layout
        # before we read it, otherwise we can cache a half-updated set.
        QTimer.singleShot(400, self._refresh_monitors)

    def _refresh_monitors(self) -> None:
        self._populate_monitors()
        self.worker.refresh_capture()

    def _update_zone_buttons(self) -> None:
        mode = self.state.mode
        self.ambi_1z.setChecked(mode == MODE_AMBI_1Z)
        self.ambi_2z.setChecked(mode == MODE_AMBI_2Z)
        self.static_1z.setChecked(mode == MODE_STATIC_1Z)
        self.static_2z.setChecked(mode == MODE_STATIC_2Z)

    def _update_static_visibility(self) -> None:
        two_zones = self.state.mode == MODE_STATIC_2Z
        self.static_single_box.setVisible(not two_zones)
        self.static_dual_box.setVisible(two_zones)

    # ==================================================================== #
    # Mode / power / config plumbing
    # ==================================================================== #
    def _switch_mode(self, mode: str) -> None:
        if mode not in ALL_MODES:
            return
        self.state.mode = mode
        self._update_zone_buttons()
        self._update_static_visibility()
        self.worker.set_mode(mode)
        self._push_config()
        if mode in (MODE_STATIC_1Z, MODE_STATIC_2Z):
            self.worker.apply_static()
        self._schedule_save()

    def _toggle_power(self) -> None:
        self._set_power(not self.state.power_on)

    def _set_power(self, on: bool) -> None:
        self.state.power_on = on
        self.worker.set_power(on)
        self._update_power_button(on)
        self.tray.set_power_state(on)
        self._schedule_save()

    def _update_power_button(self, on: bool) -> None:
        self.power_btn.setText("ВКЛ" if on else "ВЫКЛ")
        self.power_btn.setObjectName("PowerOn" if on else "PowerOff")
        self.power_btn.setStyleSheet("")
        self.power_btn.style().unpolish(self.power_btn)
        self.power_btn.style().polish(self.power_btn)

    def _on_brightness(self, value: float) -> None:
        if abs(self.state.brightness - value) < 1e-6:
            return
        self.state.brightness = value
        self.brightness_value.setText(f"{int(value * 100)}%")
        src = self.sender()
        if src is not self.brightness_slider:
            self.brightness_slider.set_value(value)
        if src is not self.static_brightness:
            self.static_brightness.set_value(value)
        self._push_config()
        if self.state.mode in (MODE_STATIC_1Z, MODE_STATIC_2Z):
            self._static_timer.start()
        self._schedule_save()

    def _on_ambi_param(self, *_args) -> None:
        s = self.state
        s.smoothing = self.ambi_smoothing.value()
        s.saturation_boost = self.ambi_saturation.value()
        s.dark_threshold = self.ambi_dark.value()
        s.min_brightness = self.ambi_minbright.value()
        s.capture_fps = int(self.ambi_capture.value())
        s.ble_fps = int(self.ambi_blefps.value())
        s.sample_step = int(self.ambi_step.value())
        self._push_config()
        self._schedule_save()

    # ==================================================================== #
    # Presets
    # ==================================================================== #
    def apply_preset(self, preset: dict) -> None:
        apply_to_state(preset, self.state)
        self._sync_widgets_from_state()
        self._refresh_preset_grid()
        self.worker.set_mode(self.state.mode)
        self._push_config()
        if self.state.mode in (MODE_STATIC_1Z, MODE_STATIC_2Z):
            self.worker.apply_static()
        elif self.state.mode == MODE_SCENE:
            self.worker.apply_scene()
        self.tray.set_power_state(self.state.power_on)
        self._schedule_save()

    def apply_preset_by_id(self, preset_id: str) -> None:
        preset = self.presets.get(preset_id)
        if preset is not None:
            self.apply_preset(preset)

    def _save_current_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Сохранить пресет", "Название пресета:")
        if ok and name.strip():
            self.presets.save_user_preset(name.strip(), self.state)
            self._refresh_preset_grid()
            self.tray.set_presets(self.presets.favorite_presets())

    def _delete_preset(self, preset_id: str) -> None:
        if self.presets.delete_user(preset_id):
            self._refresh_preset_grid()
            self.tray.set_presets(self.presets.favorite_presets())

    # ==================================================================== #
    # Worker signals
    # ==================================================================== #
    def _on_status(self, status: str) -> None:
        color = STATUS_COLORS.get(status, MUTED)
        self.status_dot.setStyleSheet(f"color: {color}; font-size: 14px;")
        self.status_text.setText(self._status_title(status))
        self.tray.update_status(self._status_title(status))

    def _status_title(self, status: str) -> str:
        return {
            "connected": "Подключено",
            "connecting": "Подключение…",
            "reconnecting": "Переподключение…",
            "error": "Ошибка BLE",
            "stopped": "Остановлено",
        }.get(status, status)

    def _on_connected(self, connected: bool) -> None:
        if not connected:
            self.status_dot.setStyleSheet(f"color: {MUTED}; font-size: 14px;")

    def _on_preview(self, top, bottom) -> None:
        gradient = self.state.mode in (MODE_AMBI_2Z, MODE_STATIC_2Z)
        self.preview.set_colors(top, bottom, gradient=gradient)

    def _on_power(self, on: bool) -> None:
        self.state.power_on = on
        self._update_power_button(on)
        self.tray.set_power_state(on)
        self._schedule_save()

    def _on_error(self, message: str) -> None:
        self.tray.message("Tuya BLE", message)

    # ==================================================================== #
    # Config snapshot / persistence
    # ==================================================================== #
    def snapshot(self) -> dict:
        s = self.state
        zones = 2 if s.mode in (MODE_AMBI_2Z, MODE_STATIC_2Z) else 1
        return {
            "mode": s.mode,
            "zones": zones,
            "brightness": s.brightness,
            "min_brightness": s.min_brightness,
            "dark_threshold": s.dark_threshold,
            "saturation_boost": s.saturation_boost,
            "smoothing": s.smoothing,
            "capture_fps": s.capture_fps,
            "ble_fps": s.ble_fps,
            "sample_step": s.sample_step,
            "monitor_index": s.monitor_index,
            "static_top": list(s.static_top_2z if zones == 2 else s.static_color_1z),
            "static_bottom": list(s.static_bottom_2z if zones == 2 else s.static_color_1z),
            "scene_mode": s.scene_mode,
            "scene_speed": s.scene_speed,
            "scene_brightness": s.scene_brightness,
            "palette": [list(c) for c in s.scene_palette],
            "color_balance": list(s.color_balance),
            "swap_rg": s.swap_rg,
        }

    def _push_config(self) -> None:
        self.worker.update_config(self.snapshot())

    def _schedule_save(self) -> None:
        self.state.schedule_save()

    # ==================================================================== #
    # Windows power broadcast / close / quit
    # ==================================================================== #
    def nativeEvent(self, event_type, message):  # noqa: N802
        try:
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0218:  # WM_POWERBROADCAST
                if msg.wParam == 0x0004:  # PBT_APMSUSPEND
                    self.worker.on_suspend(bool(self.state.sleep_power_off))
                elif msg.wParam in (0x0007, 0x0012):  # RESUME_AUTOMATIC / RESUME_SUSPEND
                    self.worker.on_resume()
            elif msg.message in (0x0011, 0x0016):  # WM_QUERYENDSESSION / WM_ENDSESSION
                # Windows is shutting down / logging off: drop the BLE link so
                # the lamp controller resumes advertising immediately.
                if msg.message == 0x0016 and not msg.wParam:
                    pass  # session not actually ending
                else:
                    self._really_quit = True
                    self.state.flush()
                    self.worker.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            return super().nativeEvent(event_type, message)
        except (AttributeError, TypeError):
            return False, 0

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self._really_quit:
            event.accept()
            return
        event.ignore()
        self.hide()

    def _toggle_window(self) -> None:
        if self.isVisible() and not self.isMinimized():
            self.hide()
        else:
            self.showNormal()
            self.raise_()
            self.activateWindow()

    def _quit(self) -> None:
        self._really_quit = True
        self.state.flush()
        try:
            self.worker.stop()
        finally:
            self.tray.hide()
            QApplication.instance().quit()
