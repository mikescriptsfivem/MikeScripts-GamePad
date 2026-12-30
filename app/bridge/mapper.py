"""The single source of truth for turning raw input into a PadState.

``Mapper`` is stateful (filters, pulse timing, throttle arming) but takes the
clock as an argument, so tests can drive it deterministically.

``frames`` is a list indexed by device slot: ``(axes, buttons, hats)`` or None
when that device is unplugged. Nothing from a missing device reaches the pad.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .calibration import FALLBACK_DEADZONE, AxisCal
from .curves import clamp, clamp01, normalize_stick, normalize_trigger, shape_stick, shape_trigger
from .filters import OneEuroFilter, PulseModulator
from .profile import STICK_TARGETS, AxisButtonsMap, AxisMap, Profile

_STICK_FIELD = {"LEFT_X": "lx", "LEFT_Y": "ly", "RIGHT_X": "rx", "RIGHT_Y": "ry"}


@dataclass
class PadState:
    """Desired state of the virtual pad for one frame."""

    lx: float = 0.0
    ly: float = 0.0
    rx: float = 0.0
    ry: float = 0.0
    lt: float = 0.0
    rt: float = 0.0
    buttons: set[str] = field(default_factory=set)


def stick_position(raw: float, m, cal: AxisCal | None, rest: float | None = None) -> float:
    """Calibrated -1..1 position of an axis, before any shaping."""
    if cal is not None:
        center = cal.center if cal.center is not None else (cal.lo + cal.hi) / 2.0
        v = normalize_stick(raw, cal.lo, center, cal.hi)
        flip = cal.idle == "hi" if cal.center is None and cal.idle else _reversed(m)
    else:
        lo, hi = getattr(m, "min", -1.0), getattr(m, "max", 1.0)
        flip = lo > hi
        lo, hi = min(lo, hi), max(lo, hi)
        center = rest if rest is not None and lo < rest < hi else (lo + hi) / 2.0
        v = normalize_stick(raw, lo, center, hi)
    return -v if flip != m.invert else v


def trigger_position(raw: float, m: AxisMap, cal: AxisCal | None) -> float:
    """Calibrated 0..1 position of an axis used as a trigger."""
    if cal is not None:
        lo_is_idle = cal.idle == "lo" if cal.idle else not _reversed(m)
        idle, full = (cal.lo, cal.hi) if lo_is_idle else (cal.hi, cal.lo)
    else:
        idle, full = m.min, m.max
    t = normalize_trigger(raw, idle, full)
    return 1.0 - t if m.invert else t


def _reversed(m) -> bool:
    return getattr(m, "min", -1.0) > getattr(m, "max", 1.0)


def effective_deadzone(m, cal: AxisCal | None) -> float:
    if m.deadzone is not None:
        return m.deadzone
    if cal is not None:
        return cal.deadzone
    return FALLBACK_DEADZONE if getattr(m, "target", "") not in ("LT", "RT") else 0.02


class Mapper:
    def __init__(self, profile: Profile, cals: list[list[AxisCal | None]] | None = None) -> None:
        self.profile = profile
        self.cals = cals or []
        self._filters: dict[int, OneEuroFilter] = {}
        self._pulse: dict[int, tuple[PulseModulator, PulseModulator]] = {}
        self._first: dict[int, float] = {}
        self._armed: set[int] = set()

    def cal(self, m) -> AxisCal | None:
        if m.device < len(self.cals):
            axes = self.cals[m.device]
            if m.source < len(axes):
                return axes[m.source]
        return None

    def reset(self) -> None:
        """Forget all history (device unplugged / bridge restarted)."""
        self._filters.clear()
        self._pulse.clear()
        self._first.clear()
        self._armed.clear()

    # ---- internals ----
    @staticmethod
    def _raw(frames, m) -> float | None:
        frame = frames[m.device] if m.device < len(frames) else None
        if frame is None or m.source >= len(frame[0]):
            return None
        return frame[0][m.source]

    def _smooth(self, m, raw: float, now: float) -> float:
        if m.smoothing <= 0.0:
            return raw
        f = self._filters.get(id(m))
        if f is None or f.amount != m.smoothing:
            f = self._filters[id(m)] = OneEuroFilter(m.smoothing)
        return f(raw, now)

    def _is_armed(self, m: AxisMap, raw: float, t: float) -> bool:
        """Gas stays at 0 until the lever is seen at idle or actually moves.

        Until a stick sends its first report Windows can return a made-up
        mid-travel value, which would otherwise be 50% throttle at startup.
        """
        key = id(m)
        if key in self._armed:
            return True
        first = self._first.setdefault(key, raw)
        if t <= 0.05 or abs(raw - first) > 0.04:
            self._armed.add(key)
            return True
        return False

    def update(self, frames, now: float, rest=None) -> PadState:
        st = PadState()
        p = self.profile
        held: set[str] = set()
        dx = dy = 0

        for bm in p.buttons:
            frame = frames[bm.device] if bm.device < len(frames) else None
            if frame is not None and bm.source < len(frame[1]) and frame[1][bm.source]:
                held.add(bm.target)
        for hm in p.hats:
            frame = frames[hm.device] if hm.device < len(frames) else None
            if frame is not None and hm.source < len(frame[2]):
                hx, hy = frame[2][hm.source]
                dx, dy = dx or hx, dy or hy

        scale = p.precision_scale if "PRECISION" in held else 1.0

        for am in p.axes:
            raw = self._raw(frames, am)
            if raw is not None:
                self._axis(st, am, raw, now, scale, _rest_of(rest, am))
        for ab in p.axis_buttons:
            raw = self._raw(frames, ab)
            if raw is not None:
                self._axis_buttons(held, ab, raw, now, _rest_of(rest, ab))
            else:
                self._pulse.pop(id(ab), None)

        if "RT_FULL" in held:
            st.rt = 1.0
        if "LT_FULL" in held:
            st.lt = 1.0
        if dx:
            held.add("DPAD_RIGHT" if dx > 0 else "DPAD_LEFT")
        if dy:
            held.add("DPAD_UP" if dy > 0 else "DPAD_DOWN")
        # a real D-pad can't press opposite directions at once
        for a, b in (("DPAD_LEFT", "DPAD_RIGHT"), ("DPAD_UP", "DPAD_DOWN")):
            if a in held and b in held:
                held -= {a, b}
        st.buttons = held - {"RT_FULL", "LT_FULL", "PRECISION"}
        return st

    def _axis(self, st, am: AxisMap, raw, now, scale, rest) -> None:
        cal = self.cal(am)
        dz = effective_deadzone(am, cal)
        x = self._smooth(am, raw, now)
        if am.target in STICK_TARGETS:
            v = shape_stick(stick_position(x, am, cal, rest), dz, am.outer_deadzone,
                            am.expo, am.sensitivity, scale, am.anti_deadzone)
            name = _STICK_FIELD[am.target]
            if abs(v) > abs(getattr(st, name)):     # two sources: the bigger one wins
                setattr(st, name, clamp(v))
        elif am.target == "RT_LT_SPLIT":
            pos = stick_position(x, am, cal)
            if not self._is_armed(am, raw, abs(pos)):
                return
            v = shape_stick(pos, dz, am.outer_deadzone, am.expo, am.sensitivity,
                            1.0, am.anti_deadzone)
            st.rt = max(st.rt, clamp01(v))
            st.lt = max(st.lt, clamp01(-v))
        else:
            t = trigger_position(x, am, cal)
            if not self._is_armed(am, raw, t):
                return
            v = shape_trigger(t, dz, am.outer_deadzone, am.expo, am.sensitivity, am.anti_deadzone)
            name = am.target.lower()
            setattr(st, name, max(getattr(st, name), clamp01(v)))

    def _axis_buttons(self, held, ab: AxisButtonsMap, raw, now, rest) -> None:
        cal = self.cal(ab)
        v = stick_position(self._smooth(ab, raw, now), ab, cal, rest)
        if ab.mode == "switch":
            if ab.negative and v <= -ab.threshold:
                held.add(ab.negative)
            elif ab.positive and v >= ab.threshold:
                held.add(ab.positive)
            return
        neg, pos = self._pulse.setdefault(id(ab), (PulseModulator(), PulseModulator()))
        duty = shape_stick(v, effective_deadzone(ab, cal), 0.0, ab.expo)
        if neg(max(0.0, -duty), now) and ab.negative:
            held.add(ab.negative)
        if pos(max(0.0, duty), now) and ab.positive:
            held.add(ab.positive)


def _rest_of(rest, m) -> float | None:
    if rest and m.device < len(rest) and rest[m.device] is not None:
        axes = rest[m.device]
        if m.source < len(axes):
            return axes[m.source]
    return None
