from __future__ import annotations

import re
from dataclasses import dataclass

DIGIT, LETTER, SUFFIX, NUMBER, HASH, REVISION, END, EARLY_SUFFIX = 7, 6, 5, 4, 3, 2, 1, 0
SUFFIXES = {
    "alpha": (EARLY_SUFFIX, 0),
    "beta": (EARLY_SUFFIX, 1),
    "pre": (EARLY_SUFFIX, 2),
    "rc": (EARLY_SUFFIX, 3),
    "cvs": (SUFFIX, 0),
    "svn": (SUFFIX, 1),
    "git": (SUFFIX, 2),
    "hg": (SUFFIX, 3),
    "p": (SUFFIX, 4),
}
VERSION = re.compile(
    r"(?P<digits>\d+(?:\.\d+)*)(?P<letter>[a-z]?)(?P<suffixes>(?:_[a-z]+\d*)*)"
    r"(?:~(?P<hash>[0-9a-f]+))?(?:-r(?P<revision>\d+))?",
    re.ASCII,
)
RELATION = re.compile(
    r"(?P<deny>!?)(?P<name>[A-Za-z0-9][A-Za-z0-9+._-]*)(?:(?P<sign>>=|<=|=|<|>)(?P<version>[^\s<>=]+))?",
    re.ASCII,
)


def tokens(version: str) -> list[tuple[int, int | str]]:
    match = VERSION.fullmatch(version)
    if not match:
        raise ValueError(f"{version!r} is not a package version")
    found: list[tuple[int, int | str]] = [(DIGIT, part) for part in match["digits"].split(".")]
    if match["letter"]:
        found.append((LETTER, match["letter"]))
    for name, number in re.findall(r"_([a-z]+)(\d*)", match["suffixes"]):
        if name not in SUFFIXES:
            raise ValueError(f"{version!r} has the unknown suffix {name!r}")
        found.append(SUFFIXES[name])
        if number:
            found.append((NUMBER, int(number)))
    if match["hash"]:
        found.append((HASH, match["hash"]))
    if match["revision"]:
        found.append((REVISION, int(match["revision"])))
    return [*found, (END, 0)]


def compare(left: str, right: str) -> int:
    for position, (one, two) in enumerate(zip(tokens(left), tokens(right))):
        if one[0] != two[0]:
            return 1 if one[0] > two[0] else -1
        first, second = one[1], two[1]
        if one[0] == DIGIT and not (position and "0" in (first[0], second[0])):
            first, second = int(first), int(second)
        if first != second:
            return 1 if first > second else -1
    return 0


@dataclass(frozen=True)
class Relation:
    name: str
    deny: bool = False
    sign: str = ""
    version: str = ""

    @classmethod
    def parse(cls, text: str) -> Relation:
        match = RELATION.fullmatch(text)
        if not match:
            raise ValueError(f"{text!r} is not a package relation")
        if match["version"]:
            tokens(match["version"])
        return cls(match["name"], bool(match["deny"]), match["sign"] or "", match["version"] or "")

    def accepts(self, version: str) -> bool:
        if not self.sign:
            return True
        order = compare(version, self.version)
        return {">=": order >= 0, "<=": order <= 0, "=": order == 0, "<": order < 0, ">": order > 0}[self.sign]

    def __str__(self) -> str:
        return f"{'!' if self.deny else ''}{self.name}{self.sign}{self.version}"
