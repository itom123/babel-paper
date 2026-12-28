from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

FOLDERS = ("/home/root/xovi", "/home/root/shims", "/home/root/babel-paper", "/home/root/.vellum")
SYSTEM_FILES = ("/usr/bin/xochitl", "/usr/lib/libQt6Core.so.6")
NAMES = ("machine", "arch", "os", "free_kb", "end")
SYSTEM_FILE = re.compile(r"([0-9a-f]{64}) +(\S+)")


class FactsError(ValueError):
    pass


@dataclass(frozen=True)
class Facts:
    machine: str
    arch: str
    firmware: str
    free_kb: int
    folders: tuple[str, ...] = ()
    system: dict[str, str] = field(default_factory=dict)


def parse(text: str) -> Facts:
    values: dict[str, str] = {}
    folders: list[str] = []
    system: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        name, _, value = (part.strip() for part in line.partition("="))
        hashed = SYSTEM_FILE.fullmatch(value) if name == "sha256" else None
        if not name and not value:
            continue
        if "end" in values:
            raise FactsError(f"line {number} comes after the end of the facts")
        if name == "exists" and value in FOLDERS and value not in folders:
            folders.append(value)
        elif hashed and hashed[2] in SYSTEM_FILES and hashed[2] not in system:
            system[hashed[2]] = hashed[1]
        elif name in NAMES and name not in values and value:
            values[name] = value
        else:
            raise FactsError(f"line {number} is not a fact: {line.strip()!r}")
    missing = [name for name in NAMES if name not in values]
    if missing:
        raise FactsError(f"these facts are missing: {', '.join(missing)}")
    if values["end"] != "1" or not (values["free_kb"].isascii() and values["free_kb"].isdigit()):
        raise FactsError("the facts are damaged")
    return Facts(values["machine"], values["arch"], values["os"], int(values["free_kb"]), tuple(folders), system)


def load(path: Path) -> Facts:
    data = path.read_bytes()
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        return parse(data.decode(encoding))
    except UnicodeDecodeError as error:
        raise FactsError("the facts are not text") from error
