"""The real-time loop shared by the app and the command line.

    poll devices -> resolve slots -> Mapper -> quantise -> virtual pad

``step(now)`` does one iteration and is what the tests call; ``run`` paces it.
"""

from __future__ import annotations

import threading
import time
from collections import deque

from .calibration import CalibrationStore
from .mapper import Mapper, PadState
from .output import NEUTRAL, VirtualPad, to_report
from .profile import Profile

REST_TIME = 0.35        # seconds of stillness needed to trust a resting position
REST_WOBBLE = 0.03
REST_LIMIT = 0.2        # further off than this isn't "slightly off-centre"

PROBE_DELAY = 4.0       # time to switch to the game window
PROBE_SPEED = 0.02      # 2% of stick travel per second
PROBE_MAX = 0.45


def resolve_slots(profile: Profile, devices, preferred: int | None = None) -> list:
    """Pick the physical device behind each profile slot (None = not connected)."""
    hints = list(profile.devices) or [{"name_contains": profile.device_name_contains}]
    hints += [{}] * (profile.slot_count() - len(hints))
    free = list(devices)
    out: list = [None] * len(hints)

    def take(slot, dev):
        out[slot] = dev
        free.remove(dev)

    chosen = next((d for d in free if d.key == preferred), None)
    if chosen is not None:
        take(0, chosen)
    for test in (
        lambda h, d: bool(h.get("id")) and h["id"].lower() == d.vidpid,
        lambda h, d: bool(h.get("name_contains")) and h["name_contains"].lower() in d.name.lower(),
    ):
        for i, h in enumerate(hints):
            if out[i] is None:
                dev = next((d for d in free if test(h, d)), None)
                if dev is not None:
                    take(i, dev)
    # only the main slot may fall back to "whatever is plugged in"; guessing for
    # the others would, say, put the throttle on somebody's pedals
    if out[0] is None and free:
        idx = profile.device_index
        take(0, free[idx] if isinstance(idx, int) and 0 <= idx < len(free) else free[0])
    return out


class _Rest:
    """Learns each axis's resting value on uncalibrated devices, once it's still."""

    def __init__(self) -> None:
        self.values: list[float | None] = []
        self._hist: list[list[tuple[float, float]]] = []

    def feed(self, axes, now: float) -> None:
        if len(self.values) != len(axes):
            self.values = [None] * len(axes)
            self._hist = [[] for _ in axes]
        for i, v in enumerate(axes):
            if self.values[i] is not None:
                continue
            h = self._hist[i]
            h.append((now, v))
            seen = [x for _, x in h]
            if max(seen) - min(seen) > REST_WOBBLE:
                del h[:-1]
            elif now - h[0][0] >= REST_TIME:
                mean = sum(seen) / len(seen)
                if abs(mean) <= REST_LIMIT:
                    self.values[i] = mean
                h.clear()


