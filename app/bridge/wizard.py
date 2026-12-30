"""Guided setup: measure the device, then learn each control by moving it.

Pure logic. The app and the CLI feed it ``(axes, now)`` and show ``prompt``;
no axis number is ever guessed.
"""

from __future__ import annotations

from .calibration import AxisCal, measure_axis
from .curves import clamp
from .games import get_game
from .profile import AxisButtonsMap, AxisMap, ButtonMap, HatMap, Profile

HOLD = 0.25         # seconds a control must stay deflected to be accepted
DEFLECT = 0.6       # share of its half-travel that counts as "you moved this one"

# key, target, prompt, sign the pad value must have at that position
MOVES = [
    ("roll", "LEFT_X", "Push the stick fully RIGHT and hold", +1),
    ("pitch", "LEFT_Y", "Pull the stick fully BACK, toward you, and hold", -1),
    ("throttle", "RT", "Push the throttle fully FORWARD and hold", +1),
    ("yaw", "YAW", "TWIST the stick right (or press the right pedal) and hold", +1),
]


def moves_for(game: str):
    """In a car LB / RB are aim and handbrake, so the twist must stay off them."""
    return tuple(m for m in MOVES if not (game == "gta5_car" and m[1] == "YAW"))


class SetupWizard:
    """States: rest -> sweep -> release -> move (x4) -> done."""

    REST_SECONDS = 1.5

    def __init__(self, n_axes: int, moves=tuple(MOVES)) -> None:
        self.n = n_axes
        self.moves = list(moves)
        self.state = "rest"
        self.index = 0
        self.found: dict[str, tuple[int, bool]] = {}   # target -> (axis, invert)
        self.cals: list[AxisCal | None] = []
        self.progress = 0.0
        self.warning = ""
        self._rest = [[] for _ in range(n_axes)]
        self._sweep = [[] for _ in range(n_axes)]
        self._rel = [[] for _ in range(n_axes)]
        self._t0: float | None = None
        self._base: list[float] | None = None
        self._cand: tuple[int, float] | None = None
        self._need_return = False

    @property
    def prompt(self) -> str:
        if self.state in ("rest", "release"):
            return "Hands off the stick. Throttle all the way back to idle."
        if self.state == "sweep":
            return "Move EVERY control through its full range: stick, twist, throttle, rocker."
        if self.state == "move":
            if self._need_return:
                return "Good. Let go, and bring the throttle back to idle."
            return self.moves[self.index][2]
        return "Done"

    @property
    def travelled(self) -> list[float]:
        """Per-axis share of the full -1..1 range seen so far (for the UI)."""
        return [(max(s) - min(s)) / 2.0 if s else 0.0 for s in self._sweep]

    def next(self) -> None:
        """Button: leave the sweep, or skip the current move."""
        if self.state == "sweep":
            self.state, self._t0 = "release", None
        elif self.state == "move":
            self._advance()

    def feed(self, axes: list[float], now: float) -> None:
        if len(axes) != self.n or self.state == "done":
            return
        if self.state in ("rest", "release"):
            store = self._rest if self.state == "rest" else self._rel
            if self._t0 is None:
                self._t0 = now
            for s, v in zip(store, axes):
                s.append(v)
            # moving? start this measurement again
            if any(max(s) - min(s) > 0.08 for s in store):
                for s in store:
                    s.clear()
                self._t0 = now
            self.progress = min(1.0, (now - self._t0) / self.REST_SECONDS)
            if self.progress >= 1.0:
                if self.state == "rest":
                    self.state = "sweep"
                else:
                    self._finish_calibration()
        elif self.state == "sweep":
            for s, v in zip(self._sweep, axes):
                if not s:
                    s.extend((v, v))
                s[0], s[1] = min(s[0], v), max(s[1], v)   # only the extremes matter
        elif self.state == "move":
            self._feed_move(axes, now)

    def _finish_calibration(self) -> None:
        self.cals = [measure_axis(r, s, e) for r, s, e in zip(self._rest, self._sweep, self._rel)]
        self._base = [sum(s) / len(s) for s in self._rel]
        self.progress = 0.0
        if not any(self.cals):
            self.warning = "No axis moved during the sweep. Try again with full movements."
            self.state = "sweep"
            return
        self.state = "move" if self.moves else "done"

    def _offset(self, i: int, v: float) -> float:
        """Signed distance from rest, as a share of the travel available that way."""
        c = self.cals[i]
        if c is None:
            return 0.0
        base = self._base[i]
        room = (c.hi - base) if v >= base else (base - c.lo)
        if room < 0.1 * (c.hi - c.lo):
            return 0.0
        return clamp((v - base) / room)

    def _feed_move(self, axes, now: float) -> None:
        used = {a for a, _ in self.found.values()}
        offs = [self._offset(i, v) for i, v in enumerate(axes)]
        if self._need_return:
            if all(abs(o) < 0.25 for o in offs):
                self._need_return = False
            return
        _, target, _, sign = self.moves[self.index]
        best = max((i for i in range(self.n) if i not in used and self._allowed(i, target)),
                   key=lambda i: abs(offs[i]), default=None)
        if best is None or abs(offs[best]) < DEFLECT:
            self._cand, self.progress = None, 0.0
            return
        if self._cand is None or self._cand[0] != best:
            self._cand = (best, now)
        self.progress = min(1.0, (now - self._cand[1]) / HOLD)
        if self.progress >= 1.0:
            up = offs[best] > 0
            if target == "RT":
                # the mapper treats the measured idle end as 0; if we have no idle
                # end, going up in raw value must mean more gas
                invert = False if self.cals[best].idle else not up
            else:
                invert = up != (sign > 0)
            self.found[target] = (best, invert)
            self._advance()
            self._need_return = self.state == "move"

    def _allowed(self, i: int, target: str) -> bool:
        c = self.cals[i]
        if c is None:
            return False
        # sticks and rudders spring back; a lever here would jam the turn on
        return True if target == "RT" else c.center is not None

    def _advance(self) -> None:
        self._cand, self.progress = None, 0.0
        self.index += 1
        if self.index >= len(self.moves):
            self.state = "done"


