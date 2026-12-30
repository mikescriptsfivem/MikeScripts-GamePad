"""MikeScript Gamepad, command line.

    python run.py list                 detected devices
    python run.py monitor              live axis / button view (no driver needed)
    python run.py setup --profile P    guided setup, saved to P
    python run.py run --profile P      start the bridge
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from bridge import __version__
from bridge.calibration import CalibrationStore
from bridge.devices import axis_label, identify_brand
from bridge.engine import Engine, resolve_slots
from bridge.input import DemoBackend, PygameBackend
from bridge.library import DEFAULT_PROFILE
from bridge.profile import ButtonMap, Profile, ProfileError
from bridge.wizard import SetupWizard, apply_wizard, moves_for

BIND = ["A", "B", "X", "Y", "LB", "RB", "LT_FULL", "RT_FULL", "LS", "RS", "START", "BACK",
        "PRECISION"]


def key_pressed() -> str:
    """Non-blocking console key ('' if none)."""
    if sys.platform == "win32":
        import msvcrt
        return msvcrt.getwch() if msvcrt.kbhit() else ""
    import select
    return sys.stdin.read(1) if select.select([sys.stdin], [], [], 0)[0] else ""


def first_device(backend, profile: Profile, index: int | None):
    devices = backend.poll(time.perf_counter())
    if not devices:
        sys.exit("No devices found. Plug in your stick and try again.")
    if index is not None:
        if not 0 <= index < len(devices):
            sys.exit(f"No device {index}: found {len(devices)}. See `run.py list`.")
        return devices[index]
    return resolve_slots(profile, devices)[0]


def cmd_list(backend) -> None:
    devices = backend.poll(time.perf_counter())
    if not devices:
        sys.exit("No devices found. Plug in your stick and try again.")
    for i, d in enumerate(devices):
        print(f"[{i}] {d.name}  ({identify_brand(d.name)}, id {d.vidpid}, "
              f"{len(d.axes)} axes, {len(d.buttons)} buttons, {len(d.hats)} hats)")


def cmd_monitor(backend, index) -> None:
    dev = first_device(backend, Profile(), index)
    print(f"{dev.name} (Ctrl+C to exit)\n")
    lo, hi, lines = list(dev.axes), list(dev.axes), 0
    while True:
        found = next((d for d in backend.poll(time.perf_counter()) if d.key == dev.key), None)
        if found is None:
            sys.exit("\nDevice unplugged.")
        dev = found
        out = []
        for i, v in enumerate(dev.axes):
            lo[i], hi[i] = min(lo[i], v), max(hi[i], v)
            n = round((v + 1) * 15)
            out.append(f"axis {i:<2} {axis_label(dev, i):<14} {v:+.4f}  [{'#' * n:<30}]  "
                       f"{lo[i]:+.3f} .. {hi[i]:+.3f}")
        out.append("buttons: " + (" ".join(str(i) for i, b in enumerate(dev.buttons) if b) or "-"))
        out.append(f"hats: {dev.hats}")
        if lines:
            print(f"\033[{lines}A", end="")
        print("\n".join(f"\033[K{line}" for line in out), flush=True)
        lines = len(out)
        time.sleep(1 / 30)


def cmd_setup(backend, path: Path, index, axes=True, buttons=True) -> None:
    profile = Profile.load(path) if path.exists() else Profile(name=path.stem)
    dev = first_device(backend, profile, index)
    print(f"Setting up {dev.name}\n")
    if axes:
        wiz, shown = SetupWizard(len(dev.axes), moves_for(profile.game)), ""
        while wiz.state != "done":
            now = time.perf_counter()
            dev = next((d for d in backend.poll(now) if d.key == dev.key), None)
            if dev is None:
                sys.exit("Device unplugged.")
            wiz.feed(dev.axes, now)
            hint = {"sweep": "  [Enter when finished]", "move": "  [Enter to skip]"}
            text = (f"{wiz.warning} " if wiz.warning else "") + wiz.prompt + hint.get(wiz.state, "")
            if text != shown:
                print("> " + text)
                shown = text
            if key_pressed() in ("\r", "\n"):
                wiz.next()
            time.sleep(1 / 250)
        CalibrationStore().set(dev.guid, wiz.cals)
        apply_wizard(wiz, profile)
    if buttons:
        profile.buttons = []
        for target in BIND:
            print(f"> Press the button for {target}  [Enter to skip]")
            down = list(dev.buttons)
            while True:
                dev = next((d for d in backend.poll(time.perf_counter()) if d.key == dev.key), None)
                if dev is None:
                    sys.exit("Device unplugged.")
                hit = next((i for i, b in enumerate(dev.buttons) if b and not down[i]), None)
                down = list(dev.buttons)
                if hit is not None:
                    profile.buttons.append(ButtonMap(hit, target))
                    break
                if key_pressed() in ("\r", "\n"):
                    break
                time.sleep(1 / 250)
    profile.devices = profile.devices or [{}]
    profile.devices[0] = {"id": dev.vidpid, "name_contains": dev.name}
    profile.save(path)
    print(f"\nSaved to {path}")


def cmd_run(backend, path: Path, index) -> None:
    profile = Profile.load(path)
    if index is not None:
        profile.devices, profile.device_name_contains = [], None
        profile.device_index = index
    eng = Engine(backend)
    eng.set_profile(profile)
    eng.set_drive(True)
    eng.start()
    print(f"{profile.name}\nBridge starting. Ctrl+C to stop.")
    try:
        while eng.is_alive():
            time.sleep(0.5)
            s = eng.snapshot()
            if s["error"]:
                sys.exit(f"\nError: {s['error']}")
            names = ", ".join(d.name if d else "(not connected)" for d in s["slots"]) or "no device"
            print(f"\r\033[K{s['hz']:.0f} Hz  {names}", end="", flush=True)
    finally:
        eng.stop()
        eng.join(2)
        print("\nStopped. Virtual pad released.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="mikescript-gamepad", description="Any joystick to a virtual Xbox pad.")
    ap.add_argument("--version", action="version", version=__version__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, text in (("list", "detected devices"), ("monitor", "live input view"),
                       ("setup", "calibrate, find axes, bind buttons"),
                       ("calibrate", "calibrate and find axes only"),
                       ("bind", "bind buttons only"), ("run", "start the bridge")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--demo", action="store_true", help="use a simulated stick")
        if name != "list":
            p.add_argument("--device", type=int, default=None)
        if name in ("setup", "calibrate", "bind", "run"):
            p.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    a = ap.parse_args(argv)
    backend = DemoBackend() if a.demo else PygameBackend()
    try:
        if a.cmd == "run":
            cmd_run(backend, a.profile, a.device)      # the engine opens the backend itself
            return 0
        backend.open()
        time.sleep(0.2)
        if a.cmd == "list":
            cmd_list(backend)
        elif a.cmd == "monitor":
            cmd_monitor(backend, a.device)
        else:
            cmd_setup(backend, a.profile, a.device, a.cmd != "bind", a.cmd != "calibrate")
    except KeyboardInterrupt:
        print()
    except FileNotFoundError as exc:
        sys.exit(f"Profile not found: {exc.filename}")
    except ProfileError as exc:
        sys.exit(f"Profile problem: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