class Engine(threading.Thread):
    def __init__(self, backend, pad_factory=VirtualPad, store: CalibrationStore | None = None):
        super().__init__(daemon=True)
        self.backend = backend
        self.store = store or CalibrationStore()
        self._pad_factory = pad_factory
        self._pad = None
        self._lock = threading.RLock()
        self._halt = threading.Event()
        self._profile = Profile()
        self._mapper = Mapper(self._profile)
        self._dirty = True
        self._drive = False
        self._preferred: int | None = None
        self._rest: dict[int, _Rest] = {}
        self._keys: list = []
        self._probe: dict | None = None
        self._recorder = None
        self._times: deque[float] = deque(maxlen=250)
        self.error = ""
        self.devices: list = []
        self.slots: list = []
        self.out = PadState()
        self.report = NEUTRAL

    # ---- control (any thread) ----
    def set_profile(self, profile: Profile) -> None:
        with self._lock:
            self._profile, self._dirty = profile, True

    def calibration_changed(self) -> None:
        with self._lock:
            self._dirty = True

    def set_device(self, key: int | None) -> None:
        with self._lock:
            self._preferred = key

    def set_drive(self, on: bool) -> None:
        with self._lock:
            self._drive = on
            self.error = ""

    @property
    def driving(self) -> bool:
        return self._drive

    def record(self, callback) -> None:
        """``callback(devices, now)`` runs on every poll (used by the setup wizard)."""
        with self._lock:
            self._recorder = callback

    def start_probe(self, target: str = "LEFT_X") -> None:
        """Creep one stick axis up from zero; any physical button stops it."""
        with self._lock:
            self._probe = {"target": target, "start": None, "value": 0.0, "done": False,
                           "held": True, "wait": PROBE_DELAY}

    def cancel_probe(self) -> None:
        with self._lock:
            self._probe = None

    def snapshot(self) -> dict:
        with self._lock:
            t = self._times
            hz = (len(t) - 1) / (t[-1] - t[0]) if len(t) > 2 and t[-1] > t[0] else 0.0
            return {
                "devices": [(d.key, d.name, d.vidpid, d.guid) for d in self.devices],
                "slots": [None if d is None else _copy(d) for d in self.slots],
                "out": self.out, "report": self.report, "driving": self._drive,
                "error": self.error, "hz": hz, "probe": dict(self._probe) if self._probe else None,
            }

    def stop(self) -> None:
        self._halt.set()

    # ---- real-time side ----
    def step(self, now: float) -> None:
        devices = self.backend.poll(now)
        with self._lock:
            self._times.append(now)
            self.devices = devices
            self.slots = resolve_slots(self._profile, devices, self._preferred)
            keys = [d.key if d else None for d in self.slots]
            if keys != self._keys or self._dirty:
                self._rebuild(keys)
            for d in devices:
                self._rest.setdefault(d.key, _Rest()).feed(d.axes, now)
            for gone in set(self._rest) - {d.key for d in devices}:
                del self._rest[gone]
            if self._recorder is not None:
                self._recorder(devices, now)

            frames = [d.frame() if d else None for d in self.slots]
            rest = [self._rest[d.key].values if d else None for d in self.slots]
            self.out = self._mapper.update(frames, now, rest)
            if self._probe is not None:
                self.out = self._run_probe(now)
            self.report = to_report(self.out)
            self._push(now)

    def _rebuild(self, keys) -> None:
        cals = [self.store.get(d.guid) if d else [] for d in self.slots]
        self._mapper = Mapper(self._profile, cals)
        self._keys, self._dirty = keys, False

    def _run_probe(self, now: float) -> PadState:
        p = self._probe
        if p["start"] is None:
            p["start"] = now
        if not p["done"]:
            pressed = any(any(d.buttons) for d in self.devices)
            t = now - p["start"] - PROBE_DELAY
            p["wait"] = max(0.0, -t)
            p["value"] = max(0.0, min(PROBE_MAX, t * PROBE_SPEED))
            if (pressed and not p["held"] and t > 0) or p["value"] >= PROBE_MAX:
                p["done"] = True
            p["held"] = pressed
        st = PadState()
        if not p["done"]:
            setattr(st, {"LEFT_X": "lx", "LEFT_Y": "ly", "RIGHT_X": "rx",
                         "RIGHT_Y": "ry"}[p["target"]], p["value"])
        return st

    def _push(self, now: float) -> None:
        if self._drive and self._pad is None:
            try:
                self.backend.expect_virtual_pad(now)
                self._pad = self._pad_factory()
            except RuntimeError as exc:
                self.error, self._drive = str(exc), False
        if self._pad is not None:
            try:
                self._pad.send(self.report if self._drive else NEUTRAL)
            except Exception as exc:
                self.error, self._drive, self._pad = f"Virtual pad lost: {exc}", False, None

    def run(self) -> None:
        try:
            self.backend.open()
        except Exception as exc:
            self.error = f"Could not start the input system: {exc}"
            return
        next_t = time.perf_counter()
        try:
            while not self._halt.is_set():
                try:
                    self.step(time.perf_counter())
                except Exception as exc:
                    # never leave the game holding the last input
                    self.error, self._drive = f"Stopped after an internal error: {exc}", False
                    if self._pad is not None:
                        self._pad.send(NEUTRAL)
                    time.sleep(0.2)
                # pace against absolute deadlines so timing errors don't add up
                next_t += 1.0 / self._profile.update_rate_hz
                delay = next_t - time.perf_counter()
                if delay > 0:
                    time.sleep(delay)
                elif delay < -0.1:
                    next_t = time.perf_counter()
        finally:
            if self._pad is not None:
                try:
                    self._pad.send(NEUTRAL)
                except Exception:
                    pass
            self.backend.close()


def _copy(d):
    from copy import copy
    return copy(d)
