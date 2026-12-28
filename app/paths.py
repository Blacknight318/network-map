"""Locate immutable application assets and persistent user state separately."""
from pathlib import Path
import sys


def asset_root() -> Path:
    # PyInstaller sets module __file__ inside its bundled application directory.
    return Path(__file__).resolve().parents[1]


def state_root() -> Path:
    # A one-folder executable keeps user state alongside the executable, not in
    # PyInstaller's internal asset directory or the caller's working directory.
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]
