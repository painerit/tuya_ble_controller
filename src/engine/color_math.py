"""RGB -> Tuya HSV colour correction.

The order of operations here is critical and must not be rearranged. If the
hardware ``color_balance`` is applied *before* darkening the saturation on dark
scenes, neutral greys drift green. Keep the three stages exactly as they are.
"""

from __future__ import annotations

import colorsys

# Sensible defaults matching the reference implementation.
DEFAULT_COLOR_BALANCE: tuple[float, float, float] = (1.0, 0.55, 1.0)


def rgb_to_tuya_hsv(
    r: float,
    g: float,
    b: float,
    brightness: float = 0.6,
    min_brightness: float = 0.06,
    dark_threshold: float = 0.12,
    saturation_boost: float = 1.1,
    color_balance: tuple[float, float, float] = DEFAULT_COLOR_BALANCE,
    swap_rg: bool = True,
) -> tuple[int, int, int]:
    """Convert an RGB sample (0..255) to a Tuya ``(H, S, V)`` triple.

    ``H: 0..359``, ``S: 0..1000``, ``V: 0..1000``.
    """

    # --- Stage 1: screen-space processing (before strip calibration) --------
    h, s, v_raw = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if v_raw < dark_threshold and dark_threshold > 0:
        # Fade out saturation in dark scenes so near-black stays neutral.
        s *= (v_raw / dark_threshold) ** 2
    else:
        s = min(1.0, s * saturation_boost)
    v = min(1.0, max(min_brightness, v_raw) * brightness)

    # --- Stage 2: strip hardware calibration (white balance + GRB swap) -----
    r_out, g_out, b_out = colorsys.hsv_to_rgb(h, s, v)
    r_out *= color_balance[0]
    g_out *= color_balance[1]
    b_out *= color_balance[2]
    if swap_rg:
        r_out, g_out = g_out, r_out

    # --- Stage 3: final HSV for Tuya ---------------------------------------
    h_out, s_out, v_out = colorsys.rgb_to_hsv(r_out, g_out, b_out)
    return (
        int(round(h_out * 360)) % 360,
        int(round(s_out * 1000)),
        int(round(v_out * 1000)),
    )


def rgb_hs_for_scene(
    r: float,
    g: float,
    b: float,
    color_balance: tuple[float, float, float] = DEFAULT_COLOR_BALANCE,
    swap_rg: bool = True,
) -> tuple[int, int]:
    """Convert an RGB colour to the ``(H, S)`` pair used by DP 51 palettes.

    Scene palettes carry ``h: 0..359`` and ``s: 0..100`` (percent). The strip is
    GRB, so the same white-balance + swap used for painting is applied first,
    then the result is reduced back to ``H``/``S``.
    """
    h, s, v = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    r_out, g_out, b_out = colorsys.hsv_to_rgb(h, s, v)
    r_out *= color_balance[0]
    g_out *= color_balance[1]
    b_out *= color_balance[2]
    if swap_rg:
        r_out, g_out = g_out, r_out
    h_out, s_out, _ = colorsys.rgb_to_hsv(r_out, g_out, b_out)
    return int(round(h_out * 360)) % 360, int(round(s_out * 100))
