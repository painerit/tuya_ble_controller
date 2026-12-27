"""Built-in preset library (79 presets across three categories).

Each preset is a plain dict so it serialises cleanly and can be merged with
user presets:

::

    {
      "id": "builtin_ambi_01",
      "name": "Кино",
      "category": "ambilight",          # ambilight | static | scene
      "builtin": True,
      "mode": "ambilight_2z",           # global work mode to switch to
      "params": { ... }                 # mode-specific parameters
    }

* **ambilight** params: ``monitor_index, capture_fps, ble_fps, sample_step,
  smoothing, brightness, min_brightness, dark_threshold, saturation_boost``.
* **static** params: ``brightness`` plus ``color_1z`` (1Z) or
  ``top_2z``/``bottom_2z`` (2Z) as ``[r, g, b]``.
* **scene** params: ``mode, speed, brightness, palette`` where ``palette`` is a
  list of ``[r, g, b]`` colours (2..6).

Presets never contain strip calibration (``color_balance`` / ``swap_rg``).
"""

from __future__ import annotations

# Scene animation modes (mirror of tuya_packets scene constants).
M_JUMP = 1
M_BREATH = 2
M_BLINK = 3
M_FLOW = 5
M_RAINBOW = 6
M_GRADIENT = 10

CATEGORY_AMBI = "ambilight"
CATEGORY_STATIC = "static"
CATEGORY_SCENE = "scene"

# Scene palettes are authored in RGB; the manager converts to (H, S) with the
# global strip calibration applied (see color_math.rgb_hs_for_scene).
MULTI = [[255, 0, 80], [0, 220, 255], [255, 220, 0], [120, 0, 255]]


def _ambi(name, mode, **params):
    base = {
        "monitor_index": 0,
        "capture_fps": 6,
        "ble_fps": 18,
        "sample_step": 48,
        "smoothing": 0.15,
        "brightness": 0.6,
        "min_brightness": 0.06,
        "dark_threshold": 0.12,
        "saturation_boost": 1.1,
    }
    base.update(params)
    return {"name": name, "category": CATEGORY_AMBI, "mode": mode, "params": base}


def _static(name, mode="static_1z", **params):
    base = {"brightness": 0.7}
    base.update(params)
    return {"name": name, "category": CATEGORY_STATIC, "mode": mode, "params": base}


def _scene(name, mode, speed, palette, brightness=80):
    return {
        "name": name,
        "category": CATEGORY_SCENE,
        "mode": "scene",
        "params": {
            "mode": mode,
            "speed": speed,
            "brightness": brightness,
            "palette": palette,
        },
    }


