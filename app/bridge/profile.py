"""Profile model: how each physical input maps to the virtual pad.

Profiles are plain JSON (see docs/PROFILE_SCHEMA.md). Unit-specific calibration
is NOT stored here - it lives per device in ``calibration.py`` - so a shared
profile never carries somebody else's stick offsets.

Files written by v0.1 still load and keep their meaning.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

STICK_TARGETS = ("LEFT_X", "LEFT_Y", "RIGHT_X", "RIGHT_Y")
TRIGGER_TARGETS = ("LT", "RT")
AXIS_TARGETS = STICK_TARGETS + TRIGGER_TARGETS + ("RT_LT_SPLIT",)
PAD_BUTTONS = (
    "A", "B", "X", "Y", "LB", "RB", "LS", "RS", "BACK", "START", "GUIDE",
    "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT", "DPAD_RIGHT",
)
BUTTON_TARGETS = PAD_BUTTONS + ("LT_FULL", "RT_FULL", "PRECISION")
RATES = (125, 250, 500, 1000)


class ProfileError(ValueError):
    """A profile file has a mistake; the message says which entry."""


@dataclass
class AxisMap:
    """A physical axis -> a stick axis or trigger."""

    source: int
    target: str
    device: int = 0
    invert: bool = False
    deadzone: float | None = None   # None = use the calibrated value for this unit
    outer_deadzone: float = 0.0     # reach 100% slightly before the mechanical stop
    expo: float = 0.0
    sensitivity: float = 1.0
    anti_deadzone: float = 0.0      # the GAME's deadzone, to be cancelled out
    smoothing: float = 0.0
    min: float = -1.0               # fallback range when the unit isn't calibrated
    max: float = 1.0                # (min > max reverses the direction)
    comment: str = ""


@dataclass
class ButtonMap:
    source: int
    target: str
    device: int = 0
    comment: str = ""


@dataclass
class AxisButtonsMap:
    """An axis -> two buttons (e.g. rudder twist -> LB / RB yaw)."""

    source: int
    negative: str | None = None
    positive: str | None = None
    device: int = 0
    mode: str = "switch"            # "switch" = on past threshold, "pulse" = proportional
    threshold: float = 0.5          # switch mode only
    deadzone: float | None = None   # pulse mode only
    expo: float = 0.0               # pulse mode only
    smoothing: float = 0.0
    invert: bool = False
    comment: str = ""


@dataclass
class HatMap:
    source: int
    target: str = "DPAD"
    device: int = 0
    comment: str = ""


@dataclass
class Profile:
    name: str = "Unnamed"
    game: str = "generic"
    device_index: int | None = None
    device_name_contains: str | None = None
    update_rate_hz: int = 500
    precision_scale: float = 0.4
    devices: list = field(default_factory=list)  # slot -> {"id": "vid:pid", "name_contains": ...}
    axes: list[AxisMap] = field(default_factory=list)
    buttons: list[ButtonMap] = field(default_factory=list)
    axis_buttons: list[AxisButtonsMap] = field(default_factory=list)
    hats: list[HatMap] = field(default_factory=list)

    # ---- loading / saving ----
    @staticmethod
    def from_dict(data: dict) -> "Profile":
        if not isinstance(data, dict):
            raise ProfileError("the file must contain a JSON object")
        base = _known(Profile, data)
        for key, cls in _SECTIONS.items():
            entries = data.get(key) or []
            if not isinstance(entries, list):
                raise ProfileError(f'"{key}" must be a list')
            base[key] = [_entry(cls, key, i, e) for i, e in enumerate(entries)]
        base["devices"] = [d for d in (data.get("devices") or []) if isinstance(d, dict)]
        p = Profile(**base)
        try:
            p.update_rate_hz = max(30, min(1000, int(p.update_rate_hz)))
            p.precision_scale = max(0.05, min(1.0, float(p.precision_scale)))
        except (TypeError, ValueError) as exc:
            raise ProfileError(f"bad number: {exc}") from exc
        return p

    @staticmethod
    def load(path: str | Path) -> "Profile":
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            raise ProfileError(f"not valid JSON (line {exc.lineno}: {exc.msg})") from exc
        return Profile.from_dict(data)

    def to_dict(self) -> dict:
        """Compact form: default values are left out so files stay readable."""
        out: dict = {"schema": 2}
        for k, v in asdict(self).items():
            if k in _SECTIONS or k == "devices":
                continue
            if v is not None:
                out[k] = v
        if self.devices:
            out["devices"] = self.devices
        for key, cls in _SECTIONS.items():
            defaults = {f.name: f.default for f in fields(cls)}
            out[key] = [
                {k: v for k, v in asdict(m).items()
                 if k in ("source", "target") or v != defaults[k]}
                for m in getattr(self, key)
            ]
        return out

    def save(self, path: str | Path) -> None:
        write_json(path, self.to_dict())

    # ---- helpers ----
    def slot_count(self) -> int:
        used = [m.device for key in _SECTIONS for m in getattr(self, key)]
        return max([0, len(self.devices) - 1, *used]) + 1


_SECTIONS = {
    "axes": AxisMap, "axis_buttons": AxisButtonsMap, "buttons": ButtonMap, "hats": HatMap,
}
_UNIT_RANGE = ("outer_deadzone", "expo", "anti_deadzone", "smoothing", "threshold")


def write_json(path: str | Path, data) -> None:
    """Write via a temp file so a crash can't leave a half-written file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def _known(cls, data: dict) -> dict:
    allowed = {f.name for f in fields(cls)}
    return {k: v for k, v in data.items() if k in allowed}


def _entry(cls, section: str, i: int, data):
    where = f"{section}[{i}]"
    if not isinstance(data, dict):
        raise ProfileError(f"{where} must be an object")
    try:
        m = cls(**_known(cls, data))
    except TypeError as exc:
        raise ProfileError(f"{where}: {exc}") from exc
    for name in ("source", "device"):
        v = getattr(m, name)
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise ProfileError(f'{where}: "{name}" must be a whole number, 0 or more')
    for f in fields(cls):
        v = getattr(m, f.name)
        if f.type in ("float", "float | None") and v is not None:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ProfileError(f'{where}: "{f.name}" must be a number')
    for name in _UNIT_RANGE:
        if hasattr(m, name):
            setattr(m, name, max(0.0, min(1.0, float(getattr(m, name)))))
    if getattr(m, "deadzone", None) is not None:
        m.deadzone = max(0.0, min(0.9, float(m.deadzone)))
    if hasattr(m, "anti_deadzone"):
        m.anti_deadzone = min(m.anti_deadzone, 0.9)

    if cls is AxisMap and m.target not in AXIS_TARGETS:
        raise ProfileError(f"{where}: unknown target {m.target!r}")
    if cls is ButtonMap and m.target not in BUTTON_TARGETS:
        raise ProfileError(f"{where}: unknown target {m.target!r}")
    if cls is AxisButtonsMap:
        if m.mode not in ("switch", "pulse"):
            raise ProfileError(f'{where}: mode must be "switch" or "pulse"')
        for t in (m.negative, m.positive):
            if t is not None and t not in BUTTON_TARGETS:
                raise ProfileError(f"{where}: unknown target {t!r}")
    return m
