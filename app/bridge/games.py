"""What each Xbox control does in-game, and per-game tuning defaults.

GTA V / FiveM labels come from the official control table:
https://docs.fivem.net/docs/game-references/controls/
"""

from __future__ import annotations

from dataclasses import dataclass, field

GENERIC = {
    "LEFT_X": "Left stick X", "LEFT_Y": "Left stick Y",
    "RIGHT_X": "Right stick X", "RIGHT_Y": "Right stick Y",
    "RT": "Right trigger", "LT": "Left trigger",
    "RT_LT_SPLIT": "One lever: push RT, pull LT",
    "YAW": "Twist to LB / RB",
    "RT_FULL": "Right trigger, fully", "LT_FULL": "Left trigger, fully",
    "PRECISION": "Hold for fine control",
    "LB": "Left bumper", "RB": "Right bumper", "A": "A", "B": "B", "X": "X", "Y": "Y",
    "LS": "Left stick click", "RS": "Right stick click", "START": "Menu", "BACK": "View",
    "GUIDE": "Xbox button", "DPAD_UP": "D-pad up", "DPAD_DOWN": "D-pad down",
    "DPAD_LEFT": "D-pad left", "DPAD_RIGHT": "D-pad right", "DPAD": "POV hat to D-pad",
}


@dataclass(frozen=True)
class Game:
    key: str
    name: str
    left_deadzone: float = 0.0   # what the game itself ignores on the left stick
    labels: dict = field(default_factory=dict)

    def label(self, target: str) -> str:
        return self.labels.get(target) or GENERIC.get(target, target)


_GTA_COMMON = {
    "Y": "Get in / out", "BACK": "Change camera", "START": "Pause menu", "DPAD_UP": "Phone",
    "RIGHT_X": "Camera left / right", "RIGHT_Y": "Camera up / down",
}

GAMES = {g.key: g for g in (
    Game("generic", "Any game"),
    # Left stick: x360ce users measured 7300 / 32767 (about 22%) on each axis.
    # Kept a hair under so a centred stick can never creep.
    Game("gta5_air", "GTA V / FiveM: aircraft", 0.22, {
        **_GTA_COMMON,
        "LEFT_X": "Roll", "LEFT_Y": "Pitch", "RT": "Throttle up", "LT": "Throttle down / reverse",
        "RT_LT_SPLIT": "Push up, pull down", "YAW": "Rudder (yaw)",
        "LB": "Yaw left", "RB": "Yaw right", "RT_FULL": "Throttle up, full",
        "LT_FULL": "Throttle down / reverse, full",
        "A": "Fire weapon", "LS": "Landing gear", "RS": "Weapon camera",
        "DPAD_LEFT": "Next weapon", "DPAD_RIGHT": "VTOL / bomb bay",
    }),
    Game("gta5_car", "GTA V / FiveM: cars", 0.22, {
        **_GTA_COMMON,
        "LEFT_X": "Steering", "LEFT_Y": "Lean / air pitch", "RT": "Accelerate",
        "LT": "Brake / reverse", "RT_LT_SPLIT": "Push gas, pull brake",
        "RT_FULL": "Accelerate, full", "LT_FULL": "Brake / reverse, full",
        "RB": "Handbrake", "LB": "Aim from vehicle", "A": "Duck", "B": "Cinematic camera",
        "X": "Next weapon", "LS": "Horn / siren",
        "DPAD_LEFT": "Radio wheel", "DPAD_RIGHT": "Headlights",
    }),
)}


def get_game(key: str) -> Game:
    return GAMES.get(key, GAMES["generic"])
