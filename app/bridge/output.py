"""The virtual Xbox 360 controller (ViGEmBus driver, via ``vgamepad``).

``vgamepad`` is imported lazily so everything except driving the pad works
before the driver is installed.
"""

from __future__ import annotations

from .curves import clamp, clamp01
from .mapper import PadState

DRIVER_URL = "https://github.com/nefarius/ViGEmBus/releases"

# XInput wButtons bit masks (XINPUT_GAMEPAD structure)
BUTTON_BITS = {
    "DPAD_UP": 0x0001, "DPAD_DOWN": 0x0002, "DPAD_LEFT": 0x0004, "DPAD_RIGHT": 0x0008,
    "START": 0x0010, "BACK": 0x0020, "LS": 0x0040, "RS": 0x0080,
    "LB": 0x0100, "RB": 0x0200, "GUIDE": 0x0400,
    "A": 0x1000, "B": 0x2000, "X": 0x4000, "Y": 0x8000,
}


def to_report(st: PadState) -> tuple[int, int, int, int, int, int, int]:
    """Quantise to the exact numbers a game reads:
    (buttons, lt, rt, lx, ly, rx, ry). Sticks are 16-bit, triggers 8-bit."""
    bits = 0
    for name in st.buttons:
        bits |= BUTTON_BITS.get(name, 0)
    sticks = tuple(round(clamp(v) * 32767) for v in (st.lx, st.ly, st.rx, st.ry))
    return (bits, round(clamp01(st.lt) * 255), round(clamp01(st.rt) * 255), *sticks)


NEUTRAL = to_report(PadState())


class VirtualPad:
    def __init__(self) -> None:
        try:
            import vgamepad as vg
        except ImportError as exc:
            raise RuntimeError("The 'vgamepad' package is missing. Run Install.bat again.") from exc
        except Exception as exc:   # vgamepad connects to the driver while importing
            raise RuntimeError(
                "The ViGEmBus driver isn't running. Run Install.bat, reboot, and try "
                f"again. Driver download: {DRIVER_URL}"
            ) from exc
        try:
            self._gp = vg.VX360Gamepad()
        except Exception as exc:
            raise RuntimeError(f"ViGEmBus refused to create a controller: {exc}") from exc
        self._last = None
        self.send(NEUTRAL)

    def send(self, report) -> bool:
        """Push a report, but only if something changed. True if sent."""
        if report == self._last:
            return False
        r = self._gp.report
        (r.wButtons, r.bLeftTrigger, r.bRightTrigger,
         r.sThumbLX, r.sThumbLY, r.sThumbRX, r.sThumbRY) = report
        self._gp.update()
        self._last = report
        return True
