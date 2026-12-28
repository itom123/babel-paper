from __future__ import annotations

import ctypes
import os
from pathlib import Path

REMOTE_DRIVE = 4


class WrongPlace(ValueError):
    pass


def local(path: str | os.PathLike[str]) -> Path:
    full = Path(path).resolve()
    if full.drive.startswith("\\\\") or os.name == "nt" and ctypes.windll.kernel32.GetDriveTypeW(full.anchor) == REMOTE_DRIVE:
        raise WrongPlace("private notes stay on a local disk, and this is a network folder")
    return full


def private(path: str | os.PathLike[str]) -> Path:
    full = local(path)
    if any((folder / ".git").exists() for folder in (full, *full.parents)):
        raise WrongPlace("private notes do not go into a Git checkout")
    return full


def apart(path: Path, other: Path) -> None:
    if path == other or path.is_relative_to(other) or other.is_relative_to(path):
        raise WrongPlace("this folder must be apart from the snapshot of the tablet")
