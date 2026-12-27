"""Application configuration and persisted state.

Two kinds of data live here:

* :class:`DeviceConfig` - secrets and device identity loaded from ``.env``.
  Never written back, never committed.
* :class:`AppState` - everything the UI lets the user tweak. Persisted to
  ``config/state.json`` with a debounce, and restored on start.

No Qt import here: the debounce uses a plain :class:`threading.Timer`, so this
module stays usable from the worker thread and from tests.
"""

from __future__ import annotations

import dataclasses
import json
import os
import sys
import threading
from dataclasses import dataclass, field

from dotenv import load_dotenv


def _application_dir() -> str:
    """Folder that holds ``.env`` / ``config``.

    When frozen (PyInstaller), that is the folder next to the executable;
    otherwise it is the project root.
    """
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


PROJECT_ROOT = _application_dir()
CONFIG_DIR = os.path.join(PROJECT_ROOT, "config")
STATE_PATH = os.path.join(CONFIG_DIR, "state.json")
USER_PRESETS_PATH = os.path.join(CONFIG_DIR, "user_presets.json")

# Installed strips are GRB, so red/green swap and green is attenuated by default.
DEFAULT_COLOR_BALANCE = (1.0, 0.55, 1.0)

# Supported top-level work modes.
MODE_AMBI_1Z = "ambilight_1z"
MODE_AMBI_2Z = "ambilight_2z"
MODE_STATIC_1Z = "static_1z"
MODE_STATIC_2Z = "static_2z"
MODE_SCENE = "scene"
ALL_MODES = (MODE_AMBI_1Z, MODE_AMBI_2Z, MODE_STATIC_1Z, MODE_STATIC_2Z, MODE_SCENE)


# ---------------------------------------------------------------------------
# .env / device credentials
# ---------------------------------------------------------------------------

@dataclass
class DeviceConfig:
    """Device credentials and identity read from ``.env``."""

    ble_addr: str = ""
    local_key: str = ""
    device_id: str = ""
    category: str = "dd"
    product_id: str = ""
    device_name: str = "Smart LED"
    product_model: str = "37-PCB_321P9-V1.0"
    uuid: str = ""

    @classmethod
    def load(cls, env_path: str | None = None) -> "DeviceConfig":
        env_path = env_path or os.path.join(PROJECT_ROOT, ".env")
        if os.path.exists(env_path):
            load_dotenv(env_path, override=False)

        def get(key: str, default: str = "") -> str:
            return os.environ.get(key, default).strip()

        return cls(
            ble_addr=get("BLE_ADDR"),
            local_key=get("TUYA_LOCAL_KEY"),
            device_id=get("TUYA_DEVICE_ID"),
            category=get("TUYA_CATEGORY", "dd"),
            product_id=get("TUYA_PRODUCT_ID"),
            device_name=get("TUYA_DEVICE_NAME", "Smart LED"),
            product_model=get("TUYA_PRODUCT_MODEL", "37-PCB_321P9-V1.0"),
            uuid=get("TUYA_UUID"),
        )

    def validate(self) -> list[str]:
        missing = []
        if not self.ble_addr:
            missing.append("BLE_ADDR")
        if not self.local_key:
            missing.append("TUYA_LOCAL_KEY")
        if not self.device_id:
            missing.append("TUYA_DEVICE_ID")
        return missing


# ---------------------------------------------------------------------------
# Persisted application state
# ---------------------------------------------------------------------------

def _rgb(value, default=(255, 255, 255)) -> tuple[int, int, int]:
    try:
        r, g, b = (int(v) for v in value)
    except Exception:  # noqa: BLE001
        return tuple(default)
    clamp = lambda x: max(0, min(255, x))  # noqa: E731
    return (clamp(r), clamp(g), clamp(b))


@dataclass
class AppState:
    """All user-tweakable parameters, persisted to ``config/state.json``."""

    # --- global -----------------------------------------------------------
    mode: str = MODE_AMBI_2Z
    active_preset: str | None = None
    power_on: bool = False
    brightness: float = 0.6  # global scale 0..1, applied to every paint

    # --- ambilight --------------------------------------------------------
    monitor_index: int = 0
    capture_fps: int = 6
    ble_fps: int = 18
    sample_step: int = 48
    smoothing: float = 0.15
    min_brightness: float = 0.06
    dark_threshold: float = 0.12
    saturation_boost: float = 1.1

    # --- static colours ---------------------------------------------------
    static_color_1z: tuple[int, int, int] = (255, 160, 60)
    static_top_2z: tuple[int, int, int] = (80, 140, 255)
    static_bottom_2z: tuple[int, int, int] = (255, 90, 40)

    # --- autonomous scene -------------------------------------------------
    scene_mode: int = 1
    scene_speed: int = 50
    scene_brightness: int = 80
    scene_palette: list[tuple[int, int, int]] = field(
        default_factory=lambda: [(255, 0, 80), (0, 160, 255), (255, 200, 0)]
    )

    # --- strip calibration (global, never stored in presets) --------------
    color_balance: tuple[float, float, float] = DEFAULT_COLOR_BALANCE
    swap_rg: bool = True

    # --- settings ---------------------------------------------------------
    autostart: bool = False
    sleep_power_off: bool = True

    # not persisted
    _save_timer: threading.Timer | None = field(
        default=None, repr=False, compare=False
    )
    _lock: threading.Lock = field(
        default_factory=threading.Lock, repr=False, compare=False
    )

    # -- serialisation -----------------------------------------------------

    def to_dict(self) -> dict:
        data = {}
        for f in dataclasses.fields(self):
            if f.name.startswith("_"):
                continue
            data[f.name] = getattr(self, f.name)
        return data

    @classmethod
    def from_dict(cls, data: dict) -> "AppState":
        state = cls()
        for f in dataclasses.fields(cls):
            if f.name.startswith("_") or f.name not in data:
                continue
            setattr(state, f.name, data[f.name])
        # Normalise structured fields.
        state.mode = state.mode if state.mode in ALL_MODES else MODE_AMBI_2Z
        state.static_color_1z = _rgb(state.static_color_1z)
        state.static_top_2z = _rgb(state.static_top_2z)
        state.static_bottom_2z = _rgb(state.static_bottom_2z)
        state.color_balance = tuple(float(x) for x in state.color_balance)
        state.scene_palette = [_rgb(c) for c in state.scene_palette][:6] or [
            (255, 0, 80)
        ]
        return state

    # -- persistence -------------------------------------------------------

    @classmethod
    def load(cls, path: str = STATE_PATH) -> "AppState":
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as fh:
                    return cls.from_dict(json.load(fh))
            except Exception:  # noqa: BLE001
                pass
        return cls()

    def save(self, path: str = STATE_PATH) -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with self._lock:
            data = self.to_dict()
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def schedule_save(self, delay: float = 0.3, path: str = STATE_PATH) -> None:
        """Debounced save: coalesce rapid edits into one write ~``delay`` later."""
        with self._lock:
            if self._save_timer is not None:
                self._save_timer.cancel()
            timer = threading.Timer(delay, lambda: self._safe_save(path))
            timer.daemon = True
            self._save_timer = timer
            timer.start()

    def _safe_save(self, path: str) -> None:
        try:
            self.save(path)
        except Exception:  # noqa: BLE001
            pass

    def flush(self, path: str = STATE_PATH) -> None:
        """Cancel any pending debounce and write immediately (used on exit)."""
        with self._lock:
            if self._save_timer is not None:
                self._save_timer.cancel()
                self._save_timer = None
        self._safe_save(path)
