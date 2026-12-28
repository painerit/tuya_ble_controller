"""BLE & Ambilight worker.

Runs in its **own** ``threading.Thread`` with a clean ``asyncio.run()`` event
loop (never ``qasync``). Communication:

* UI -> Worker: thread-safe commands posted onto an ``asyncio.Queue`` via
  ``loop.call_soon_threadsafe(...)``.
* Worker -> UI: Qt signals emitted from the worker thread.

Connection hardening (Windows ``bleak``/WinRT + ``tuya_ble``):

1. **Targeted scan** instead of a blind ``discover(timeout=8)`` - a
   ``BleakScanner(detection_callback=...)`` + ``asyncio.Event`` stops the moment
   the target ``BLE_ADDR`` advertises, then waits ``SCAN_SETTLE`` before GATT.
2. **Hard handshake timeout** - ``initialize()`` + connect + ``update()`` run
   under ``asyncio.wait_for(timeout=HANDSHAKE_TIMEOUT)`` so WinRT cannot stall
   for 40-45 s. On failure the session is force-closed and a growing backoff
   (1.5 -> 3 -> 5 -> 8 -> 10 s) is applied; success resets it.
3. **Fresh device per attempt** - a new ``TuyaBLEDevice`` is rebuilt every try
   from the fresh ``ble_device`` / advertisement.
4. **Strict silence until init is done** - one ``asyncio.Lock`` guards every
   device op; the status only flips to ``connected`` and commands are only
   written after ``initialize()``+``update()`` + ``POST_INIT_PAUSE``. UI changes
   during connect just update in-memory desired state and are applied once.

Hard rule: local parameter changes never send ``DP 2`` and never reconnect;
``DP 2`` is only sent on a real ``colour`` <-> ``scene`` change or right after
(re)connecting.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass

from PySide6.QtCore import QObject, Signal

from src.engine.color_math import rgb_hs_for_scene, rgb_to_tuya_hsv
from src.engine.screen_capture import ScreenCapture
from src.protocol.reconnect import (
    HANDSHAKE_TIMEOUT,
    POST_INIT_PAUSE,
    SCAN_SETTLE,
    SCAN_TIMEOUT,
    Backoff,
    InitGate,
    matches_address,
)
from src.protocol.tuya_packets import (
    MODE_COLOUR,
    MODE_SCENE,
    SCENE_GRADIENT,
    build_dreamlight_scene,
    build_mode,
    build_paint_hsv,
    build_paint_zones,
    build_power,
    build_v4_dp,
    DP_PAINT,
    DP_SCENE,
    DP_TYPE_RAW,
)

log = logging.getLogger("tuya_ble_worker")

# Consecutive send failures before we treat the link as dead and reconnect.
MAX_SEND_ERRORS = 3
# Ambient loop idle tick when not in ambilight mode (command responsiveness).
IDLE_TICK = 0.05


class _Shutdown(Exception):
    """Raised to abort a long await promptly when shutdown was requested."""


# --------------------------------------------------------------------------- #
# Command objects (posted from the UI thread)
# --------------------------------------------------------------------------- #

@dataclass
class CmdPower:
    on: bool


@dataclass
class CmdMode:
    mode: str


@dataclass
class CmdUpdateConfig:
    snapshot: dict


@dataclass
class CmdApplyStatic:
    pass


@dataclass
class CmdApplyScene:
    pass


@dataclass
class CmdReconnect:
    pass


@dataclass
class CmdSleep:
    power_off: bool


@dataclass
class CmdWake:
    pass


@dataclass
class CmdRefreshCapture:
    pass


@dataclass
class CmdShutdown:
    pass


# --------------------------------------------------------------------------- #
# Transport resolution (the ShonP40/Tuya-BLE fork, vendored)
# --------------------------------------------------------------------------- #

class TransportUnavailable(RuntimeError):
    pass


def _import_transport():
    errors = []
    for module in ("tuya_ble", "vendor.tuya_ble"):
        try:
            mod = __import__(module, fromlist=["TuyaBLEDevice"])
            const = __import__(module + ".const", fromlist=["TuyaBLECode"])
            return (
                mod.TuyaBLEDevice,
                mod.TuyaBLEDeviceCredentials,
                const.TuyaBLECode,
            )
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{module}: {exc}")
    raise TransportUnavailable(
        "tuya_ble (ShonP40/Tuya-BLE fork) not available - " + "; ".join(errors)
    )


class _StaticCredentialsManager:
    """Feeds the fork fixed credentials sourced from ``.env``."""

    def __init__(self, credentials) -> None:
        self._credentials = credentials

    async def get_device_credentials(self, address, force_update=False, save_data=False):
        return self._credentials


class BleConnector:
    """Targeted scan + handshake + clean disconnect around the fork's device."""

    def __init__(self, device_config) -> None:
        self.cfg = device_config
        self.connect_timeout = HANDSHAKE_TIMEOUT
        (
            self._DeviceCls,
            self._CredCls,
            self.TuyaBLECode,
        ) = _import_transport()

    def _credentials(self):
        cfg = self.cfg
        return _StaticCredentialsManager(
            self._CredCls(
                uuid=cfg.uuid or cfg.device_id,
                local_key=cfg.local_key,
                device_id=cfg.device_id,
                category=cfg.category,
                product_id=cfg.product_id,
                device_name=cfg.device_name,
                product_model=cfg.product_model,
                product_name=None,
            )
        )

    async def scan(self, timeout: float = SCAN_TIMEOUT):
        """Targeted scan: return (ble_device, adv) for ``BLE_ADDR`` ASAP.

        Stops the scanner the instant a fresh advertisement from the target is
        seen, then settles briefly so the Windows BT adapter is free for the
        GATT handshake.
        """
        from bleak import BleakScanner

        target = self.cfg.ble_addr
        found: dict = {}
        detected = asyncio.Event()

        def _on_detect(device, adv) -> None:
            try:
                if matches_address(getattr(device, "address", None), target):
                    found["device"] = device
                    found["adv"] = adv
                    detected.set()
            except Exception:  # noqa: BLE001
                pass

        scanner = BleakScanner(detection_callback=_on_detect)
        started = time.monotonic()
        try:
            await scanner.start()
        except Exception as exc:  # noqa: BLE001
            raise TransportUnavailable(f"не удалось запустить BLE-сканер: {exc}")
        try:
            await asyncio.wait_for(detected.wait(), timeout)
        except asyncio.TimeoutError:
            raise TransportUnavailable(
                f"устройство {target} не найдено за {timeout:.0f}s"
            )
        finally:
            try:
                await scanner.stop()
            except Exception:  # noqa: BLE001
                pass
        await asyncio.sleep(SCAN_SETTLE)
        log.info(
            "target %s found in %.2fs; adapter settled %.2fs",
            target, time.monotonic() - started, SCAN_SETTLE,
        )
        return found.get("device"), found.get("adv")

    def build_device(self, ble_device, adv):
        """Rebuild a fresh device object for one attempt."""
        return self._DeviceCls(self._credentials(), ble_device, adv)

    async def handshake(self, device) -> float:
        """initialize() + connect/pair, hard-capped at ``connect_timeout``.

        ``update()`` (FUN_SENDER_DEVICE_STATUS) is NOT part of the critical
        path: some devices stop advertising / refuse new links right after it,
        so it is only done best-effort later (see ``BleWorker.refresh_on_connect``).
        """
        started = time.monotonic()

        async def _connect_sequence() -> None:
            await device.initialize()
            await device._ensure_connected()

        await asyncio.wait_for(_connect_sequence(), timeout=self.connect_timeout)
        log.info("handshake: initialize+connect+pair OK in %.2fs",
                 time.monotonic() - started)
        return time.monotonic() - started

    async def disconnect(self, device) -> None:
        for method in ("stop", "soft_disconnect"):
            fn = getattr(device, method, None)
            if fn is None:
                continue
            try:
                await fn()
                return
            except Exception:  # noqa: BLE001
                continue


