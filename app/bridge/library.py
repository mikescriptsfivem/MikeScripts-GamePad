"""Where profiles live and which one suits the connected device."""

from __future__ import annotations

import sys
from pathlib import Path

from .profile import Profile, ProfileError

if getattr(sys, "frozen", False):                      # packaged .exe
    PROFILES_DIR = Path(sys.executable).resolve().parent / "profiles"
else:
    PROFILES_DIR = Path(__file__).resolve().parent.parent.parent / "profiles"
DEFAULT_PROFILE = PROFILES_DIR / "generic_flight.json"


def discover_profiles(folder: str | Path = PROFILES_DIR) -> tuple[list[tuple[Path, Profile]], list[str]]:
    """Every profile in a folder, plus a readable message for each broken file."""
    good, bad = [], []
    for path in sorted(Path(folder).glob("*.json")):
        try:
            good.append((path, Profile.load(path)))
        except (OSError, ProfileError) as exc:
            bad.append(f"{path.name}: {exc}")
    return good, bad


def best_profile(profiles, name: str, vidpid: str):
    """The first profile made for this device, or None."""
    for path, p in profiles:
        hints = p.devices or [{"name_contains": p.device_name_contains}]
        for h in hints[:1]:
            hint = (h.get("name_contains") or "").lower()
            if (h.get("id") and h["id"].lower() == vidpid) or (hint and hint in name.lower()):
                return path, p
    return None
