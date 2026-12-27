"""Tests for connection-stability helpers (timeout, backoff, init gating)."""

import asyncio

import pytest

from src.protocol.reconnect import (
    BACKOFF_CAP,
    HANDSHAKE_TIMEOUT,
    Backoff,
    InitGate,
    matches_address,
    perform_handshake,
)


class FakeDevice:
    """Minimal async device stand-in for the handshake sequence."""

    def __init__(self, init_delay=0.0, update_delay=0.0, connect_delay=0.0) -> None:
        self.init_delay = init_delay
        self.update_delay = update_delay
        self.connect_delay = connect_delay
        self.calls = []

    async def initialize(self):
        self.calls.append("initialize")
        await asyncio.sleep(self.init_delay)

    async def update(self):
        self.calls.append("update")
        await asyncio.sleep(self.update_delay)

    async def connect(self):
        self.calls.append("connect")
        await asyncio.sleep(self.connect_delay)


# --------------------------------------------------------------------------- #
# 2. Hard handshake timeout
# --------------------------------------------------------------------------- #

def test_handshake_times_out_fast():
    device = FakeDevice(init_delay=0.2, update_delay=0.2)
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(perform_handshake(device, timeout=0.05))
    # The fake got partway through, but the whole sequence was aborted.
    assert "initialize" in device.calls


def test_handshake_completes_and_runs_connect():
    device = FakeDevice(init_delay=0.0, update_delay=0.0, connect_delay=0.0)
    elapsed = asyncio.run(
        perform_handshake(device, timeout=HANDSHAKE_TIMEOUT, connect=device.connect)
    )
    assert device.calls == ["initialize", "connect", "update"]
    assert elapsed >= 0.0


def test_handshake_default_timeout_is_12s():
    assert HANDSHAKE_TIMEOUT == 12.0


# --------------------------------------------------------------------------- #
# 2. Backoff ladder + reset
# --------------------------------------------------------------------------- #

def test_backoff_ladder_sequence_and_cap():
    backoff = Backoff()
    assert [backoff.next() for _ in range(6)] == [1.5, 3.0, 5.0, 8.0, 10.0, 10.0]
    assert backoff.failures == 6


def test_backoff_reset_on_success():
    backoff = Backoff()
    backoff.next()  # 1.5
    backoff.next()  # 3.0
    backoff.reset()
    assert backoff.failures == 0
    assert backoff.next() == 1.5
    assert backoff.next() == 3.0


def test_backoff_cap_is_ten_seconds():
    assert BACKOFF_CAP == 10.0
    backoff = Backoff()
    for _ in range(20):
        delay = backoff.next()
    assert delay == BACKOFF_CAP


# --------------------------------------------------------------------------- #
# 3. Ignore commands until initialised (InitGate)
# --------------------------------------------------------------------------- #

def test_gate_blocks_sends_until_ready():
    gate = InitGate()
    assert not gate.can_send()
    assert not gate.ready


def test_gate_defers_and_drains_once():
    gate = InitGate()
    gate.defer("power", True)
    gate.defer("mode", "scene")
    # Still not ready: nothing is applied yet.
    assert not gate.can_send()
    gate.mark_ready()
    assert gate.can_send()
    assert gate.drain() == {"power": True, "mode": "scene"}
    # Applied exactly once.
    assert gate.drain() == {}


def test_gate_ignores_defer_after_ready():
    gate = InitGate()
    gate.mark_ready()
    gate.defer("power", True)
    assert gate.drain() == {}


def test_gate_reset_closes_sends_again():
    gate = InitGate()
    gate.mark_ready()
    gate.defer("power", True)
    gate.reset()
    assert not gate.can_send()
    assert gate.drain() == {}


# --------------------------------------------------------------------------- #
# 1. Targeted-scan address matching
# --------------------------------------------------------------------------- #

@pytest.mark.parametrize(
    "addr, target, expected",
    [
        ("AA:BB:CC:DD:EE:FF", "aa:bb:cc:dd:ee:ff", True),
        ("aa:bb:cc:dd:ee:ff", "AA:BB:CC:DD:EE:FF", True),
        ("AABBCCDDEEFF", "AA:BB:CC:DD:EE:FF", True),
        ("AA:BB:CC:DD:EE:FF", " AA:BB:CC:DD:EE:FF ", True),
        ("AA:BB:CC:DD:EE:00", "AA:BB:CC:DD:EE:FF", False),
        (None, "AA:BB:CC:DD:EE:FF", False),
        ("AA:BB:CC:DD:EE:FF", None, False),
    ],
)
def test_matches_address(addr, target, expected):
    assert matches_address(addr, target) is expected
