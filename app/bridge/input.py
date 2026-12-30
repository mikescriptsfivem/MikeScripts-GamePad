"""Reading physical devices through SDL (pygame-ce).

SDL's joystick backend exposes every raw axis a HOTAS has. All methods must be
called from one thread. Devices are tracked by SDL instance id, so unplugging
one never silently shifts another's index.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field

# Keep reading while the game has focus.
os.environ.setdefault("SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", "1")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

VIRTUAL_PAD_ID = "045e:028e"   # ViGEmBus pads identify as a wired Xbox 360 pad


@dataclass
class Device:
    key: int                    # unique while plugged in
    guid: str
    name: str
    vidpid: str
    axes: list[float] = field(default_factory=list)
    buttons: list[bool] = field(default_factory=list)
    hats: list[tuple[int, int]] = field(default_factory=list)

    def frame(self):
        return self.axes, self.buttons, self.hats


def vidpid_from_guid(guid: str) -> str:
    """SDL GUIDs store vendor at bytes 4-5 and product at 8-9, little-endian."""
    if len(guid) < 20:
        return ""
    return f"{guid[10:12]}{guid[8:10]}:{guid[18:20]}{guid[16:18]}".lower()


class PygameBackend:
    def __init__(self) -> None:
        self._js: dict[int, tuple] = {}
        self._virtual_until = 0.0

    def open(self) -> None:
        import pygame
        self._pg = pygame
        pygame.display.init()    # SDL needs its event system; no window is created
        try:
            pygame.display.set_allow_screensaver(True)
        except Exception:
            pass
        pygame.joystick.init()
        for i in range(pygame.joystick.get_count()):
            self._add(i, 0.0)

    def close(self) -> None:
        self._js.clear()
        self._pg.joystick.quit()
        self._pg.display.quit()

    def expect_virtual_pad(self, now: float) -> None:
        """The next Xbox 360 pad to appear is our own output: never read it."""
        self._virtual_until = now + 5.0

    def _add(self, index: int, now: float) -> None:
        try:
            js = self._pg.joystick.Joystick(index)
            if js.get_instance_id() in self._js:
                return                      # announced twice at startup
            guid = js.get_guid()
            vidpid = vidpid_from_guid(guid)
            if vidpid == VIRTUAL_PAD_ID and now < self._virtual_until:
                self._virtual_until = 0.0
                return
            key = js.get_instance_id()
            self._js[key] = (js, Device(key, guid, js.get_name(), vidpid))
        except self._pg.error:
            pass

    def poll(self, now: float) -> list[Device]:
        pg = self._pg
        for ev in pg.event.get():
            if ev.type == pg.JOYDEVICEADDED:
                self._add(ev.device_index, now)
            elif ev.type == pg.JOYDEVICEREMOVED:
                self._js.pop(ev.instance_id, None)
        out = []
        for js, dev in self._js.values():
            dev.axes = [js.get_axis(i) for i in range(js.get_numaxes())]
            dev.buttons = [bool(js.get_button(i)) for i in range(js.get_numbuttons())]
            dev.hats = [js.get_hat(i) for i in range(js.get_numhats())]
            out.append(dev)
        return out


class DemoBackend:
    """A simulated HOTAS (noisy, off-centre, like the real thing) for trying the
    app without hardware, for screenshots, and for tests. ``pose`` can be set to
    a function ``t -> dict`` of control positions."""

    CENTERS = (0.021, -0.034, None, 0.0, 0.0, 0.052, 0.0, 0.0)

    def __init__(self, pose=None) -> None:
        import random
        self._rng = random.Random(7)
        self.pose = pose or self._fly
        self.connected = True
        self._dev = Device(1, "030000004f0400008db6000000000000",
                           "T.Flight Hotas One (simulated)", "044f:b68d")

    def open(self) -> None: ...
    def close(self) -> None: ...
    def expect_virtual_pad(self, now: float) -> None: ...

    @staticmethod
    def _fly(t: float) -> dict:
        from math import sin
        return {"roll": 0.55 * sin(t * 0.9), "pitch": 0.35 * sin(t * 0.6 + 1),
                "throttle": 0.62 + 0.2 * sin(t * 0.3), "twist": 0.45 * sin(t * 0.5),
                "buttons": {0} if t % 4 < 0.6 else set()}

    def poll(self, now: float) -> list[Device]:
        if not self.connected:
            return []
        p = self.pose(now)
        ideal = [p.get("roll", 0), p.get("pitch", 0), None, 0, 0, p.get("twist", 0), 0, 0]
        axes = []
        for v, c in zip(ideal, self.CENTERS):
            if c is None:
                raw = 1.0 - 2.0 * p.get("throttle", 0.0)      # idle = +1, full = -1
            else:
                raw = c + v * ((1 - c) if v > 0 else (1 + c))
                raw += self._rng.gauss(0, 0.0025)
            raw = max(-1.0, min(1.0, raw))
            axes.append(round(raw * 511.5) / 511.5)           # 10-bit sensor
        self._dev.axes = axes
        held = p.get("buttons", ())
        self._dev.buttons = [i in held for i in range(15)]
        self._dev.hats = [p.get("hat", (0, 0))]
        return [self._dev]
