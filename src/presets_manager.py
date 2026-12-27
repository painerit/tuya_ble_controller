"""Preset manager: built-in library + user presets CRUD + apply/capture.

Built-in presets come from :mod:`src.presets_builtin`. User presets are stored
in ``config/user_presets.json`` and never committed.

A preset is a dict (see :mod:`src.presets_builtin` for the schema). This module
knows how to translate between a preset and :class:`src.config.AppState`.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid

from src.config import (
    MODE_AMBI_1Z,
    MODE_AMBI_2Z,
    MODE_SCENE,
    MODE_STATIC_1Z,
    MODE_STATIC_2Z,
    USER_PRESETS_PATH,
    AppState,
)
from src.presets_builtin import BUILTIN_PRESETS, CATEGORY_AMBI, CATEGORY_SCENE, CATEGORY_STATIC

_AMBI_KEYS = (
    "monitor_index",
    "capture_fps",
    "ble_fps",
    "sample_step",
    "smoothing",
    "min_brightness",
    "dark_threshold",
    "saturation_boost",
)


def mode_category(mode: str) -> str:
    if mode in (MODE_AMBI_1Z, MODE_AMBI_2Z):
        return CATEGORY_AMBI
    if mode in (MODE_STATIC_1Z, MODE_STATIC_2Z):
        return CATEGORY_STATIC
    return CATEGORY_SCENE


def _slug(name: str) -> str:
    out = []
    for ch in name.lower():
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "_":
            out.append("_")
    return "".join(out).strip("_") or "preset"


class PresetManager:
    def __init__(self, user_path: str = USER_PRESETS_PATH) -> None:
        self.user_path = user_path

    # ------------------------------------------------------------------ #
    # Loading / saving
    # ------------------------------------------------------------------ #
    def load(self) -> None:
        self._user = self._load_user()
        self._refresh()

    def _load_user(self) -> list[dict]:
        if os.path.exists(self.user_path):
            try:
                with open(self.user_path, "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                if isinstance(data, list):
                    return [p for p in data if isinstance(p, dict)]
            except Exception:  # noqa: BLE001
                pass
        return []

    def _save_user(self) -> None:
        os.makedirs(os.path.dirname(self.user_path), exist_ok=True)
        tmp = self.user_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self._user, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, self.user_path)

    def _refresh(self) -> None:
        self.builtin = [dict(p) for p in BUILTIN_PRESETS]
        self.user = list(self._user)
        self._by_id = {p["id"]: p for p in self.builtin + self.user}

    # ------------------------------------------------------------------ #
    # Queries
    # ------------------------------------------------------------------ #
    def all_presets(self) -> list[dict]:
        return self.builtin + self.user

    def categories(self) -> list[str]:
        return ["all", CATEGORY_AMBI, CATEGORY_STATIC, CATEGORY_SCENE, "user"]

    def get(self, preset_id: str) -> dict | None:
        return self._by_id.get(preset_id)

    def filter(self, category: str = "all", query: str = "") -> list[dict]:
        presets = self.all_presets()
        if category == "user":
            presets = [p for p in presets if not p.get("builtin")]
        elif category in (CATEGORY_AMBI, CATEGORY_STATIC, CATEGORY_SCENE):
            presets = [p for p in presets if p.get("category") == category]
        if query:
            q = query.strip().lower()
            presets = [p for p in presets if q in p["name"].lower()]
        return presets

    def favorite_presets(self, limit: int = 12) -> list[dict]:
        """A short list for the tray menu: a few built-ins + all user presets."""
        picks = self.filter(category=CATEGORY_STATIC)[:4]
        picks += self.filter(category=CATEGORY_AMBI)[:4]
        picks += self.user
        seen, out = set(), []
        for p in picks:
            if p["id"] not in seen:
                seen.add(p["id"])
                out.append(p)
        return out[:limit]

    # ------------------------------------------------------------------ #
    # CRUD
    # ------------------------------------------------------------------ #
    def save_user_preset(self, name: str, state: AppState) -> dict:
        name = name.strip() or "Мой пресет"
        preset = capture_from_state(state, name)
        preset["id"] = f"user_{uuid.uuid4().hex[:8]}"
        preset["builtin"] = False
        preset["created"] = time.time()
        self._user.append(preset)
        self._save_user()
        self._refresh()
        return preset

    def delete_user(self, preset_id: str) -> bool:
        before = len(self._user)
        self._user = [p for p in self._user if p["id"] != preset_id]
        if len(self._user) != before:
            self._save_user()
            self._refresh()
            return True
        return False

    def rename_user(self, preset_id: str, new_name: str) -> bool:
        for p in self._user:
            if p["id"] == preset_id:
                p["name"] = new_name.strip() or p["name"]
                p["slug"] = _slug(p["name"])
                self._save_user()
                self._refresh()
                return True
        return False


# --------------------------------------------------------------------------- #
# Preset <-> AppState translation
# --------------------------------------------------------------------------- #

def capture_from_state(state: AppState, name: str) -> dict:
    mode = state.mode
    category = mode_category(mode)
    params: dict = {}

    if category == CATEGORY_AMBI:
        for key in _AMBI_KEYS:
            params[key] = getattr(state, key)
        params["brightness"] = state.brightness
    elif category == CATEGORY_STATIC:
        params["brightness"] = state.brightness
        if mode == MODE_STATIC_1Z:
            params["color_1z"] = list(state.static_color_1z)
        else:
            params["top_2z"] = list(state.static_top_2z)
            params["bottom_2z"] = list(state.static_bottom_2z)
    else:
        params["mode"] = state.scene_mode
        params["speed"] = state.scene_speed
        params["brightness"] = state.scene_brightness
        params["palette"] = [list(c) for c in state.scene_palette]

    return {
        "name": name,
        "category": category,
        "builtin": False,
        "slug": _slug(name),
        "mode": mode,
        "params": params,
    }


def apply_to_state(preset: dict, state: AppState) -> None:
    """Copy a preset's local parameters onto ``state`` (no BLE side effects)."""
    mode = preset.get("mode", MODE_AMBI_2Z)
    state.mode = mode
    state.active_preset = preset.get("id")
    params = preset.get("params", {})
    category = preset.get("category") or mode_category(mode)

    if category == CATEGORY_AMBI:
        for key in _AMBI_KEYS:
            if key in params:
                setattr(state, key, params[key])
        if "brightness" in params:
            state.brightness = params["brightness"]
    elif category == CATEGORY_STATIC:
        if "brightness" in params:
            state.brightness = params["brightness"]
        if mode == MODE_STATIC_1Z and "color_1z" in params:
            state.static_color_1z = tuple(params["color_1z"])
        if mode == MODE_STATIC_2Z:
            if "top_2z" in params:
                state.static_top_2z = tuple(params["top_2z"])
            if "bottom_2z" in params:
                state.static_bottom_2z = tuple(params["bottom_2z"])
    else:
        if "mode" in params:
            state.scene_mode = int(params["mode"])
        if "speed" in params:
            state.scene_speed = int(params["speed"])
        if "brightness" in params:
            state.scene_brightness = int(params["brightness"])
        if "palette" in params:
            state.scene_palette = [tuple(c) for c in params["palette"]]


def preview_colors(preset: dict) -> list[tuple[int, int, int]]:
    """1-2 RGB colours used for the coloured stripe on a preset card."""
    params = preset.get("params", {})
    category = preset.get("category") or mode_category(preset.get("mode", ""))
    if category == CATEGORY_SCENE:
        palette = params.get("palette") or [(120, 0, 255)]
        return [tuple(c) for c in palette[:3]]
    if category == CATEGORY_STATIC:
        if preset.get("mode") == MODE_STATIC_2Z:
            return [
                tuple(params.get("top_2z", (80, 140, 255))),
                tuple(params.get("bottom_2z", (255, 90, 40))),
            ]
        return [tuple(params.get("color_1z", (255, 180, 107)))]
    # ambilight -> generic multi colour hue stripe
    return [(255, 90, 40), (255, 200, 40), (0, 180, 255)]
