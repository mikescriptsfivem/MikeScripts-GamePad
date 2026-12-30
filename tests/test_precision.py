"""The precision guarantees, checked numerically."""

import math
import random

import pytest
from bridge.calibration import AxisCal, measure_axis
from bridge.curves import normalize_stick, shape_stick, shape_trigger
from bridge.filters import OneEuroFilter, PulseModulator
from bridge.mapper import Mapper, PadState
from bridge.output import to_report
from bridge.profile import AxisButtonsMap, AxisMap, ButtonMap, HatMap, Profile

GAME_DZ = 7300 / 32767


def game_sees(out, dz=GAME_DZ):
    """A game with an inner deadzone, rescaled to full range."""
    return 0.0 if abs(out) <= dz else math.copysign((abs(out) - dz) / (1 - dz), out)


def one_axis(raw, cal=None, **kw):
    m = Mapper(Profile(axes=[AxisMap(0, "LEFT_X", **kw)]), [[cal]])
    return m.update([([raw], [], [])], 0.0).lx


def test_off_centre_stick_is_zero_at_rest_and_full_at_both_ends():
    assert normalize_stick(0.1, -0.9, 0.1, 1.0) == 0
    assert normalize_stick(1.0, -0.9, 0.1, 1.0) == 1
    assert normalize_stick(-0.9, -0.9, 0.1, 1.0) == -1


def test_shape_is_monotonic_symmetric_and_reaches_full():
    kw = dict(deadzone=0.03, outer=0.02, expo=0.4, anti=0.22)
    vals = [shape_stick(i / 1000, **kw) for i in range(-1000, 1001)]
    assert vals == sorted(vals)
    assert vals[0] == -1 and vals[-1] == 1
    assert all(a == pytest.approx(-b) for a, b in zip(vals, reversed(vals)))


def test_game_deadzone_is_cancelled():
    """Small physical movements reach the game instead of vanishing."""
    def first_response(**kw):
        return next(i / 1000 for i in range(1001) if game_sees(one_axis(i / 1000, **kw)) > 0)
    assert first_response(deadzone=0.06, expo=0.2) > 0.25              # v0.1 settings
    assert first_response(deadzone=0.015, anti_deadzone=0.22, expo=0.2) < 0.03


def test_linear_settings_are_linear_after_the_game():
    for i in range(1, 101):
        x = i / 100
        assert game_sees(one_axis(x, deadzone=0.0, anti_deadzone=GAME_DZ)) == pytest.approx(x)


def test_centred_stick_never_creeps_in_game():
    assert game_sees(one_axis(0.0151, deadzone=0.015, anti_deadzone=0.22)) == 0


def test_trigger_deadzone_is_at_idle_not_at_half():
    m = Mapper(Profile(axes=[AxisMap(0, "RT", deadzone=0.05)]))
    t = 0.0
    def rt(raw):
        nonlocal t
        t += 0.01
        return m.update([([raw], [], [])], t).rt
    assert rt(-1.0) == 0 and rt(-0.92) == 0
    assert rt(0.02) > rt(0.0) > rt(-0.02)      # v0.1 had a flat spot here
    assert rt(1.0) == 1
    assert shape_trigger(0.5) == 0.5


def test_filter_removes_jitter_without_lagging_fast_moves():
    rng = random.Random(1)
    f = OneEuroFilter(0.3)
    noise = [rng.gauss(0, 0.003) for _ in range(2000)]
    out = [f(n, i / 500) for i, n in enumerate(noise)][500:]
    rms = lambda s: math.sqrt(sum(v * v for v in s) / len(s))
    assert rms(out) < 0.5 * rms(noise)
    # centre -> full in 100 ms, a hard flick
    f = OneEuroFilter(0.3)
    worst = 0
    for i in range(200):
        x = min(1.0, max(0.0, (i - 50) / 50))
        worst = max(worst, abs(f(x, i / 500) - x))
    assert worst < 0.06       # 6% behind during the flick = 6 ms


