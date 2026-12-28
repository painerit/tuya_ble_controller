"""Zero-copy screen capture (mss + numpy).

Captures a monitor once per frame and derives one or two mean colours from it.

* 1 zone  -> mean over the whole frame.
* 2 zones -> mean of the top half (segments 10..19) and bottom half
  (segments 0..9).

The frame buffer from ``mss`` is BGRA; we slice with a stride (``sample_step``)
and flip the channels to RGB without copying the full frame.
"""

from __future__ import annotations

import numpy as np

try:  # pragma: no cover - import guard for environments without a display
    import mss
except Exception:  # noqa: BLE001
    mss = None


class ScreenCapture:
    """Thin wrapper around a reusable ``mss`` instance."""

    def __init__(self) -> None:
        self._sct = None

    def _ensure(self):
        if mss is None:
            raise RuntimeError("mss is not available in this environment")
        if self._sct is None:
            self._sct = mss.mss()
        return self._sct

    def monitors(self) -> list[dict]:
        """Return the monitor list (index 0 is the virtual full-desktop monitor)."""
        sct = self._ensure()
        return list(sct.monitors)

    def reset(self) -> None:
        """Drop the cached ``mss`` instance so monitors are re-enumerated.

        ``mss`` caches the monitor layout when the instance is created, so a
        monitor plugged/unplugged while the app runs stays invisible until the
        instance is rebuilt. Call this on a display change.
        """
        self.close()

    def close(self) -> None:
        if self._sct is not None:
            try:
                self._sct.close()
            finally:
                self._sct = None

    def capture_rgb(
        self, monitor_index: int, sample_step: int = 48, zones: int = 1
    ) -> tuple[tuple[int, int, int], ...]:
        """Capture once and return mean RGB tuples.

        Returns one tuple for ``zones == 1`` and ``(top, bottom)`` for
        ``zones == 2``. Values are ``0..255`` floats rounded to ints.
        """
        sct = self._ensure()
        monitors = sct.monitors
        if monitor_index < 0 or monitor_index >= len(monitors):
            monitor_index = 0
        monitor = monitors[monitor_index]

        step = max(1, int(sample_step))
        shot = sct.grab(monitor)
        w, h = shot.width, shot.height
        # Zero-copy view over the raw BGRA buffer.
        buf = np.frombuffer(shot.raw, dtype=np.uint8).reshape((h, w, 4))

        if zones == 2:
            half = h // 2
            top = buf[:half:step, ::step, :3]
            bottom = buf[half::step, ::step, :3]
            if top.size == 0 or bottom.size == 0:
                top = bottom = buf[::step, ::step, :3]
            return (
                self._mean_rgb(top),
                self._mean_rgb(bottom),
            )

        sample = buf[::step, ::step, :3]
        if sample.size == 0:
            sample = buf[:, :, :3]
        return (self._mean_rgb(sample),)

    @staticmethod
    def _mean_rgb(sample: np.ndarray) -> tuple[int, int, int]:
        """Mean over a BGRA-sliced array, converted to RGB (0..255 ints)."""
        if sample.size == 0:
            return (0, 0, 0)
        # Buffer is BGR(A); reverse the first three channels -> RGB.
        mean = sample.reshape(-1, 3).mean(axis=0)
        r, g, b = mean[2], mean[1], mean[0]
        return (int(round(r)), int(round(g)), int(round(b)))