_BUILTIN = [
    # ------------------------------------------------------------------ #
    # Ambilight (10)
    # ------------------------------------------------------------------ #
    _ambi("Кино", "ambilight_2z", smoothing=0.10, brightness=0.5,
          saturation_boost=1.05, dark_threshold=0.14, min_brightness=0.05,
          capture_fps=5, ble_fps=15, sample_step=56),
    _ambi("Игры", "ambilight_1z", smoothing=0.35, brightness=0.8,
          saturation_boost=1.20, capture_fps=12, ble_fps=24, sample_step=40),
    _ambi("Шутеры", "ambilight_2z", smoothing=0.45, brightness=0.85,
          saturation_boost=1.25, dark_threshold=0.10, capture_fps=10,
          ble_fps=22, sample_step=36),
    _ambi("Ночной просмотр", "ambilight_1z", smoothing=0.08, brightness=0.30,
          saturation_boost=1.0, dark_threshold=0.18, min_brightness=0.03,
          capture_fps=5, ble_fps=14, sample_step=56),
    _ambi("Аниме / Мультфильмы", "ambilight_1z", smoothing=0.25,
          brightness=0.70, saturation_boost=1.35, capture_fps=9, ble_fps=20,
          sample_step=44),
    _ambi("Работа / Монитор", "ambilight_1z", smoothing=0.12, brightness=0.40,
          saturation_boost=1.0, capture_fps=4, ble_fps=12, sample_step=64),
    _ambi("Концерт / Клипы", "ambilight_2z", smoothing=0.40, brightness=0.85,
          saturation_boost=1.30, capture_fps=12, ble_fps=24, sample_step=40),
    _ambi("Фото / Дизайн", "ambilight_1z", smoothing=0.10, brightness=0.50,
          saturation_boost=0.95, dark_threshold=0.10, capture_fps=5,
          ble_fps=15, sample_step=52),
    _ambi("Спорт (динамика)", "ambilight_2z", smoothing=0.50, brightness=0.80,
          saturation_boost=1.20, capture_fps=14, ble_fps=26, sample_step=36),
    _ambi("Сериал вечером", "ambilight_2z", smoothing=0.14, brightness=0.45,
          saturation_boost=1.05, dark_threshold=0.16, capture_fps=5,
          ble_fps=15, sample_step=56),

    # ------------------------------------------------------------------ #
    # Static (17)
    # ------------------------------------------------------------------ #
    _static("Тёплый уют (2700K)", brightness=0.6, color_1z=[255, 180, 107]),
    _static("Нейтральный белый (4000K)", brightness=0.7, color_1z=[255, 240, 224]),
    _static("Холодный дневной (6000K)", brightness=0.7, color_1z=[224, 240, 255]),
    _static("Лампа Эдисона", brightness=0.5, color_1z=[255, 150, 40]),
    _static("Свеча", brightness=0.4, color_1z=[255, 147, 41]),
    _static("Ночник (минимум)", brightness=0.12, color_1z=[255, 180, 120]),
    _static("Фокус / Учёба", brightness=0.75, color_1z=[200, 230, 255]),
    _static("Неон-Розовый", brightness=0.8, color_1z=[255, 20, 147]),
    _static("Кибер-Голубой", brightness=0.8, color_1z=[0, 220, 255]),
    _static("Изумруд", brightness=0.7, color_1z=[0, 200, 120]),
    _static("Глубокий фиолетовый", brightness=0.7, color_1z=[120, 0, 190]),
    _static("Красный акцент", brightness=0.7, color_1z=[255, 40, 40]),
    _static("Чисто белый", brightness=0.9, color_1z=[255, 255, 255]),
    _static("Закатный градиент", mode="static_2z", brightness=0.7,
            top_2z=[255, 140, 60], bottom_2z=[200, 30, 90]),
    _static("Океанский градиент", mode="static_2z", brightness=0.7,
            top_2z=[0, 120, 220], bottom_2z=[0, 220, 180]),
    _static("Киберпанк градиент", mode="static_2z", brightness=0.7,
            top_2z=[255, 0, 120], bottom_2z=[0, 220, 255]),
    _static("Лесной градиент", mode="static_2z", brightness=0.7,
            top_2z=[60, 160, 60], bottom_2z=[20, 80, 40]),

    # ------------------------------------------------------------------ #
    # Autonomous scenes (52)
    # ------------------------------------------------------------------ #
    # Неон / Киберпанк
    _scene("Киберпанк 2077", M_GRADIENT, 40, [[255, 0, 110], [0, 220, 255], [255, 220, 0]]),
    _scene("Синтвейв", M_GRADIENT, 35, [[255, 20, 147], [120, 0, 255], [0, 200, 255]]),
    _scene("Майами 1984", M_GRADIENT, 30, [[255, 110, 180], [80, 0, 200], [0, 200, 255]]),
    _scene("Неоновый Токио", M_GRADIENT, 45, [[255, 0, 80], [255, 60, 0], [0, 220, 255]]),
    _scene("Ультрафиолет", M_BREATH, 30, [[140, 0, 255], [90, 0, 180]]),
    _scene("Лазерная дискотека", M_BLINK, 70, [[255, 0, 0], [0, 255, 0], [0, 128, 255], [255, 255, 0]]),
    _scene("Глитч", M_BLINK, 85, [[255, 0, 80], [0, 220, 255], [120, 0, 255]]),
    _scene("Плазма", M_FLOW, 50, [[255, 0, 120], [120, 0, 255], [0, 220, 255], [255, 220, 0]]),

    # Природа / Атмосфера
    _scene("Северное сияние", M_GRADIENT, 20, [[0, 255, 160], [0, 120, 255], [120, 0, 255]]),
    _scene("Океанский бриз", M_FLOW, 25, [[0, 180, 255], [0, 220, 200], [255, 255, 255]]),
    _scene("Глубокое море", M_GRADIENT, 15, [[0, 40, 120], [0, 90, 200], [0, 180, 220]]),
    _scene("Тропический лес", M_FLOW, 22, [[0, 180, 90], [40, 120, 40], [180, 220, 60]]),
    _scene("Изумрудная роща", M_BREATH, 20, [[0, 200, 120], [0, 120, 80]]),
    _scene("Осенний лес", M_GRADIENT, 25, [[180, 80, 20], [200, 120, 40], [120, 60, 20]]),
    _scene("Сакура", M_BREATH, 18, [[255, 160, 190], [255, 200, 220]]),
    _scene("Лавандовое поле", M_GRADIENT, 18, [[150, 120, 220], [200, 170, 255], [120, 90, 180]]),
    _scene("Гроза", M_BLINK, 60, [[180, 200, 255], [255, 255, 255]]),
    _scene("Рассвет", M_GRADIENT, 20, [[255, 180, 90], [255, 120, 120], [90, 140, 200]]),
    _scene("Закат", M_GRADIENT, 18, [[255, 120, 40], [220, 60, 90], [80, 40, 120]]),
    _scene("Сумерки", M_GRADIENT, 15, [[60, 60, 140], [120, 80, 180], [20, 20, 60]]),
    _scene("Золотой час", M_GRADIENT, 20, [[255, 190, 80], [255, 140, 40]]),
    _scene("Звёздная ночь", M_BREATH, 15, [[40, 60, 180], [120, 140, 255], [255, 255, 255]]),

    # Огонь / Тепло
    _scene("Камин", M_FLOW, 30, [[255, 80, 0], [255, 140, 20], [180, 40, 0]]),
    _scene("Костёр", M_FLOW, 40, [[255, 100, 0], [255, 180, 40], [200, 60, 0]]),
    _scene("Лава", M_FLOW, 35, [[255, 40, 0], [255, 120, 0], [120, 0, 0]]),
    _scene("Вулкан", M_GRADIENT, 28, [[255, 60, 0], [180, 0, 0], [60, 0, 0]]),
    _scene("Тёплое дыхание", M_BREATH, 22, [[255, 170, 80], [255, 120, 40]]),
    _scene("Мёд и янтарь", M_FLOW, 20, [[255, 190, 60], [200, 120, 20]]),
    _scene("Кофейня", M_GRADIENT, 15, [[120, 80, 40], [180, 120, 60], [80, 50, 20]]),
    _scene("Свечной свет", M_BREATH, 18, [[255, 150, 60], [255, 110, 20]]),

    # Радуга / Вечеринка
    _scene("Классическая радуга", M_RAINBOW, 50, MULTI),
    _scene("Медленная радуга", M_RAINBOW, 20, MULTI),
    _scene("Пастельная радуга", M_RAINBOW, 30, [[255, 170, 200], [170, 220, 255], [200, 255, 190], [255, 230, 170]]),
    _scene("Диско", M_BLINK, 75, [[255, 0, 255], [0, 255, 255], [255, 255, 0], [255, 0, 0]]),
    _scene("Рейв", M_JUMP, 90, MULTI),
    _scene("Стробоскоп (мягкий)", M_BLINK, 55, [[255, 255, 255], [200, 200, 255]]),
    _scene("Карнавал", M_JUMP, 60, [[255, 0, 80], [255, 200, 0], [0, 220, 255], [0, 200, 90]]),
    _scene("Конфетти", M_BLINK, 65, MULTI),

    # Релакс / Сон
    _scene("Ночное дыхание", M_BREATH, 12, [[40, 60, 140], [90, 120, 200]]),
    _scene("Медитация", M_GRADIENT, 10, [[120, 90, 180], [90, 140, 200], [140, 120, 200]]),
    _scene("Лунный свет", M_BREATH, 14, [[180, 200, 255], [120, 150, 220]]),
    _scene("Облака", M_GRADIENT, 15, [[200, 210, 255], [255, 255, 255], [160, 180, 255]]),
    _scene("Мятная прохлада", M_GRADIENT, 18, [[120, 255, 200], [80, 200, 180]]),
    _scene("Нежный персик", M_BREATH, 16, [[255, 180, 150], [255, 210, 180]]),
    _scene("Лаунж", M_FLOW, 20, [[160, 80, 200], [60, 120, 220], [240, 120, 160]]),

    # Игровые / Тематические
    _scene("Матрица", M_FLOW, 45, [[0, 255, 80], [0, 180, 60], [0, 255, 0]]),
    _scene("Портал", M_GRADIENT, 30, [[255, 120, 0], [0, 160, 255]]),
    _scene("Звёздные войны", M_GRADIENT, 28, [[255, 0, 0], [255, 255, 255], [0, 60, 255]]),
    _scene("Хэллоуин", M_BLINK, 45, [[255, 120, 0], [120, 0, 180]]),
    _scene("Новый год / Рождество", M_JUMP, 55, [[255, 0, 0], [0, 180, 80], [255, 215, 0]]),
    _scene("Лёд и Пламя", M_GRADIENT, 35, [[0, 180, 255], [255, 60, 0]]),
    _scene("Космос / Туманность", M_GRADIENT, 15, [[90, 40, 180], [0, 120, 220], [255, 120, 180]]),
]


def _slug(name: str) -> str:
    out = []
    for ch in name.lower():
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != "_":
            out.append("_")
    return "".join(out).strip("_")


def _build() -> list[dict]:
    result = []
    counters = {CATEGORY_AMBI: 0, CATEGORY_STATIC: 0, CATEGORY_SCENE: 0}
    for item in _BUILTIN:
        cat = item["category"]
        counters[cat] += 1
        preset = dict(item)
        preset["id"] = f"builtin_{cat}_{counters[cat]:02d}"
        preset["builtin"] = True
        preset["slug"] = _slug(item["name"])
        result.append(preset)
    return result


BUILTIN_PRESETS: list[dict] = _build()


def builtin_ids() -> set[str]:
    return {p["id"] for p in BUILTIN_PRESETS}
