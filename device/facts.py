from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

FOLDERS = ("/home/root/xovi", "/home/root/shims", "/home/root/babel-paper", "/home/root/.vellum")
NAMES = ("machine", "arch", "os", "free_kb", "end")


class FactsError(ValueError):
    pass


@dataclass(frozen=True)
class Facts:
    machine: str
    arch: str
    firmware: str
    free_kb: int
    folders: tuple[str, ...] = ()


def parse(text: str) -> Facts:
    values: dict[str, str] = {}
    folders: list[str] = []
    for number, line in enumerate(text.splitlines(), 1):
        name, _, value = (part.strip() for part in line.partition("="))
        if not name and not value:
            continue
        if "end" in values:
            raise FactsError(f"line {number} comes after the end of the facts")
        if name == "exists" and value in FOLDERS and value not in folders:
            folders.append(value)
        elif name in NAMES and name not in values and value:
            values[name] = value
        else:
            raise FactsError(f"line {number} is not a fact: {line.strip()!r}")
    missing = [name for name in NAMES if name not in values]
    if missing:
        raise FactsError(f"these facts are missing: {', '.join(missing)}")
    if values["end"] != "1" or not (values["free_kb"].isascii() and values["free_kb"].isdigit()):
        raise FactsError("the facts are damaged")
    return Facts(values["machine"], values["arch"], values["os"], int(values["free_kb"]), tuple(folders))


def load(path: Path) -> Facts:
    data = path.read_bytes()
    encoding = "utf-16" if data[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    try:
        return parse(data.decode(encoding))
    except UnicodeDecodeError as error:
        raise FactsError("the facts are not text") from error