# --------------------------------------------------------------------------- #
# Worker
# --------------------------------------------------------------------------- #

class BleWorker(QObject):
    status_changed = Signal(str)
    connected_changed = Signal(bool)
    preview_updated = Signal(tuple, tuple)
    power_changed = Signal(bool)
    error_occurred = Signal(str)

    def __init__(self, device_config, state, startup_delay: float = 0.0) -> None:
        super().__init__()
        self.cfg = device_config
        self.state = state
        self.startup_delay = max(0.0, float(startup_delay))
        self.connect_timeout = HANDSHAKE_TIMEOUT
        # Optional best-effort status refresh after connecting (off by default:
        # keeping it out of the critical path avoids sticking the controller).
        self.refresh_on_connect = False

        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queue: asyncio.Queue | None = None
        self._ble_lock: asyncio.Lock | None = None
        self._shutdown_event: asyncio.Event | None = None
        self._exit_event: asyncio.Event | None = None
        self._lock = threading.Lock()
        self._pending: list = []

        self._backoff = Backoff()
        self._gate = InitGate()

        self._cfg: dict = {}
        self._want_power = bool(state.power_on)
        self._want_mode = state.mode
        self._power_on = False
        self._work_mode = None
        self._connected = False
        self._error_count = 0
        self._device = None
        self._want_reconnect = False
        self._shutdown = False
        self._restore_power_on_wake = False
        self._TuyaBLECode = None

        self._smooth_top = [0.0, 0.0, 0.0]
        self._smooth_bottom = [0.0, 0.0, 0.0]
        self._target_top = (0.0, 0.0, 0.0)
        self._target_bottom = (0.0, 0.0, 0.0)
        self._last_hsv_top: tuple[int, int, int] | None = None
        self._last_hsv_bottom: tuple[int, int, int] | None = None
        self._static_dirty = False
        self._scene_dirty = False
        self._capture = ScreenCapture()
        self._seq = 0

    # ------------------------------------------------------------------ #
    # Public thread-safe API (Qt main thread)
    # ------------------------------------------------------------------ #
    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._thread_main, name="BleWorker", daemon=True)
        self._thread.start()

    def stop(self, join: bool = True) -> None:
        """Request a clean stop and (optionally) wait for the disconnect.

        Sets the shutdown event directly on the loop thread (so an in-flight
        scan/handshake aborts promptly), then joins long enough for the worker
        to close the BLE session - otherwise the lamp controller can be left
        holding a stale link and stop advertising.
        """
        self._shutdown = True
        with self._lock:
            loop = self._loop
        if loop is not None:
            try:
                if self._shutdown_event is not None:
                    loop.call_soon_threadsafe(self._shutdown_event.set)
                if self._exit_event is not None:
                    loop.call_soon_threadsafe(self._exit_event.set)
                if self._queue is not None:
                    loop.call_soon_threadsafe(self._queue.put_nowait, CmdShutdown())
            except RuntimeError:
                pass
        else:
            self.post(CmdShutdown())
        if join and self._thread is not None:
            self._thread.join(timeout=15.0)
            if not self._thread.is_alive():
                self._thread = None

    def post(self, cmd) -> None:
        with self._lock:
            if self._loop is None:
                self._pending.append(cmd)
                return
            loop = self._loop
        try:
            loop.call_soon_threadsafe(self._queue.put_nowait, cmd)
        except RuntimeError:
            with self._lock:
                self._pending.append(cmd)

    def set_power(self, on: bool) -> None:
        self.post(CmdPower(on))

    def set_mode(self, mode: str) -> None:
        self.post(CmdMode(mode))

    def update_config(self, snapshot: dict) -> None:
        self.post(CmdUpdateConfig(dict(snapshot)))

    def apply_static(self) -> None:
        self.post(CmdApplyStatic())

    def apply_scene(self) -> None:
        self.post(CmdApplyScene())

    def reconnect(self) -> None:
        self.post(CmdReconnect())

    def on_suspend(self, power_off: bool) -> None:
        self.post(CmdSleep(power_off))

    def on_resume(self) -> None:
        self.post(CmdWake())

    def refresh_capture(self) -> None:
        """Re-enumerate monitors after a display hotplug (add/remove)."""
        self.post(CmdRefreshCapture())

    # ------------------------------------------------------------------ #
    # Thread entrypoint
    # ------------------------------------------------------------------ #
    def _thread_main(self) -> None:
        try:
            asyncio.run(self._async_main())
        except Exception as exc:  # noqa: BLE001
            self.error_occurred.emit(str(exc))

    async def _async_main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue = asyncio.Queue()
        self._ble_lock = asyncio.Lock()
        self._shutdown_event = asyncio.Event()
        self._exit_event = asyncio.Event()
        if self._shutdown:
            self._shutdown_event.set()

        with self._lock:
            pending, self._pending = self._pending, []
        for cmd in pending:
            self._queue.put_nowait(cmd)

        cmd_task = asyncio.create_task(self._command_loop(), name="cmd")
        try:
            connector = None
            try:
                connector = BleConnector(self.cfg)
                connector.connect_timeout = self.connect_timeout
                self._TuyaBLECode = connector.TuyaBLECode
            except TransportUnavailable as exc:
                log.error("transport unavailable: %s", exc)
                self.error_occurred.emit(str(exc))
                self.status_changed.emit("error")

            if connector is not None:
                await self._sleep_or_shutdown(self.startup_delay)

            while not self._shutdown:
                if connector is None:
                    await self._sleep_or_shutdown(0.5)
                    continue
                await self._connect_and_run(connector)
                if self._shutdown:
                    break
                delay = self._backoff.next()
                log.info(
                    "reconnect #%d scheduled in %.1fs", self._backoff.failures, delay
                )
                self.status_changed.emit("reconnecting")
                await self._sleep_or_shutdown(delay)
        finally:
            cmd_task.cancel()
            await asyncio.gather(cmd_task, return_exceptions=True)
            try:
                self._capture.close()
            except Exception:  # noqa: BLE001
                pass
            log.info("worker stopped")
            self.status_changed.emit("stopped")

    async def _sleep_or_shutdown(self, delay: float) -> None:
        if delay <= 0:
            return
        try:
            await asyncio.wait_for(self._shutdown_event.wait(), delay)
        except asyncio.TimeoutError:
            pass

    async def _race_shutdown(self, coro, timeout: float | None = None):
        """Await ``coro`` but abort promptly if shutdown is requested."""
        task = asyncio.ensure_future(coro)
        stop = asyncio.ensure_future(self._shutdown_event.wait())
        try:
            done, _pending = await asyncio.wait(
                {task, stop}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED
            )
        except asyncio.CancelledError:
            task.cancel()
            stop.cancel()
            await asyncio.gather(task, stop, return_exceptions=True)
            raise
        if task in done:
            stop.cancel()
            await asyncio.gather(stop, return_exceptions=True)
            return task.result()
        # Shutdown requested or timeout: drop the in-flight operation.
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        stop.cancel()
        await asyncio.gather(stop, return_exceptions=True)
        if stop in done:
            raise _Shutdown()
        raise asyncio.TimeoutError()

    # ------------------------------------------------------------------ #
    # Connection cycle
    # ------------------------------------------------------------------ #
    async def _connect_and_run(self, connector) -> None:
        device = None
        self._gate.reset()
        attempt = self._backoff.failures + 1
        started = time.monotonic()
        try:
            self.status_changed.emit("connecting")
            log.info("attempt #%d: scanning target %s", attempt, self.cfg.ble_addr)

            ble_device, adv = await self._race_shutdown(
                connector.scan(), timeout=SCAN_TIMEOUT + 2.0
            )
            if ble_device is None:
                raise TransportUnavailable("target device not advertised")

            device = connector.build_device(ble_device, adv)
            self._device = device

            log.info("attempt #%d: scanning done, handshake (timeout %.0fs)",
                     attempt, connector.connect_timeout)
            async with self._ble_lock:
                elapsed = await self._race_shutdown(
                    connector.handshake(device), timeout=connector.connect_timeout + 6.0
                )
            log.info("attempt #%d: init+update OK in %.2fs; pause %.2fs",
                     attempt, elapsed, POST_INIT_PAUSE)
            await asyncio.sleep(POST_INIT_PAUSE)
            if self._shutdown:
                return

            # Init finished -> now (and only now) we may talk to the device.
            self._backoff.reset()
            self._gate.mark_ready()
            self._connected = True
            self._error_count = 0
            self.connected_changed.emit(True)
            self.status_changed.emit("connected")
            log.info("attempt #%d: connected in %.2fs; applying desired state once",
                     attempt, time.monotonic() - started)
            if self.refresh_on_connect:
                try:
                    await asyncio.wait_for(device.update(), timeout=3.0)
                except Exception:  # noqa: BLE001
                    pass
            await self._apply_desired_state(device)
            await self._run_session(device)
        except _Shutdown:
            log.info("connect aborted (shutdown)")
        except asyncio.TimeoutError:
            log.warning("attempt #%d: HANDSHAKE TIMEOUT after %.2fs",
                        attempt, time.monotonic() - started)
            self.error_occurred.emit("Таймаут подключения к лампе")
            self.status_changed.emit("reconnecting")
        except TransportUnavailable as exc:
            log.warning("attempt #%d: transport error: %s", attempt, exc)
            self.error_occurred.emit(str(exc))
            self.status_changed.emit("reconnecting")
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("attempt #%d: connect error: %s", attempt, exc)
            self.error_occurred.emit(str(exc))
            self.status_changed.emit("reconnecting")
        finally:
            self._connected = False
            self._gate.reset()
            self.connected_changed.emit(False)
            if device is not None:
                async with self._ble_lock:
                    await connector.disconnect(device)
                log.info("attempt #%d: session closed", attempt)
            self._device = None

    async def _apply_desired_state(self, device) -> None:
        """Apply everything buffered during connect exactly once."""
        self._gate.drain()
        if self._want_power:
            await self._send_raw_payload(device, build_power(True))
            self._power_on = True
            self.power_changed.emit(True)
        # Mode/static/scene are applied by the loops on their first tick.
        self._static_dirty = True
        self._scene_dirty = True
        self._last_hsv_top = None
        self._last_hsv_bottom = None

    # ------------------------------------------------------------------ #
    # Persistent command consumer
    # ------------------------------------------------------------------ #
    async def _command_loop(self) -> None:
        while not self._shutdown:
            try:
                cmd = await self._queue.get()
            except asyncio.CancelledError:
                return
            try:
                await self._handle_command(cmd)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                log.debug("command error: %s", exc)

    def _can_send(self) -> bool:
        return self._connected and self._gate.can_send() and self._device is not None

    async def _handle_command(self, cmd) -> None:
        if isinstance(cmd, CmdShutdown):
            self._shutdown = True
            if self._shutdown_event is not None:
                self._shutdown_event.set()
            if self._exit_event is not None:
                self._exit_event.set()
        elif isinstance(cmd, CmdReconnect):
            self._want_reconnect = True
            if self._exit_event is not None:
                self._exit_event.set()
        elif isinstance(cmd, CmdPower):
            self._want_power = cmd.on
            if self._can_send():
                await self._send_raw_payload(self._device, build_power(cmd.on))
                self._power_on = cmd.on
                self.power_changed.emit(cmd.on)
                if cmd.on:
                    # Repaint the active mode right after switching back on.
                    self._static_dirty = True
                    self._scene_dirty = True
                    self._last_hsv_top = None
                    self._last_hsv_bottom = None
            else:
                # Not ready: remember it, don't touch the socket.
                self._gate.defer("power", cmd.on)
        elif isinstance(cmd, CmdMode):
            self._want_mode = cmd.mode
            self._static_dirty = True
            self._scene_dirty = True
            self._last_hsv_top = None
            self._last_hsv_bottom = None
        elif isinstance(cmd, CmdUpdateConfig):
            self._cfg = cmd.snapshot
        elif isinstance(cmd, CmdApplyStatic):
            self._static_dirty = True
        elif isinstance(cmd, CmdApplyScene):
            self._scene_dirty = True
        elif isinstance(cmd, CmdSleep):
            self._restore_power_on_wake = self._power_on
            if cmd.power_off and self._power_on and self._can_send():
                await self._send_raw_payload(self._device, build_power(False))
                self._power_on = False
                self.power_changed.emit(False)
            if self._exit_event is not None:
                self._exit_event.set()
        elif isinstance(cmd, CmdWake):
            self._want_power = self._want_power or self._restore_power_on_wake
            self._restore_power_on_wake = False
            self._want_reconnect = True
            if self._exit_event is not None:
                self._exit_event.set()
        elif isinstance(cmd, CmdRefreshCapture):
            # Monitors changed: drop the cached mss instance so the next grab
            # re-enumerates the (now different) display layout.
            try:
                self._capture.reset()
            except Exception as exc:  # noqa: BLE001
                log.debug("capture reset failed: %s", exc)

    # ------------------------------------------------------------------ #
    # Session: capture + send loops
    # ------------------------------------------------------------------ #
    async def _run_session(self, device) -> None:
        self._exit_event = asyncio.Event()
        self._want_reconnect = False
        try:
            unregister = device.register_disconnected_callback(self._on_disconnect)
        except Exception:  # noqa: BLE001
            unregister = lambda: None

        self._prime_targets()
        self._static_dirty = True
        self._scene_dirty = True

        # The capture loop always runs; it only actually grabs frames while in
        # an ambilight mode, so switching to Ambilight mid-session starts
        # capturing immediately (previously it was only started if the mode was
        # already ambilight at connect time -> "one colour, never changes").
        tasks = [
            asyncio.create_task(self._send_loop(device), name="send"),
            asyncio.create_task(self._capture_loop(), name="capture"),
        ]
        exit_wait = asyncio.create_task(self._exit_event.wait(), name="exit")
        try:
            await asyncio.wait([*tasks, exit_wait], return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            exit_wait.cancel()
            await asyncio.gather(*tasks, exit_wait, return_exceptions=True)
            try:
                unregister()
            except Exception:  # noqa: BLE001
                pass

    def _on_disconnect(self) -> None:
        self._connected = False
        if self._exit_event is not None and self._loop is not None:
            self._loop.call_soon_threadsafe(self._exit_event.set)

    async def _capture_loop(self) -> None:
        while True:
            # Only grab frames in ambilight mode; idle cheaply otherwise so a
            # later switch to Ambilight just starts working.
            if not self._is_ambilight():
                await asyncio.sleep(0.1)
                continue
            cfg = self._cfg
            fps = max(1, int(cfg.get("capture_fps", 6)))
            interval = 1.0 / fps
            start = time.monotonic()
            try:
                zone = 2 if cfg.get("zones", 2) == 2 else 1
                sample_step = int(cfg.get("sample_step", 48))
                monitor = int(cfg.get("monitor_index", 0))
                result = self._capture.capture_rgb(monitor, sample_step, zone)
                if zone == 2 and len(result) == 2:
                    self._target_top = result[0]
                    self._target_bottom = result[1]
                else:
                    self._target_top = result[0]
                    self._target_bottom = result[0]
            except Exception as exc:  # noqa: BLE001
                self.error_occurred.emit(f"capture: {exc}")
            elapsed = time.monotonic() - start
            await asyncio.sleep(max(0.0, interval - elapsed))

    async def _send_loop(self, device) -> None:
        while True:
            cfg = self._cfg
            fps = max(1, int(cfg.get("ble_fps", 18)))
            # Each ambilight/static frame writes one DP per zone, and a BLE
            # link only sustains roughly ble_fps writes per second. Scale the
            # tick so total writes stay <= ble_fps instead of zones*ble_fps;
            # otherwise the queue backs up and the lamp lags ~1-2 s behind.
            zones = int(cfg.get("zones", 2)) if (self._is_ambilight() or self._is_static()) else 1
            interval = max(1, zones) / fps
            start = time.monotonic()
            # When the lamp is switched off, stop painting entirely: a paint
            # (DP 61/DP 51) turns the strip back on, so continuing to send it
            # made the "off" button flicker the light instead of turning it off.
            if not self._want_power:
                await asyncio.sleep(interval)
                continue
            if self._is_ambilight():
                await self._tick_ambilight(device, cfg)
            elif self._is_static():
                if self._static_dirty:
                    await self._tick_static(device, cfg)
            else:
                if self._scene_dirty:
                    await self._tick_scene(device, cfg)
            elapsed = time.monotonic() - start
            await asyncio.sleep(max(0.0, interval - elapsed))

    async def _tick_ambilight(self, device, cfg) -> None:
        self._want_mode = cfg.get("mode", self._want_mode)
        smoothing = max(0.0, min(1.0, float(cfg.get("smoothing", 0.15))))
        zones = int(cfg.get("zones", 2))

        top = self._smooth(self._smooth_top, self._target_top, smoothing)
        bottom = self._smooth(self._smooth_bottom, self._target_bottom, smoothing)
        self._smooth_top, self._smooth_bottom = top, bottom

        hsv_top = self._to_hsv(top, cfg)
        hsv_bottom = self._to_hsv(bottom, cfg)

        if zones == 2:
            if not self._changed(hsv_top, self._last_hsv_top) and not self._changed(
                hsv_bottom, self._last_hsv_bottom
            ):
                self.preview_updated.emit(tuple(map(int, top)), tuple(map(int, bottom)))
                return
            await self._send_mode_colour(device)
            for payload in self._paint_payloads(hsv_top, hsv_bottom, 2):
                await self._send_raw_payload(device, payload)
            self._last_hsv_top, self._last_hsv_bottom = hsv_top, hsv_bottom
        else:
            if not self._changed(hsv_top, self._last_hsv_top):
                self.preview_updated.emit(tuple(map(int, top)), tuple(map(int, top)))
                return
            await self._send_mode_colour(device)
            for payload in self._paint_payloads(hsv_top, hsv_top, 1):
                await self._send_raw_payload(device, payload)
            self._last_hsv_top = hsv_top

        self.preview_updated.emit(tuple(map(int, top)), tuple(map(int, bottom)))

    async def _tick_static(self, device, cfg) -> None:
        zones = int(cfg.get("zones", 1))
        top_rgb = tuple(cfg.get("static_top", (255, 160, 60)))
        bottom_rgb = tuple(cfg.get("static_bottom", (255, 160, 60)))
        if zones == 1:
            bottom_rgb = top_rgb
        hsv_top = self._to_hsv(top_rgb, cfg)
        hsv_bottom = self._to_hsv(bottom_rgb, cfg)

        await self._send_mode_colour(device)
        for payload in self._paint_payloads(hsv_top, hsv_bottom, zones):
            await self._send_raw_payload(device, payload)
        self._last_hsv_top = hsv_top
        self._last_hsv_bottom = hsv_bottom
        self._static_dirty = False
        self.preview_updated.emit(self._clamp_rgb(top_rgb), self._clamp_rgb(bottom_rgb))

    async def _tick_scene(self, device, cfg) -> None:
        await self._send_mode_scene(device)
        palette = [
            self._scene_hs(c, cfg) for c in cfg.get("palette", [(255, 0, 80)])
        ] or [rgb_hs_for_scene(255, 0, 80, self._balance(cfg), cfg.get("swap_rg", True))]
        mode = int(cfg.get("scene_mode", SCENE_GRADIENT))
        speed = int(cfg.get("scene_speed", 50))
        brightness = int(cfg.get("scene_brightness", 80))
        scene = build_dreamlight_scene(
            scene_id=1, mode=mode, speed=speed, colors_hs=palette, brightness=brightness
        )
        await self._send_raw_payload(
            device, build_v4_dp(self._next_sn(), DP_SCENE, DP_TYPE_RAW, scene)
        )
        self._scene_dirty = False
        cols = [self._clamp_rgb(c) for c in cfg.get("palette", [(120, 0, 255)])][:2]
        top = cols[0] if cols else (120, 0, 255)
        bottom = cols[1] if len(cols) > 1 else top
        self.preview_updated.emit(top, bottom)

    # ------------------------------------------------------------------ #
    # Sending helpers
    # ------------------------------------------------------------------ #
    async def _send_mode_colour(self, device) -> None:
        if self._work_mode != MODE_COLOUR:
            await self._send_raw_payload(device, build_mode(MODE_COLOUR))
            self._work_mode = MODE_COLOUR

    async def _send_mode_scene(self, device) -> None:
        if self._work_mode != MODE_SCENE:
            await self._send_raw_payload(device, build_mode(MODE_SCENE))
            self._work_mode = MODE_SCENE

    async def _send_raw_payload(self, device, payload: bytes) -> None:
        # Never write to the socket before init completed.
        if not self._gate.can_send():
            return
        if self._TuyaBLECode is None:
            return
        try:
            async with self._ble_lock:
                await device._send_packet(
                    self._TuyaBLECode.FUN_SENDER_DPS_V4, payload, False
                )
            self._error_count = 0
        except Exception as exc:  # noqa: BLE001
            self._error_count += 1
            log.debug("send failed (%d): %s", self._error_count, exc)
            if self._error_count >= MAX_SEND_ERRORS:
                self.status_changed.emit("reconnecting")
                self.error_occurred.emit(f"ble send failed: {exc}")
                if self._exit_event is not None and self._loop is not None:
                    self._loop.call_soon_threadsafe(self._exit_event.set)

    # ------------------------------------------------------------------ #
    # Payload / colour helpers
    # ------------------------------------------------------------------ #
    def _paint_payloads(self, hsv_top, hsv_bottom, zones: int) -> list[bytes]:
        if zones == 2:
            values = build_paint_zones(hsv_top, hsv_bottom)
        else:
            values = [build_paint_hsv(*hsv_top)]
        return [
            build_v4_dp(self._next_sn(), DP_PAINT, DP_TYPE_RAW, value) for value in values
        ]

    def _next_sn(self) -> int:
        self._seq = (self._seq + 1) & 0xFFFFFFFF
        return self._seq

    def _to_hsv(self, rgb, cfg) -> tuple[int, int, int]:
        return rgb_to_tuya_hsv(
            rgb[0], rgb[1], rgb[2],
            brightness=float(cfg.get("brightness", 0.6)),
            min_brightness=float(cfg.get("min_brightness", 0.06)),
            dark_threshold=float(cfg.get("dark_threshold", 0.12)),
            saturation_boost=float(cfg.get("saturation_boost", 1.1)),
            color_balance=self._balance(cfg),
            swap_rg=bool(cfg.get("swap_rg", True)),
        )

    def _scene_hs(self, rgb, cfg) -> tuple[int, int]:
        return rgb_hs_for_scene(
            rgb[0], rgb[1], rgb[2],
            color_balance=self._balance(cfg),
            swap_rg=bool(cfg.get("swap_rg", True)),
        )

    @staticmethod
    def _balance(cfg) -> tuple[float, float, float]:
        cb = cfg.get("color_balance", (1.0, 0.55, 1.0))
        return (float(cb[0]), float(cb[1]), float(cb[2]))

    @staticmethod
    def _smooth(current, target, smoothing: float):
        inv = 1.0 - smoothing
        return [current[i] * inv + target[i] * smoothing for i in range(3)]

    @staticmethod
    def _changed(new, old) -> bool:
        if old is None:
            return True
        return abs(new[0] - old[0]) >= 1 or abs(new[1] - old[1]) >= 5 or abs(new[2] - old[2]) >= 4

    @staticmethod
    def _clamp_rgb(rgb) -> tuple[int, int, int]:
        return tuple(max(0, min(255, int(v))) for v in rgb[:3])

    def _is_ambilight(self) -> bool:
        return self._want_mode in ("ambilight_1z", "ambilight_2z")

    def _is_static(self) -> bool:
        return self._want_mode in ("static_1z", "static_2z")

    def _prime_targets(self) -> None:
        cfg = self._cfg
        top = tuple(cfg.get("static_top", (255, 160, 60)))
        bottom = tuple(cfg.get("static_bottom", (255, 160, 60)))
        self._target_top = top
        self._target_bottom = bottom
        # Seed the smoothing state from the static colours so the first
        # ambilight frame after a mode switch is not black.
        self._smooth_top = [float(x) for x in top]
        self._smooth_bottom = [float(x) for x in bottom]
