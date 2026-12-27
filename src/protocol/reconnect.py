"""Connection-stability helpers for the BLE worker.

Pure asyncio / stdlib only - no Qt, no bleak, no tuya_ble - so it can be unit
tested without any hardware, a display, or the vendored fork.
"""

from __future__ import annotations

import asyncio
import time

# --- timing / retry constants (seconds) ------------------------------------
SCAN_TIMEOUT = 9.0          # per-attempt targeted scan budget (<= 10 s)
SCAN_SETTLE = 0.3           # pause after scanner.stop() to free the WinRT adapter
HANDSHAKE_TIMEOUT = 12.0    # initialize() + connect + update() hard cap
POST_INIT_PAUSE = 0.5       # silence after init before first command
STARTUP_WARMUP = 5.0        # autostart: let the Windows BT stack come up

# Backoff ladder: 1.5 -> 3 -> 5 -> 8 -> 10 (cap).
DEFAULT_BACKOFF = (1.5, 3.0, 5.0, 8.0)
BACKOFF_CAP = 10.0


def matches_address(address: str | None, target: str | None) -> bool:
    """Case/whitespace-insensitive BLE address comparison."""
    if not address or not target:
        return False
    norm = lambda s: s.strip().replace(":", "").lower()  # noqa: E731
    return norm(address) == norm(target)


class Backoff:
    """Growing reconnect delay with a hard cap."""

    def __init__(self, steps=DEFAULT_BACKOFF, cap: float = BACKOFF_CAP) -> None:
        self._steps = list(steps)
        self._cap = cap
        self._attempt = 0

    @property
    def failures(self) -> int:
        return self._attempt

    def next(self) -> float:
        """Return the delay for the next retry and advance the ladder."""
        if self._attempt < len(self._steps):
            delay = self._steps[self._attempt]
        else:
            delay = self._cap
        self._attempt += 1
        return min(self._cap, delay)

    def reset(self) -> None:
        """Called after a successful connection."""
        self._attempt = 0


async def perform_handshake(device, timeout: float = HANDSHAKE_TIMEOUT, connect=None) -> float:
    """Run the full device handshake under a hard timeout.

    ``initialize()`` -> optional ``connect()`` wiring -> ``update()``. If the
    WinRT stack hangs, ``asyncio.wait_for`` aborts it instead of stalling for
    40-45 s. Returns the elapsed seconds.
    """
    async def _sequence() -> None:
        await device.initialize()
        if connect is not None:
            await connect()
        await device.update()

    started = time.monotonic()
    await asyncio.wait_for(_sequence(), timeout)
    return time.monotonic() - started


class InitGate:
    """Buffers desired-state changes made before the device is ready.

    Commands that arrive during connect/reconnect must not touch the socket.
    They update the in-memory desired state instead; :meth:`drain` yields them
    once, right after initialisation completes.
    """

    def __init__(self) -> None:
        self._ready = False
        self._pending: dict = {}

    @property
    def ready(self) -> bool:
        return self._ready

    def can_send(self) -> bool:
        return self._ready

    def reset(self) -> None:
        self._ready = False
        self._pending.clear()

    def defer(self, key: str, value) -> None:
        if not self._ready:
            self._pending[key] = value

    def mark_ready(self) -> None:
        self._ready = True

    def drain(self) -> dict:
        pending = dict(self._pending)
        self._pending.clear()
        return pending
