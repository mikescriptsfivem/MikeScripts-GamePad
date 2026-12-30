# MikeScript Gamepad

**Fly and drive FiveM / GTA V, or any Xbox-controller game, with a real joystick or HOTAS.**

Many games only understand an Xbox controller. MikeScript Gamepad reads your
stick, throttle and pedals and presents them to the game as one, without losing
the precision you bought the stick for.

![Tuning a stick curve](docs/img/tune.png)

## Why it feels better than a plain remapper

| Problem | What this does |
|---|---|
| GTA V ignores roughly the first 22% of left-stick travel | Skips that zone, so the plane reacts at about **2%** of stick movement instead of **31-34%** in v0.1 |
| An Xbox pad has no rudder axis: yaw is LB / RB, on or off | **Proportional rudder**: taps LB / RB so 30% twist gives 30% yaw input |
| Sticks don't rest at the exact centre | **3-point calibration** per unit: true zero at rest, full 100% at both ends |
| Sensors jitter | **Speed-adaptive filter**: steady when you hold still, almost no lag when you move fast |
| A stick unplugged mid-flight leaves the throttle stuck | Everything releases at once, and reconnects by itself |

The figures come from running both versions on the same simulated input with a
22.3% game deadzone. The pulsed rudder averages out exactly at the pad; how
smoothly a given aircraft follows it depends on the game.

## Quick start (Windows 10 / 11)

1. Double-click **`Install.bat`** once. It sets up Python, the driver and two packages.
2. Plug in your stick and double-click **`MikeScript-Gamepad.bat`**.
3. Press **Start guided setup** and follow the prompts (about 30 seconds).
4. Press **Start bridge** and play.

### Or download the .exe (no Python needed)

1. Install the [ViGEmBus driver](https://github.com/nefarius/ViGEmBus/releases) once.
2. Get `MikeScript-Gamepad-windows.zip` from the
   [latest release](https://github.com/mikescriptsfivem/MikeScripts-GamePad/releases/latest)
   and unzip the whole folder.
3. Run `MikeScript-Gamepad.exe`. Windows may warn that the publisher is unknown,
   because the app isn't code-signed.

No stick at hand? `MikeScript-Gamepad.bat --demo` runs with a simulated one.

**Coming from v0.1?** Run `Install.bat` again. Your old profiles still load.

## The three pages

**Setup** measures your stick and learns each control as you move it. No axis
numbers to look up.

![Guided setup](docs/img/setup.png)

**Map** shows what every control does in the game you picked. Click one, then
move or press what you want. Moving a second device (throttle, pedals) adds it
to the same virtual controller.

![Mapping](docs/img/map.png)

**Tune** draws the exact curve with a live dot. *Find the game's deadzone*
slowly moves the virtual stick in-game; press any button on your stick when
something moves and the value is set for you. It works in any game.

## Supported devices

Any stick, throttle or pedals Windows recognises. These have a ready profile:

| Device | Throttle | Twist | Status |
|---|---|---|---|
| Thrustmaster T.Flight Hotas One | axis 2 | axis 5 | aircraft and car profiles |
| Thrustmaster T.16000M | axis 3 | axis 2 | aircraft |
| Logitech Extreme 3D Pro | axis 3 | axis 2 | aircraft |
| Turtle Beach VelocityOne | run Setup | run Setup | stick and buttons only |

On the Hotas One, unlock the twist and use **5/8-axis mode**. In 4/6-axis mode
the rocker, twist and pedals share one axis.

## GTA V / FiveM controls

Based on the [FiveM control reference](https://docs.fivem.net/docs/game-references/controls/).

| Xbox | Aircraft | Car |
|---|---|---|
| Left stick | roll / pitch | steering |
| RT / LT | throttle up / down | accelerate / brake, reverse |
| LB / RB | yaw left / right | aim / handbrake |
| A | fire weapon | duck |
| L3 | landing gear | horn |
| R3 | weapon camera | - |
| Y | get out | get out |
| View | camera | camera |

Use the car profile in cars: with the aircraft one, twisting would pull the handbrake.

## Troubleshooting

- **The game sees double inputs.** It is reading your real stick too. Install
  [HidHide](https://github.com/nefarius/HidHide/releases), hide the stick, and
  add `.venv\Scripts\pythonw.exe` (or `MikeScript-Gamepad.exe`) to its allowed
  applications so this app can still read it.
- **"ViGEmBus driver isn't running".** Run `Install.bat`, then reboot. The driver
  is [retired but final](https://github.com/nefarius/ViGEmBus/releases) and still
  works on Windows 10 and 11.
- **The stick creeps in-game at rest.** Lower *Cancel game deadzone* on the Tune
  page a little, or run *Find the game's deadzone*.
- **Rudder taps bother you.** Turn off *Proportional taps* for the rudder on the Tune page.
- **Throttle stays at 0 after start.** Move the lever once. This prevents
  surprise throttle before the stick has reported its position.
- **Something crashed.** Attach `%APPDATA%\MikeScriptGamepad\error.log` to an issue.

## How it works

```
stick / throttle / pedals
  -> SDL (raw axes, 500 times a second)
  -> calibrate -> filter -> deadzone -> curve -> cancel game deadzone
  -> ViGEmBus virtual Xbox 360 controller
  -> the game
```

All mapping goes through [`app/bridge/mapper.py`](app/bridge/mapper.py). The app
and the command line share it, and [`tests/`](tests/) checks it.

Command line: `.venv\Scripts\python app\run.py list | monitor | setup | run`.

## Contributing

Profiles for more devices are the most useful thing you can add. See
[docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) and the
[profile format](docs/PROFILE_SCHEMA.md).

## Fair play

This only translates your own movements into controller input. It does not aim,
fire or drive for you. Servers set their own rules, so check them.

[MIT licence](LICENSE)