@pytest.mark.parametrize("duty", [0.1, 0.3, 0.5, 0.8])
@pytest.mark.parametrize("rate", [125, 500])
def test_pulse_average_equals_twist(duty, rate):
    p = PulseModulator()
    n = rate * 20
    states = [p(duty, i / rate) for i in range(n)]
    assert sum(states) / n == pytest.approx(duty, abs=0.02)
    # every press and release is long enough for a 30 fps game to see
    runs, length = [], 1
    for a, b in zip(states, states[1:]):
        if a == b:
            length += 1
        else:
            runs.append(length)
            length = 1
    assert min(runs[1:]) / rate >= 0.0329


def test_pulse_extremes_are_solid():
    p = PulseModulator()
    assert not any(p(0.0, i / 100) for i in range(100))
    assert all(p(1.0, 1 + i / 100) for i in range(100))


def test_quantisation_limits():
    assert to_report(PadState(lx=-1, ly=1, rt=1, buttons={"A", "DPAD_LEFT"})) == \
        (0x1004, 0, 255, -32767, 32767, 0, 0)


def test_calibration_measures_centre_and_noise():
    c = measure_axis([0.02, 0.021, 0.019], [-0.98, 0.99], [0.03, 0.031])
    assert c.center == pytest.approx(0.0252, abs=0.002)
    assert 0.01 <= c.deadzone < 0.03
    lever = measure_axis([1.0] * 3, [-1.0, 1.0], [0.99] * 3)
    assert lever.center is None and lever.idle == "hi"
    assert measure_axis([0], [-0.05, 0.05], [0]) is None


def test_calibrated_inverted_throttle():
    cal = AxisCal(-0.97, 0.95, None, "hi", 0.01)
    m = Mapper(Profile(axes=[AxisMap(0, "RT")]), [[cal]])
    assert m.update([([0.95], [], [])], 0).rt == 0
    assert m.update([([-0.97], [], [])], 1).rt == 1


def test_no_surprise_throttle_at_startup():
    """Windows can report mid-travel until the stick sends its first packet."""
    m = Mapper(Profile(axes=[AxisMap(0, "RT", min=1.0, max=-1.0)]))
    assert m.update([([0.0], [], [])], 0).rt == 0
    assert m.update([([0.0], [], [])], 1).rt == 0
    assert m.update([([-0.2], [], [])], 2).rt > 0.5


def test_unplugged_device_releases_everything():
    p = Profile(axes=[AxisMap(0, "RT")], buttons=[ButtonMap(0, "A")],
                axis_buttons=[AxisButtonsMap(1, "LB", "RB", mode="pulse")])
    m = Mapper(p)
    m.update([([-1, 0], [False], [])], 0)
    st = m.update([([1, 1], [True], [])], 0.1)
    assert st.rt == 1 and st.buttons == {"A", "RB"}
    assert m.update([None], 0.2) == PadState()


def test_precision_hold_scales_sticks_only():
    p = Profile(axes=[AxisMap(0, "LEFT_X", deadzone=0), AxisMap(1, "RT")],
                buttons=[ButtonMap(0, "PRECISION")], precision_scale=0.4)
    m = Mapper(p)
    m.update([([0, -1], [True], [])], 0)
    st = m.update([([1, 1], [True], [])], 1)
    assert st.lx == pytest.approx(0.4) and st.rt == 1 and not st.buttons


def test_opposite_dpad_cancels_and_hat_maps():
    p = Profile(buttons=[ButtonMap(0, "DPAD_LEFT")], hats=[HatMap(0)])
    m = Mapper(p)
    assert m.update([([], [False], [(1, 1)])], 0).buttons == {"DPAD_RIGHT", "DPAD_UP"}
    assert m.update([([], [True], [(1, 0)])], 0).buttons == set()
