# Contributing

## Share a profile

1. Run guided setup, check your buttons, then **Save as**
   `profiles/<game>_<device>.json`.
2. Open a pull request. Say which device and mode switch you used.

If the axis numbers are confirmed, also add the device to `LAYOUTS` in
`app/bridge/devices.py`, so Auto-map gets it right for everyone.

## Code

| File in `app/bridge/` | Job |
|---|---|
| `input.py` | reads devices (SDL), plus the simulated stick |
| `calibration.py` | measures and stores each unit's range, centre and noise |
| `filters.py` | jitter filter, proportional button taps |
| `curves.py` | deadzone, expo, game-deadzone cancelling |
| `mapper.py` | the only place input becomes pad output |
| `output.py` | the virtual controller |
| `engine.py` | the 500 Hz loop |
| `wizard.py` | guided setup and Auto-map |
| `devices.py`, `games.py` | known axis layouts, what buttons do in each game |

`app/gui.py` is the app and `app/run.py` the command line.

Rules: mapping logic lives in `mapper.py` only; everything but `input.py` and
`output.py` must run without hardware; add a test for each fix.

```
pip install pygame-ce pytest
pytest
python app/gui.py --demo
```

## Release

Publish a release on GitHub with a new tag such as `v1.0.0`. A few minutes later
the Windows app is built, tested and attached to it.
