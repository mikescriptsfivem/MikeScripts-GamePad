"""Profiles, device selection, setup wizard and the full loop, on a simulated stick."""

import json
from pathlib import Path

import pytest
from bridge.calibration import CalibrationStore
from bridge.devices import find_layout, identify_brand
from bridge.engine import PROBE_DELAY, Engine, resolve_slots
from bridge.input import DemoBackend, Device, vidpid_from_guid
from bridge.output import NEUTRAL
from bridge.profile import AxisMap, Profile, ProfileError
from bridge.wizard import SetupWizard, apply_wizard, auto_map

ROOT = Path(__file__).resolve().parent.parent
PROFILES = sorted((ROOT / "profiles").glob("*.json"))


class FakePad:
    def __init__(self):
        self.sent = []

    def send(self, r):
        self.sent.append(r)


def make_engine(tmp_path, pose):
    pad = FakePad()
    be = DemoBackend(pose)
    return Engine(be, lambda: pad, CalibrationStore(tmp_path / "cal.json")), be, pad


# ---- profiles ----
@pytest.mark.parametrize("path", PROFILES, ids=lambda p: p.stem)
def test_bundled_profiles_load_and_round_trip(path, tmp_path):
    p = Profile.load(path)
    assert p.name != "Unnamed"
    p.save(tmp_path / "x.json")
    assert Profile.load(tmp_path / "x.json") == p


def test_v01_profile_still_loads():
    p = Profile.from_dict({
        "name": "old", "device_name_contains": "Hotas", "update_rate_hz": 120, "devices": [],
        "axes": [{"source": 0, "target": "LEFT_X", "deadzone": 0.06, "expo": 0.2, "comment": "r"}],
        "axis_buttons": [{"source": 5, "negative": "LB", "positive": "RB", "threshold": 0.35}],
        "buttons": [{"source": 0, "target": "A"}], "hats": [{"source": 0, "target": "DPAD"}]})
    assert p.axis_buttons[0].mode == "switch" and p.axes[0].anti_deadzone == 0


@pytest.mark.parametrize("bad, msg", [
    ({"axes": [{"source": 0, "target": "NOPE"}]}, "axes[0]"),
    ({"buttons": [{"target": "A"}]}, "buttons[0]"),
    ({"buttons": [{"source": "3", "target": "A"}]}, "source"),
    ({"axes": [{"source": 0, "target": "RT", "min": "x"}]}, "min"),
])
def test_mistakes_are_named(bad, msg):
    with pytest.raises(ProfileError) as e:
        Profile.from_dict(bad)
    assert msg in str(e.value)


# ---- devices ----
def dev(key, name, vidpid="", n=4):
    return Device(key, f"g{key}", name, vidpid, [0.0] * n, [False] * 10, [(0, 0)])


def test_guid_decoding():
    assert vidpid_from_guid("030000004f0400000ab1000000000000") == "044f:b10a"


def test_layouts():
    assert find_layout("T.Flight Hotas One", n_axes=8).twist == 5
    assert find_layout("Logitech Extreme 3D", n_axes=4).throttle == 3
    assert find_layout("T.Flight Hotas One", n_axes=4) is None   # unknown mode
    assert identify_brand("WINWING Orion Throttle Base II + F15EX HOTAS") == "WINWING"


def test_slots_match_by_name_and_never_guess_secondary():
    p = Profile.from_dict({"devices": [{"name_contains": "stick"}, {"name_contains": "pedals"}]})
    a, b = dev(1, "My Pedals"), dev(2, "My Stick")
    assert [d.key for d in resolve_slots(p, [a, b])] == [2, 1]
    assert resolve_slots(p, [b])[1] is None


def test_two_identical_sticks_get_two_slots():
    p = Profile.from_dict({"devices": [{"id": "1:2"}, {"id": "1:2"}]})
    assert [d.key for d in resolve_slots(p, [dev(1, "S", "1:2"), dev(2, "S", "1:2")])] == [1, 2]


def test_automap_does_not_put_gas_on_the_twist():
    p, sure = auto_map(dev(1, "Logitech Extreme 3D"))
    assert sure
    assert {a.target: a.source for a in p.axes} == {"LEFT_X": 0, "LEFT_Y": 1, "RT": 3}
    assert p.axis_buttons[0].source == 2
    d = dev(1, "Mystery stick")
    d.axes[3] = 1.0
    p, sure = auto_map(d)
    assert not sure and {a.target: a.source for a in p.axes}["RT"] == 3


# ---- wizard ----
def run_wizard():
    script = {}
    be = DemoBackend(lambda t: script)
    wiz = SetupWizard(8)
    now = 0.0

    def play(seconds, **pose):
        nonlocal now
        script.clear()
        script.update(pose)
        for _ in range(int(seconds * 250)):
            now += 1 / 250
            wiz.feed(be.poll(now)[0].axes, now)

    play(2)
    assert wiz.state == "sweep"
    for v in (-1, 1):
        play(0.1, roll=v, pitch=v, twist=v, throttle=(v + 1) / 2)
    wiz.next()
    play(2)
    assert wiz.state == "move"
    for pose in ({"roll": 1}, {"pitch": 1}, {"throttle": 1}, {"twist": 1}):
        play(0.5, **pose)
        play(0.2)
    return wiz


def test_wizard_finds_every_control_and_direction():
    wiz = run_wizard()
    assert wiz.state == "done"
    assert wiz.found == {"LEFT_X": (0, False), "LEFT_Y": (1, True), "RT": (2, False),
                         "YAW": (5, False)}
    assert wiz.cals[2].idle == "hi" and wiz.cals[0].center == pytest.approx(0.021, abs=0.003)
    assert wiz.cals[3] is None        # unused axes stay uncalibrated
    p = Profile(game="gta5_air")
    apply_wizard(wiz, p)
    assert p.axes[0].anti_deadzone == 0.22