def tuned_axis(source: int, target: str, game: str, **kw) -> AxisMap:
    """An AxisMap with sensible precision defaults for this game."""
    if target in ("LEFT_X", "LEFT_Y"):
        return AxisMap(source, target, expo=0.2, smoothing=0.3, outer_deadzone=0.01,
                       anti_deadzone=get_game(game).left_deadzone, **kw)
    if target in ("RIGHT_X", "RIGHT_Y"):
        return AxisMap(source, target, expo=0.2, smoothing=0.3, outer_deadzone=0.01, **kw)
    if target == "RT_LT_SPLIT":
        return AxisMap(source, target, deadzone=0.08, smoothing=0.2, outer_deadzone=0.02, **kw)
    return AxisMap(source, target, smoothing=0.2, outer_deadzone=0.02, **kw)


def yaw_map(source: int, invert: bool = False, device: int = 0) -> AxisButtonsMap:
    return AxisButtonsMap(source, "LB", "RB", device=device, mode="pulse", smoothing=0.3,
                          invert=invert, comment="rudder twist")


def apply_wizard(wiz: SetupWizard, profile: Profile, slot: int = 0) -> None:
    """Replace this slot's axis mappings with what the wizard found."""
    if not wiz.found:
        return
    targets = {t for t in wiz.found if t != "YAW"}
    if "RT" in targets:
        targets.add("RT_LT_SPLIT")
    profile.axes = [a for a in profile.axes if a.target not in targets]
    for target, (src, inv) in wiz.found.items():
        if target == "YAW":
            profile.axis_buttons = [b for b in profile.axis_buttons
                                    if {b.negative, b.positive} != {"LB", "RB"}]
            profile.axis_buttons.append(yaw_map(src, inv, slot))
        else:
            am = tuned_axis(src, target, profile.game, device=slot, invert=inv)
            cal = wiz.cals[src]
            if target == "RT" and cal.idle == "hi":
                am.min, am.max = 1.0, -1.0    # keep the direction when shared uncalibrated
            profile.axes.append(am)


def auto_map(dev, game: str = "gta5_air") -> tuple[Profile, bool]:
    """Instant default layout. Returns (profile, confident): confident only if
    this model's axis layout is documented; otherwise run the wizard."""
    from .devices import find_layout

    n = len(dev.axes)
    lay = find_layout(dev.name, dev.vidpid, n)
    p = Profile(name=f"{dev.name} (auto)", game=game,
                devices=[{"id": dev.vidpid, "name_contains": dev.name}])
    if n > 0:
        p.axes.append(tuned_axis(lay.roll if lay else 0, "LEFT_X", game))
    if n > 1:
        # raw is + when pulled back; an Xbox stick is + when pushed forward
        p.axes.append(tuned_axis(lay.pitch if lay else 1, "LEFT_Y", game, invert=True))
    if lay and lay.throttle is not None:
        p.axes.append(tuned_axis(lay.throttle, "RT", game, min=1.0, max=-1.0))
    else:
        # a lever rests near one end, a twist rests at 0: tell them apart that way
        ends = [i for i in range(2, n) if abs(dev.axes[i]) > 0.8]
        if ends:
            idle = 1.0 if dev.axes[ends[0]] > 0 else -1.0
            p.axes.append(tuned_axis(ends[0], "RT", game, min=idle, max=-idle))
    if lay and lay.twist is not None and game != "gta5_car":
        p.axis_buttons.append(yaw_map(lay.twist))
    order = ["A", "LT_FULL", "B", "X", "Y", "START", "BACK", "LS", "RS"]
    p.buttons = [ButtonMap(i, t) for i, t in enumerate(order) if i < len(dev.buttons)]
    if dev.hats:
        p.hats = [HatMap(0)]
    return p, lay is not None
