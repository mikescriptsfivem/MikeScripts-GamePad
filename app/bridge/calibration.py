"""Per-unit calibration: measured once, stored per physical device.

Two sticks of the same model never rest at the same value or have the same
noise, so this is kept out of the (shareable) profiles.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from .profile import write_json

FALLBACK_DEADZONE = 0.05
MIN_TRAVEL = 0.3   # an axis must move this much during the sweep to be calibrated


def user_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home())
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "MikeScriptGamepad"


@dataclass
class AxisCal:
    lo: float
    hi: float
    center: float | None = None   # None = a lever that stays where you leave it
    idle: str | None = None       # levers only: which end was idle, "lo" / "hi"
    deadzone: float = FALLBACK_DEADZONE


def measure_axis(rest: list[float], sweep: list[float], released: list[float]) -> AxisCal | None:
    """Build a calibration from three recordings of one axis.

    rest      hands off, throttle at idle
    sweep     every control moved through its full travel
    released  hands off again, throttle back at idle
    """
    if not rest or not sweep or not released:
        return None
    lo, hi = min(sweep), max(sweep)
    if hi - lo < MIN_TRAVEL:
        return None
    a, b = statistics.median(rest), statistics.median(released)
    pos = (b - lo) / (hi - lo)
    if pos < 0.12 or pos > 0.88:
        # rests at an end: a lever
        half = hi - lo
        noise = max(rest[-1:] and (max(released) - min(released)), 0.0) / half
        return AxisCal(lo, hi, None, "lo" if pos < 0.5 else "hi",
                       round(min(0.08, max(0.01, noise * 1.5 + 0.005)), 4))
    if abs(a - b) > 0.25 * (hi - lo):
        return AxisCal(lo, hi, None, None, 0.01)   # a lever left in mid travel
    # self-centring: the deadzone must cover where it can come to rest, plus noise
    center = (a + b) / 2.0
    half = max(1e-6, min(hi - center, center - lo))
    spread = max(abs(v - center) for v in rest + released) / half
    return AxisCal(lo, hi, center, None, round(min(0.15, max(0.01, spread * 1.25 + 0.003)), 4))


class CalibrationStore:
    """``{device guid: [AxisCal | None, ...]}`` in one JSON file."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or user_dir() / "calibration.json"
        self._data: dict[str, list[AxisCal | None]] = {}
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for guid, axes in raw.items():
                self._data[guid] = [AxisCal(**a) if a else None for a in axes]
        except (OSError, ValueError, TypeError, AttributeError):
            self._data = {}

    def get(self, guid: str) -> list[AxisCal | None]:
        return self._data.get(guid, [])

    def set(self, guid: str, axes: list[AxisCal | None]) -> None:
        self._data[guid] = axes
        self._save()

    def clear(self, guid: str) -> None:
        if self._data.pop(guid, None) is not None:
            self._save()

    def _save(self) -> None:
        write_json(self.path, {
            g: [asdict(a) if a else None for a in axes] for g, axes in self._data.items()
        })
