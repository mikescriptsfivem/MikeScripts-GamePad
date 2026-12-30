# Profile format

A profile is a JSON file in [`profiles/`](../profiles/). Every file there shows
up in the app. Only `name`, `source` and `target` are really needed; leave out
anything you want at its default. Mistakes are reported with the entry's name,
such as `axes[2]: unknown target`.

```jsonc
{
  "schema": 2,
  "name": "FiveM - My Stick",
  "game": "gta5_air",            // generic, gta5_air, gta5_car (labels and deadzone preset)
  "update_rate_hz": 500,         // 30..1000
  "precision_scale": 0.4,        // stick scale while a PRECISION button is held

  "devices": [                   // slot 0, 1, 2...
    { "id": "044f:b10a", "name_contains": "T.16000" },   // USB vendor:product, then name
    { "name_contains": "Rudder" }
  ],

  "axes": [{
    "source": 0,                 // axis number
    "device": 0,                 // slot
    "target": "LEFT_X",          // LEFT_X LEFT_Y RIGHT_X RIGHT_Y LT RT RT_LT_SPLIT
    "invert": false,
    "deadzone": null,            // null = from calibration, or 0..0.9
    "anti_deadzone": 0.22,       // the game's own deadzone, to skip
    "expo": 0.2,                 // 0 linear .. 1 very soft near centre
    "smoothing": 0.3,            // 0 off .. 1 strong
    "sensitivity": 1.0,
    "outer_deadzone": 0.01,      // reach 100% this much before the end stop
    "min": -1.0, "max": 1.0,     // range if not calibrated; for LT / RT, min = idle end
    "comment": "kept when saved"
  }],

  "axis_buttons": [{             // an axis that drives two buttons
    "source": 2, "negative": "LB", "positive": "RB",
    "mode": "pulse",             // pulse = proportional taps, switch = on past threshold
    "threshold": 0.5,            // switch only
    "deadzone": null, "expo": 0, // pulse only
    "smoothing": 0.3, "invert": false
  }],

  "buttons": [{ "source": 0, "target": "A" }],
  "hats": [{ "source": 0, "target": "DPAD" }]
}
```

Button targets: `A B X Y LB RB LS RS BACK START GUIDE DPAD_UP DPAD_DOWN
DPAD_LEFT DPAD_RIGHT`, plus `LT_FULL`, `RT_FULL` (trigger fully pressed) and
`PRECISION`.

## Good to know

- **Axis numbers are predictable.** On Windows, SDL orders axes X, Y, Z, Rx, Ry,
  Rz, Slider 0, Slider 1 and numbers only those that exist. If `joy.cpl` shows X,
  Y, Z rotation and one slider, they are axes 0, 1, 2 and 3.
- **`LEFT_Y` normally needs `invert: true`.** Joysticks read positive when pulled
  back, Xbox sticks when pushed forward.
- **`RT_LT_SPLIT`** makes one lever both triggers: push = RT, pull = LT. Best for
  a lever with a centre detent.
- **Calibration isn't in the profile.** It belongs to your unit and is kept in
  `%APPDATA%\MikeScriptGamepad\calibration.json`.
- **v0.1 profiles load unchanged.** Pick a game on the Map page to give them
  deadzone cancelling.
