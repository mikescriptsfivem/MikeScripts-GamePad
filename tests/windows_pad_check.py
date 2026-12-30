"""Windows + driver only: what we send must be exactly what XInput games read.

Close other apps using a controller first (it reads controller slot 1), then:

    .venv\\Scripts\\python tests\\windows_pad_check.py
"""

import ctypes
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))
from bridge.input import PygameBackend  # noqa: E402
from bridge.mapper import PadState  # noqa: E402
from bridge.output import VirtualPad, to_report  # noqa: E402


class State(ctypes.Structure):
    _pack_ = 1
    _fields_ = [("packet", ctypes.c_uint32), ("buttons", ctypes.c_uint16),
                ("lt", ctypes.c_uint8), ("rt", ctypes.c_uint8),
                ("lx", ctypes.c_int16), ("ly", ctypes.c_int16),
                ("rx", ctypes.c_int16), ("ry", ctypes.c_int16)]


xinput = ctypes.windll.xinput1_4
backend = PygameBackend()
backend.open()
before = len(backend.poll(time.perf_counter()))
backend.expect_virtual_pad(time.perf_counter())
pad = VirtualPad()
time.sleep(2)

cases = [
    PadState(),
    PadState(lx=0.22, ly=-0.5, rx=0.001, ry=1.0, lt=0.5, rt=1.0, buttons={"LB", "A"}),
    PadState(lx=-1.0, ly=1.0, buttons={"RB", "Y", "START", "BACK", "LS", "RS", "DPAD_LEFT"}),
    PadState(lx=0.2201, buttons={"B", "X", "DPAD_UP"}),
]
for case in cases:
    want = to_report(case)
    pad.send(want)
    time.sleep(0.1)
    s = State()
    code = xinput.XInputGetState(0, ctypes.byref(s))
    got = (s.buttons, s.lt, s.rt, s.lx, s.ly, s.rx, s.ry)
    print("sent", want, "game reads", got)
    assert code == 0 and got == want

seen = backend.poll(time.perf_counter())
print("input devices:", [d.name for d in seen])
assert len(seen) == before, "the app would read its own virtual pad"
print("OK")
