"""Unit tests for the pure packet builders (DP 1, 2, 51, 61)."""

import struct

from src.protocol.tuya_packets import (
    DP_MODE,
    DP_PAINT,
    DP_POWER,
    DP_SCENE,
    DP_TYPE_BOOL,
    DP_TYPE_ENUM,
    DP_TYPE_RAW,
    LOWER_SEGMENTS,
    MODE_COLOUR,
    MODE_SCENE,
    SEGMENT_COUNT,
    UPPER_SEGMENTS,
    build_dreamlight_scene,
    build_mode,
    build_paint_hsv,
    build_paint_segments,
    build_paint_zones,
    build_power,
    build_v4_dp,
)


def test_build_v4_dp_layout():
    payload = build_v4_dp(7, 61, 0, b"\xAA\xBB")
    # >I B B B H  -> sn, reserved, dp_id, dp_type, length
    assert payload == struct.pack(">IBBBH", 7, 0, 61, 0, 2) + b"\xAA\xBB"
    assert len(payload) == 9 + 2


def test_build_v4_dp_rejects_bad_input():
    import pytest

    with pytest.raises(ValueError):
        build_v4_dp(-1, 1, 1, b"\x00")
    with pytest.raises(ValueError):
        build_v4_dp(0, 256, 1, b"\x00")


def test_dp1_power():
    on = build_power(True)
    off = build_power(False)
    assert on == struct.pack(">IBBBH", 0, 0, DP_POWER, DP_TYPE_BOOL, 1) + b"\x01"
    assert off == struct.pack(">IBBBH", 0, 0, DP_POWER, DP_TYPE_BOOL, 1) + b"\x00"


def test_dp2_mode():
    colour = build_mode(MODE_COLOUR)
    scene = build_mode(MODE_SCENE)
    assert colour == struct.pack(">IBBBH", 0, 0, DP_MODE, DP_TYPE_ENUM, 1) + b"\x01"
    assert scene == struct.pack(">IBBBH", 0, 0, DP_MODE, DP_TYPE_ENUM, 1) + b"\x02"


def test_dp2_rejects_unknown_mode():
    import pytest

    with pytest.raises(ValueError):
        build_mode(3)


def test_segment_constants():
    assert SEGMENT_COUNT == 20
    assert LOWER_SEGMENTS == list(range(0, 10))
    assert UPPER_SEGMENTS == list(range(10, 20))


def test_dp61_fill_1z():
    payload = build_paint_hsv(120, 1000, 500)
    assert payload[:5] == b"\x00\x01\x00\x14\x00"
    assert payload[5:] == struct.pack(">HHH", 120, 1000, 500)
    assert len(payload) == 5 + 6


def test_dp61_segments_2z():
    segments = list(range(0, 10))
    payload = build_paint_segments(200, 800, 400, segments)
    assert payload[:5] == b"\x00\x01\x00\x14\x01"
    assert payload[5:11] == struct.pack(">HHH", 200, 800, 400)
    # count byte, then the segment indices
    assert payload[11] == 10
    assert payload[12:22] == bytes(segments)


def test_dp61_segments_rejects_empty():
    import pytest

    with pytest.raises(ValueError):
        build_paint_segments(0, 0, 0, [])


def test_dp61_zones_are_two_separate_values():
    top = (10, 500, 700)
    bottom = (200, 600, 300)
    values = build_paint_zones(top, bottom)
    # Two zones need two separate DP 61 values (one HSV each), not one merged
    # blob - otherwise the firmware only reads the first group.
    assert values == [
        build_paint_segments(*top, UPPER_SEGMENTS),
        build_paint_segments(*bottom, LOWER_SEGMENTS),
    ]
    assert len(values) == 2
    assert values[0] != values[1]
    # Each value carries exactly one segment group: count byte + N indices.
    assert values[0][11] == len(UPPER_SEGMENTS)
    assert values[1][11] == len(LOWER_SEGMENTS)


def test_dp51_scene_header_is_9_bytes():
    colors = [(0, 100), (120, 80), (240, 60)]
    payload = build_dreamlight_scene(1, 6, 50, colors, brightness=80)
    header = payload[:9]
    brightness = 80
    assert header == struct.pack(">BBBBBBBBB", 1, 1, 6, 50, 50, 0xE0, 0, 0, brightness)
    assert len(header) == 9
    # palette: one (H, S) pair per colour: >HB
    assert len(payload) == 9 + 3 * 3
    assert payload[9:12] == struct.pack(">HB", 0, 100)


def test_dp51_scene_palette_encoding():
    colors = [(359, 100), (180, 50)]
    payload = build_dreamlight_scene(2, 10, 25, colors, brightness=70, flags=0xE0)
    palette = payload[9:]
    assert palette == struct.pack(">HB", 359, 100) + struct.pack(">HB", 180, 50)
