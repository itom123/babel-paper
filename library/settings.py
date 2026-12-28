import hashlib
import hmac
import json
import os
import re
import secrets
from pathlib import Path
from typing import NamedTuple

DEFAULT = Path.home() / ".babel-paper" / "library.json"
PORT = 8760
COST = {"n": 2**15, "r": 8, "p": 3, "maxmem": 64 * 1024 * 1024, "dklen": 32}
KIND = "scrypt-32768-8-3"
PASSWORD = re.compile(r"[!-$&-~]{12,128}")


class Wrong(Exception):
    pass


class Settings(NamedTuple):
    enabled: bool
    owner: str
    verifier: str
    database: Path
    vault: Path
    reading_room: Path | None
    port: int


def _matches(pattern: str, value) -> bool:
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def _is_full_path(value) -> bool:
    return isinstance(value, str) and Path(value).is_absolute()


CHECKS = {
    "enabled": lambda value: isinstance(value, bool),
    "owner": lambda value: _matches(r"[a-z0-9_]{3,32}", value),
    "verifier": lambda value: _matches(rf"{KIND}:[0-9a-f]{{32}}:[0-9a-f]{{64}}", value),
    "database": _is_full_path,
    "vault": _is_full_path,
    "reading_room": lambda value: value is None or _is_full_path(value),
    "port": lambda value: type(value) is int and 1024 <= value <= 65535,
}


def checked(said) -> Settings:
    if not isinstance(said, dict):
        raise Wrong("The settings must be a JSON object.")
    if strange := sorted(said.keys() - CHECKS.keys()):
        raise Wrong(f"Unknown settings: {', '.join(strange)}.")
    if wrong := [name for name, is_correct in CHECKS.items() if name not in said or not is_correct(said[name])]:
        raise Wrong(f"Missing or incorrect settings: {', '.join(wrong)}.")
    paths = {name: Path(said[name]) for name in ("database", "vault", "reading_room") if said[name] is not None}
    return Settings(**{**said, **paths})


def read(path: Path) -> Settings:
    try:
        said = json.loads(path.read_text(encoding="utf-8-sig"))
    except OSError:
        raise Wrong(f"There are no settings at {path}. Run setup first.") from None
    except ValueError:
        raise Wrong(f"{path} is not correct JSON.") from None
    return checked(said)


def write(path: Path, settings: Settings) -> None:
    said = {name: str(value) if isinstance(value, Path) else value for name, value in settings._asdict().items()}
    checked(said)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as out:
        out.write(json.dumps(said, indent=2) + "\n")


def verifier(password: str, salt: bytes) -> str:
    return f"{KIND}:{salt.hex()}:{hashlib.scrypt(password.encode('utf-8'), salt=salt, **COST).hex()}"


def new_verifier(password: str) -> str:
    if not PASSWORD.fullmatch(password):
        raise Wrong("Use 12 to 128 letters, digits and signs, without spaces and without %.")
    return verifier(password, secrets.token_bytes(16))


def is_password(password: str, kept: str) -> bool:
    return hmac.compare_digest(verifier(password, bytes.fromhex(kept.split(":")[1])), kept)
