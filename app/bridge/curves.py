"""Pure math: turning a raw axis reading into a precise output.

Stick order:   3-point calibrate -> invert -> deadzone -> expo -> sensitivity
               -> precision scale -> game-deadzone compensation
Trigger order: idle/full calibrate -> invert -> deadzone AT IDLE -> expo -> ...
"""

from __future__ import annotations


def clamp(v: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if v < lo else hi if v > hi else v


def clamp01(v: float) -> float:
    return clamp(v, 0.0, 1.0)


def normalize_stick(raw: float, lo: float, center: float, hi: float) -> float:
    """Map lo..center..hi to -1..0..+1, scaling each side separately.

    Real sticks rarely rest at the exact middle of their travel. Scaling each
    half on its own means centre is truly 0 AND both ends still reach 100%.
    """
    span = (hi - center) if raw >= center else (center - lo)
    if span <= 1e-6:
        return 0.0
    return clamp((raw - center) / span)


def normalize_trigger(raw: float, idle: float, full: float) -> float:
    """Map idle..full (either direction) to 0..1."""
    span = full - idle
    if abs(span) <= 1e-6:
        return 0.0
    return clamp01((raw - idle) / span)


def _shape_magnitude(m, deadzone, outer, expo, sensitivity, scale, anti) -> float:
    """Shape a 0..1 magnitude. Continuous everywhere except the intended jump
    from 0 to ``anti``, which lands exactly on the edge of the game's deadzone."""
    usable = 1.0 - deadzone - outer
    if m <= deadzone or usable <= 1e-6:
        return 0.0
    m = min(1.0, (m - deadzone) / usable)
    e = clamp01(expo)
    m = (1.0 - e) * m + e * m * m * m
    m = clamp01(m * sensitivity) * scale
    if m <= 0.0:
        return 0.0
    return anti + (1.0 - anti) * m


def shape_stick(v, deadzone=0.0, outer=0.0, expo=0.0, sensitivity=1.0,
                scale=1.0, anti=0.0) -> float:
    out = _shape_magnitude(abs(v), deadzone, outer, expo, sensitivity, scale, anti)
    return out if v >= 0 else -out


def shape_trigger(t, deadzone=0.0, outer=0.0, expo=0.0, sensitivity=1.0,
                  anti=0.0) -> float:
    return _shape_magnitude(clamp01(t), deadzone, outer, expo, sensitivity, 1.0, anti)
