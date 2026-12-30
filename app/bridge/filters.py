"""Time-based signal processing: jitter filter and proportional button pulsing."""

from __future__ import annotations

import math


def _alpha(cutoff: float, dt: float) -> float:
    return 1.0 / (1.0 + 1.0 / (2.0 * math.pi * cutoff * dt))


class OneEuroFilter:
    """Speed-adaptive low-pass ("1 euro filter", Casiez/Roussel/Vogel, CHI 2012).

    Held still, it filters hard so potentiometer noise vanishes. Move quickly
    and the cutoff rises with speed, so there is almost no added lag.

    ``amount`` 0..1 is the single user-facing knob (0 = off).
    """

    BETA = 25.0      # cutoff Hz gained per (full half-travel / second)
    D_CUTOFF = 5.0   # smoothing of the speed estimate itself, Hz

    def __init__(self, amount: float) -> None:
        self.amount = max(0.0, min(1.0, amount))
        self.min_cutoff = 20.0 * (0.05 ** self.amount)   # 20 Hz .. 1 Hz
        self.reset()

    def reset(self) -> None:
        self._x: float | None = None
        self._dx = 0.0
        self._t = 0.0

    def __call__(self, x: float, now: float) -> float:
        if self.amount <= 0.0:
            return x
        if self._x is None:
            self._x, self._t = x, now
            return x
        dt = now - self._t
        if dt <= 0.0:
            return self._x
        self._t = now
        if dt > 0.25:            # stalled (sleep/lag spike): don't glide to catch up
            self._x, self._dx = x, 0.0
            return x
        self._dx += _alpha(self.D_CUTOFF, dt) * ((x - self._x) / dt - self._dx)
        cutoff = self.min_cutoff + self.BETA * abs(self._dx)
        self._x += _alpha(cutoff, dt) * (x - self._x)
        return self._x


class PulseModulator:
    """Make an on/off button behave proportionally.

    An Xbox pad has no yaw axis: GTA reads rudder from LB / RB, which are plain
    buttons. This taps the button so its average on-time equals ``duty``: 30%
    twist = pressed 30% of the time. An error accumulator keeps the average
    exact, and every press/release lasts at least ``min_time`` so a game
    running at 30 fps or more never misses one.
    """

    def __init__(self, min_time: float = 0.034) -> None:
        self.min_time = min_time
        self.reset()

    def reset(self) -> None:
        self.on = False
        self._err = 0.0
        self._t: float | None = None
        self._since = -1e9

    def __call__(self, duty: float, now: float) -> bool:
        if self._t is None:
            self._t = now
        dt = min(0.1, max(0.0, now - self._t))
        self._t = now
        if duty <= 0.02:
            self.on, self._err = False, 0.0
            return False
        if duty >= 0.95:
            if not self.on:
                self._since = now
            self.on, self._err = True, 0.0
            return True
        # seconds of "on" time still owed
        self._err += (duty - (1.0 if self.on else 0.0)) * dt
        self._err = max(-0.5, min(0.5, self._err))
        if now - self._since >= self.min_time:
            want = self._err > 0.0
            if want != self.on:
                self.on, self._since = want, now
        return self.on
