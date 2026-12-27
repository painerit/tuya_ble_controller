"""Pure packet builders for the Tuya BLE V4 protocol.

The device speaks Tuya BLE V4 (``TuyaBLECode.FUN_SENDER_DPS_V4``) over the
``FD50`` GATT channel. Everything here is side-effect free: build the payload
bytes, let :mod:`src.protocol.ble_worker` frame and send them.

Device facts (verified against ``项目37-PCB_321P9-V1.0``):

* 20 addressable segments (``0x14``).
* Parameter ``DP 1``  (``dp_type=1``): power on/off.
* Parameter ``DP 2``  (``dp_type=4``): work mode, ``1=colour``, ``2=scene``.
  A ``DP 61`` paint requires ``DP 2 = colour``; a ``DP 51`` scene requires
  ``DP 2 = scene``.
* Parameter ``DP 5`` and ``DP 8`` are ignored by the firmware - do not use.
* Parameter ``DP 51`` (``dp_type=0``): autonomous scene stored in controller
  RAM. Strict 9-byte header.
* Parameter ``DP 61`` (``dp_type=0``): paint HSV, whole strip or segments.
"""

from __future__ import annotations

import struct
from typing import Iterable

# ---------------------------------------------------------------------------
# Tuya DP ids and value types
# ---------------------------------------------------------------------------

DP_POWER = 1
DP_MODE = 2
DP_SCENE = 51
DP_PAINT = 61

DP_TYPE_RAW = 0
DP_TYPE_BOOL = 1
DP_TYPE_ENUM = 4

# Work modes for DP 2
MODE_COLOUR = 1
MODE_SCENE = 2

# Number of addressable segments on the strip.
SEGMENT_COUNT = 20
# Two bulbs wired in parallel: lower half 0..9, upper half 10..19.
LOWER_SEGMENTS = list(range(0, 10))
UPPER_SEGMENTS = list(range(10, 20))

# Autonomous scene animation modes (DP 51 ``mode`` field).
SCENE_JUMP = 1      # прыжок
SCENE_BREATH = 2    # дыхание
SCENE_BLINK = 3     # мигание
SCENE_FLOW = 5      # течение
SCENE_RAINBOW = 6   # радуга
SCENE_GRADIENT = 10  # плавный градиент


# ---------------------------------------------------------------------------
# V4 frame builder
# ---------------------------------------------------------------------------

def build_v4_dp(sn: int, dp_id: int, dp_type: int, value: bytes) -> bytes:
    """Assemble a single V4 DP entry (without the outer Tuya frame).

    Layout: ``>I B B B H`` = sn, reserved(0), dp_id, dp_type, value length.
    """
    if not 0 <= sn <= 0xFFFFFFFF:
        raise ValueError("sn out of range")
    if not 0 <= dp_id <= 0xFF:
        raise ValueError("dp_id out of range")
    if not 0 <= dp_type <= 0xFF:
        raise ValueError("dp_type out of range")
    value = bytes(value)
    if len(value) > 0xFFFF:
        raise ValueError("value too long")
    return struct.pack(">IBBBH", sn, 0, dp_id, dp_type, len(value)) + value


# ---------------------------------------------------------------------------
# DP 1 - power
# ---------------------------------------------------------------------------

def build_power(on: bool) -> bytes:
    """DP 1 (``dp_type=1``): power on/off."""
    return build_v4_dp(0, DP_POWER, DP_TYPE_BOOL, b"\x01" if on else b"\x00")


# ---------------------------------------------------------------------------
# DP 2 - work mode
# ---------------------------------------------------------------------------

def build_mode(mode: int) -> bytes:
    """DP 2 (``dp_type=4``): work mode enum (``1`` colour, ``2`` scene)."""
    if mode not in (MODE_COLOUR, MODE_SCENE):
        raise ValueError(f"unsupported work mode: {mode!r}")
    return build_v4_dp(0, DP_MODE, DP_TYPE_ENUM, bytes([mode]))


# ---------------------------------------------------------------------------
# DP 61 - paint (colour)
# ---------------------------------------------------------------------------

def build_paint_hsv(h: int, s: int, v: int) -> bytes:
    """DP 61 (``dp_type=0``): fill the whole strip with one HSV colour.

    ``h: 0..359``, ``s: 0..1000``, ``v: 0..1000``.
    """
    header = b"\x00\x01\x00\x14\x00"  # mode, count, start, length(20), fill
    return header + struct.pack(">HHH", h, s, v)


def build_paint_segments(h: int, s: int, v: int, segments: Iterable[int]) -> bytes:
    """DP 61 (``dp_type=0``): paint an explicit set of segments.

    ``segments`` are absolute segment indices in ``0..19``.
    """
    segs = list(segments)
    if not segs:
        raise ValueError("segments must be non-empty")
    if len(segs) > 0xFF:
        raise ValueError("too many segments")
    for seg in segs:
        if not 0 <= seg <= 0xFF:
            raise ValueError(f"segment out of range: {seg!r}")
    header = b"\x00\x01\x00\x14\x01"
    hsv = struct.pack(">HHH", h, s, v)
    return header + hsv + bytes([len(segs)] + segs)


def build_paint_zones(
    upper_hsv: tuple[int, int, int],
    lower_hsv: tuple[int, int, int],
) -> list[bytes]:
    """Build the two DP 61 values for a 2-zone paint (upper half, lower half).

    A single DP 61 value holds one HSV and one segment group, so the two zones
    must be sent as **separate** commands. Concatenating the two segment groups
    into one value makes the firmware read only the first group (upper half),
    which is why the lower zone appeared not to work.
    """
    return [
        build_paint_segments(*upper_hsv, UPPER_SEGMENTS),
        build_paint_segments(*lower_hsv, LOWER_SEGMENTS),
    ]


# ---------------------------------------------------------------------------
# DP 51 - autonomous scene
# ---------------------------------------------------------------------------

def build_dreamlight_scene(
    scene_id: int,
    mode: int,
    speed: int,
    colors_hs: list[tuple[int, int]],
    brightness: int = 80,
    flags: int = 0xE0,
) -> bytes:
    """DP 51 (``dp_type=0``): autonomous scene in controller RAM.

    Strict 9-byte header. ``speed: 1..100``, ``brightness: 1..100``,
    ``h: 0..359``, ``s: 0..100``.
    """
    if not 0 <= scene_id <= 0xFF:
        raise ValueError("scene_id out of range")
    if not 0 <= mode <= 0xFF:
        raise ValueError("mode out of range")
    speed = max(0, min(255, int(speed)))
    brightness = max(0, min(255, int(brightness)))
    flags = max(0, min(255, int(flags)))
    header = struct.pack(
        ">BBBBBBBBB", 1, scene_id, mode, speed, speed, flags, 0, 0, brightness
    )
    palette = b"".join(struct.pack(">HB", h % 360, s % 256) for h, s in colors_hs)
    return header + palette
