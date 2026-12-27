"""Unit tests for the RGB -> Tuya HSV colour pipeline (order matters!)."""

import colorsys

import pytest

from src.engine.color_math import DEFAULT_COLOR_BALANCE, rgb_hs_for_scene, rgb_to_tuya_hsv


def reference_rgb_to_tuya_hsv(
    r, g, b, brightness=0.6, min_brightness=0.06, dark_threshold=0.12,
    saturation_boost=1.1, color_balance=(1.0, 0.55, 1.0), swap_rg=True,
):
    """Independent transcription of the documented algorithm (kept in spec order)."""
    h, s, v_raw = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v_raw < dark_threshold and dark_threshold > 0:
        s *= (v_raw / dark_threshold) ** 2
    else:
        s = min(1.0, s * saturation_boost)
    v = min(1.0, max(min_brightness, v_raw) * brightness)

    r_out, g_out, b_out = colorsys.hsv_to_rgb(h, s, v)
    r_out *= color_balance[0]
    g_out *= color_balance[1]
    b_out *= color_balance[2]
    if swap_rg:
        r_out, g_out = g_out, r_out

    h_out, s_out, v_out = colorsys.rgb_to_hsv(r_out, g_out, b_out)
    return (
        int(round(h_out * 360)) % 360,
        int(round(s_out * 1000)),
        int(round(v_out * 1000)),
    )


def buggy_balance_first(
    r, g, b, brightness=0.6, min_brightness=0.06, dark_threshold=0.12,
    saturation_boost=1.1, color_balance=(1.0, 0.55, 1.0), swap_rg=True,
):
    """The wrong order: hardware calibration before darkening saturation."""
    h, s, v_raw = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    r_out, g_out, b_out = colorsys.hsv_to_rgb(h, s, v_raw)
    r_out *= color_balance[0]
    g_out *= color_balance[1]
    b_out *= color_balance[2]
    if swap_rg:
        r_out, g_out = g_out, r_out
    h, s, v_raw = colorsys.rgb_to_hsv(r_out, g_out, b_out)
    if v_raw < dark_threshold and dark_threshold > 0:
        s *= (v_raw / dark_threshold) ** 2
    else:
        s = min(1.0, s * saturation_boost)
    v = min(1.0, max(min_brightness, v_raw) * brightness)
    h_out, s_out, v_out = colorsys.rgb_to_hsv(*colorsys.hsv_to_rgb(h, s, v))
    return (
        int(round(h_out * 360)) % 360,
        int(round(s_out * 1000)),
        int(round(v_out * 1000)),
    )


@pytest.mark.parametrize(
    "rgb",
    [
        (0, 0, 0), (10, 10, 10), (255, 255, 255), (255, 0, 0), (0, 255, 0),
        (0, 0, 255), (128, 64, 32), (20, 5, 5), (200, 200, 10), (40, 40, 40),
        (17, 200, 90), (240, 120, 20),
    ],
)
def test_matches_reference_algorithm(rgb):
    assert rgb_to_tuya_hsv(*rgb) == reference_rgb_to_tuya_hsv(*rgb)


@pytest.mark.parametrize("rgb", [(20, 5, 5), (30, 8, 4), (15, 2, 2)])
def test_order_matters_on_dark_colours(rgb):
    # On a dark, saturated pixel the two orders must disagree; our function
    # follows the documented (darken-then-calibrate) order.
    correct = rgb_to_tuya_hsv(*rgb)
    wrong = buggy_balance_first(*rgb)
    assert correct != wrong
    assert correct == reference_rgb_to_tuya_hsv(*rgb)


def test_output_ranges():
    for r in range(0, 256, 37):
        for g in range(0, 256, 53):
            for b in range(0, 256, 61):
                h, s, v = rgb_to_tuya_hsv(r, g, b)
                assert 0 <= h <= 359
                assert 0 <= s <= 1000
                assert 0 <= v <= 1000


def test_min_brightness_floor():
    # A pure black pixel must not drop below min_brightness * brightness.
    h, s, v = rgb_to_tuya_hsv(0, 0, 0, brightness=0.6, min_brightness=0.06)
    assert v == int(round(0.06 * 0.6 * 1000))


def test_brightness_scales_value():
    dim = rgb_to_tuya_hsv(255, 255, 255, brightness=0.25, min_brightness=0.0)[2]
    bright = rgb_to_tuya_hsv(255, 255, 255, brightness=0.9, min_brightness=0.0)[2]
    assert bright > dim


def test_swap_rg_changes_output():
    with_swap = rgb_to_tuya_hsv(200, 80, 40, swap_rg=True)
    without = rgb_to_tuya_hsv(200, 80, 40, swap_rg=False)
    assert with_swap != without


def test_color_balance_affects_green():
    balanced = rgb_to_tuya_hsv(0, 255, 0, color_balance=(1.0, 0.55, 1.0), swap_rg=False)
    neutral = rgb_to_tuya_hsv(0, 255, 0, color_balance=(1.0, 1.0, 1.0), swap_rg=False)
    assert balanced != neutral


def test_default_color_balance_constant():
    assert DEFAULT_COLOR_BALANCE == (1.0, 0.55, 1.0)
    assert rgb_to_tuya_hsv(120, 200, 60, color_balance=DEFAULT_COLOR_BALANCE) == \
        rgb_to_tuya_hsv(120, 200, 60)


def test_scene_hs_ranges_and_swap():
    h, s = rgb_hs_for_scene(255, 0, 0)
    assert 0 <= h <= 359
    assert 0 <= s <= 100
    assert rgb_hs_for_scene(255, 0, 0, swap_rg=True) != rgb_hs_for_scene(
        255, 0, 0, swap_rg=False
    )