def test_wizard_rejects_a_lever_as_rudder():
    wiz = run_wizard()
    assert not wiz._allowed(2, "YAW") and wiz._allowed(2, "RT")


# ---- whole loop ----
def test_end_to_end_calibrated_output(tmp_path):
    pose = {}
    eng, be, pad = make_engine(tmp_path, lambda t: pose)
    wiz = run_wizard()
    eng.store.set(be._dev.guid, wiz.cals)
    p = Profile(game="gta5_air")
    apply_wizard(wiz, p)
    eng.set_profile(p)
    eng.set_drive(True)
    t = 0.0

    def run(sec, **kw):
        nonlocal t
        pose.clear()
        pose.update(kw)
        out = []
        for _ in range(int(sec * 500)):
            t += 0.002
            eng.step(t)
            out.append(pad.sent[-1])
        return out

    assert set(run(3)) == {NEUTRAL}                       # noisy but centred: dead quiet
    assert run(0.5, roll=1, pitch=-1, throttle=1)[-1][2:5] == (255, 32767, 32767)
    yaw = run(6, twist=0.5)[500:]
    share = sum(bool(r[0] & 0x0200) for r in yaw) / len(yaw)
    assert share == pytest.approx(0.49, abs=0.03)
    run(0.2, roll=1, throttle=1)
    be.connected = False
    run(0.01)
    assert pad.sent[-1] == NEUTRAL                        # unplug = let go
    be.connected = True
    assert run(0.1, throttle=0.0)[-1] == NEUTRAL


def test_uncalibrated_stick_recentres_itself(tmp_path):
    eng, be, _ = make_engine(tmp_path, lambda t: {})
    eng.set_profile(Profile(axes=[AxisMap(0, "LEFT_X", deadzone=0.0)]))
    for i in range(500):
        eng.step(i / 500)
    assert abs(eng.out.lx) < 0.01                          # true rest is +0.021


def test_deadzone_probe_stops_on_button(tmp_path):
    held = set()
    eng, _, _ = make_engine(tmp_path, lambda t: {"buttons": held})
    eng.start_probe()
    eng.step(0.0)
    eng.step(PROBE_DELAY - 0.1)
    assert eng.out.lx == 0
    eng.step(PROBE_DELAY + 11)
    assert eng.out.lx == pytest.approx(0.22)
    held.add(3)
    eng.step(PROBE_DELAY + 11.002)
    assert eng.snapshot()["probe"]["done"]
    assert eng.out.lx == 0


def test_driver_failure_is_reported_not_fatal(tmp_path):
    def boom():
        raise RuntimeError("no driver")
    eng = Engine(DemoBackend(), boom, CalibrationStore(tmp_path / "c.json"))
    eng.set_drive(True)
    eng.step(0.0)
    assert not eng.driving and "no driver" in eng.error


def test_corrupt_calibration_file_is_ignored(tmp_path):
    (tmp_path / "c.json").write_text("{oops")
    assert CalibrationStore(tmp_path / "c.json").get("x") == []


def test_profiles_are_plain_json():
    for path in PROFILES:
        json.loads(path.read_text(encoding="utf-8"))


# ---- SDL backend, against a stand-in for pygame ----
def test_backend_ignores_our_own_virtual_pad(monkeypatch):
    from types import SimpleNamespace as NS

    from bridge.input import PygameBackend

    def joy(iid, guid, name):
        return NS(get_instance_id=lambda: iid, get_guid=lambda: guid, get_name=lambda: name,
                  get_numaxes=lambda: 1, get_axis=lambda i: 0.5, get_numbuttons=lambda: 1,
                  get_button=lambda i: 1, get_numhats=lambda: 0)
    stick = joy(10, "030000004f0400000ab1000000000000", "T.16000M")
    xbox = "030000005e0400008e02000000000000"
    plugged, events = [stick], []
    pg = NS(JOYDEVICEADDED=1, JOYDEVICEREMOVED=2, error=OSError,
            display=NS(init=lambda: None, set_allow_screensaver=lambda v: None),
            joystick=NS(init=lambda: None, get_count=lambda: len(plugged),
                        Joystick=lambda i: plugged[i]),
            event=NS(get=lambda: [events.pop(0) for _ in list(events)]))
    monkeypatch.setitem(__import__("sys").modules, "pygame", pg)
    be = PygameBackend()
    be.open()
    events.append(NS(type=1, device_index=0))                 # SDL announces it again
    assert [d.vidpid for d in be.poll(0)] == ["044f:b10a"]
    be.expect_virtual_pad(1.0)
    plugged.insert(0, joy(11, xbox, "Xbox 360"))              # ours, and it shifts the indexes
    events.append(NS(type=1, device_index=0))
    assert [d.key for d in be.poll(1.1)] == [10]
    plugged.append(joy(12, xbox, "Xbox 360"))                 # a real one later is welcome
    events.append(NS(type=1, device_index=2))
    assert [d.key for d in be.poll(9.0)] == [10, 12]
    events.append(NS(type=2, instance_id=10))
    assert [d.key for d in be.poll(9.1)] == [12]


def test_cars_keep_the_twist_off_the_handbrake():
    from bridge.wizard import moves_for
    assert all(m[1] != "YAW" for m in moves_for("gta5_car"))
    assert not auto_map(dev(1, "Logitech Extreme 3D"), "gta5_car")[0].axis_buttons
