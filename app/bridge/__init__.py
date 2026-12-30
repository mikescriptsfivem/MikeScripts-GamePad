"""MikeScript Gamepad - map any joystick / HOTAS to a virtual Xbox controller.

    physical device(s) -> calibrate -> filter -> shape -> virtual Xbox 360 pad

Everything between the device and the pad is pure Python with no hardware
dependency, so it can be unit-tested anywhere (see ``tests/``).
"""

__version__ = "1.0.0"
