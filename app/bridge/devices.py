"""What we know about physical devices: brands, and which axis is which.

Why axis numbers are predictable: on Windows, SDL sorts a DirectInput device's
axes in one fixed order - X, Y, Z, Rx, Ry, Rz, Slider 0, Slider 1 - and numbers
only the ones that exist. (SDL2 ``SDL_dinputjoystick.c``, ``SortDevObjects``.)
So a stick with X, Y, Rz and one slider always has its twist (Rz) on axis 2 and
its slider on axis 3. Guessing "throttle is axis 2" puts the gas on the twist.
"""

from __future__ import annotations

from dataclasses import dataclass

# First hit wins.
KNOWN_BRANDS = [
    ("thrustmaster", "Thrustmaster"), ("guillemot", "Thrustmaster"),
    ("t.16000", "Thrustmaster"), ("t16000", "Thrustmaster"),
    ("t.flight", "Thrustmaster"), ("tca ", "Thrustmaster"), ("twcs", "Thrustmaster"),
    ("logitech", "Logitech"), ("logi ", "Logitech"),
    ("saitek", "Logitech / Saitek"), ("x52", "Logitech / Saitek"), ("x56", "Logitech / Saitek"),
    ("turtle beach", "Turtle Beach"), ("velocityone", "Turtle Beach"),
    ("winwing", "WINWING"), ("vkb", "VKB"), ("gunfighter", "VKB"),
    ("virpil", "VIRPIL"), ("vpc", "VIRPIL"),
    ("honeycomb", "Honeycomb"), ("alpha flight", "Honeycomb"), ("bravo throttle", "Honeycomb"),
    ("ch products", "CH Products"), ("moza", "MOZA"), ("8bitdo", "8BitDo"),
    ("hotas", "Thrustmaster"),
    ("xbox", "Xbox / Microsoft"), ("microsoft", "Xbox / Microsoft"),
    ("dualsense", "PlayStation"), ("wireless controller", "PlayStation"), ("sony", "PlayStation"),
]


def identify_brand(name: str | None) -> str:
    low = (name or "").lower()
    return next((label for key, label in KNOWN_BRANDS if key in low), "Generic")


@dataclass(frozen=True)
class Layout:
    match: tuple[str, ...]          # lower-case name fragments
    axes: tuple[str, ...]           # label per axis index
    ids: tuple[str, ...] = ()       # "vid:pid"
    roll: int = 0
    pitch: int = 1
    throttle: int | None = None
    twist: int | None = None
    note: str = ""


LAYOUTS = [
    # Thrustmaster's driver notes: rocker = Slider 0, twist = RZ, pedals = Slider 1.
    # Those three share RZ in 4/6-axis mode and are separate in 5/8-axis mode.
    Layout(("t.flight hotas one", "t.flight hotas 4", "t.flight hotas neo"),
           ("Roll", "Pitch", "Throttle", "Toe brake", "Toe brake", "Twist",
            "Rocker", "Rudder pedals"),
           ids=("044f:b68d", "044f:b68b"), throttle=2, twist=5,
           note="Unlock the twist, and use 5/8-axis mode so the rocker and twist are separate."),
    Layout(("t.16000", "t16000"), ("Roll", "Pitch", "Twist", "Base slider"),
           ids=("044f:b10a",), throttle=3, twist=2),
    Layout(("extreme 3d",), ("Roll", "Pitch", "Twist", "Base slider"),
           ids=("046d:c215",), throttle=3, twist=2),
]


def find_layout(name: str, vidpid: str = "", n_axes: int | None = None) -> Layout | None:
    low = (name or "").lower()
    for lay in LAYOUTS:
        if vidpid in lay.ids or any(m in low for m in lay.match):
            # a different axis count means another mode/driver: don't trust the table
            if n_axes is not None and max(lay.throttle or 0, lay.twist or 0) >= n_axes:
                return None
            return lay
    return None


def axis_label(dev, i: int) -> str:
    lay = find_layout(dev.name, dev.vidpid, len(dev.axes))
    if lay and i < len(lay.axes):
        return lay.axes[i]
    return ""
