from dataclasses import dataclass
from pathlib import Path

from .regions import REGIONS, Region, repertoire, script
from .sfnt import read_faces

WEIGHTS = (400, 700)
SUFFIXES = (".otf", ".ttf", ".otc", ".ttc")
LICENSE = "SIL Open Font License"
SWITCHED = 0.99


@dataclass(frozen=True)
class Row:
    region: Region
    weight: int
    required: int
    covered: int
    switched: float | None
    problems: tuple


def font_files(paths):
    files = []
    for path in map(Path, paths):
        if path.is_dir():
            files += sorted(item for item in path.rglob("*") if item.suffix.lower() in SUFFIXES)
        else:
            files.append(path)
    return files


def inspect(paths):
    faces = [face for path in font_files(paths) for face in read_faces(path)]
    table = {(face.family, face.weight): face for face in faces}
    return [examine(table, region, weight) for weight in WEIGHTS for region in REGIONS]


def examine(table, region, weight):
    required = repertoire(region)
    face = table.get((region.family, weight))
    if face is None:
        return Row(region, weight, len(required), 0, None, ("no font",))
    missing = sorted(required - face.cmap.keys())
    others = [(other, table[other.family, weight]) for other in REGIONS if other is not region and (other.family, weight) in table]
    switched = min((share_switched(face, other, native) for other, native in others), default=None)
    problems = []
    if missing:
        problems.append(f"missing characters: {len(missing)}, first U+{missing[0]:04X}")
    if LICENSE not in face.license:
        problems.append("the licence is not the SIL Open Font License")
    if face.embedding:
        problems.append("embedding is restricted")
    if switched is not None and switched < SWITCHED:
        problems.append("language tags do not switch the regional forms")
    return Row(region, weight, len(required), len(required) - len(missing), switched, tuple(problems))


def share_switched(face, region, native):
    shared = [codepoint for codepoint in repertoire(region) if script(codepoint) == "hani" and codepoint in face.cmap and face.cmap[codepoint] != native.cmap.get(codepoint)]
    right = sum(face.localized(codepoint, "hani", region.system) == native.cmap.get(codepoint) for codepoint in shared)
    return right / len(shared) if shared else 0.0
