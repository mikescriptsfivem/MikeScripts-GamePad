# Changelog

## 1.0.0

### Precision
- Game-deadzone cancelling, with GTA V / FiveM presets and an in-game finder
- Proportional rudder on LB / RB
- Per-unit calibration (centre, both ends, noise), stored apart from profiles
- Speed-adaptive jitter filter, hold-for-fine-control button
- 500 Hz loop on absolute deadlines (was about 120 Hz)

### Fixed
- Trigger deadzone was applied at half throttle instead of at idle
- Hotas One profile used only the front half of the throttle lever
- Auto-map put the gas on the twist of 4-axis sticks (Extreme 3D Pro, T.16000M)
- D-pad, curves, comments and extra devices were lost when saving from the app
- An unplugged stick kept sending its last input
- The app could pick up its own virtual controller as an input device
- A missing driver was reported as a missing package
- Button names didn't match what GTA does (horn, handbrake, reload and others)
- Launcher couldn't find Python 3.13, which the installer accepts

### New
- Rebuilt app: guided setup, click-to-map, live curve editor, several devices at once
- Demo mode, automated tests, Windows .exe release build
