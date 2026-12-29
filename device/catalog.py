from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from device.versions import Relation

HERE = Path(__file__).resolve().parent
ITEM_KINDS = ("file", "tree", "directory", "link")


@dataclass(frozen=True)
class Source:
    recipe: str
    name: str
    url: str
    sha512: str

    @property
    def place(self) -> str:
        return f"{self.recipe}/{self.name}"


@dataclass(frozen=True)
class Edit:
    path: str
    old: str
    new: str


@dataclass(frozen=True)
class Item:
    kind: str
    path: str
    source: str = ""
    member: str = ""
    mode: str = ""
    target: str = ""
    edits: tuple[Edit, ...] = ()

    @classmethod
    def load(cls, data: dict) -> Item:
        kinds = [kind for kind in ITEM_KINDS if kind in data]
        if len(kinds) != 1:
            raise ValueError(f"an install item needs exactly one of {', '.join(ITEM_KINDS)}: {data}")
        rest = {key: value for key, value in data.items() if key != kinds[0]}
        rest["edits"] = tuple(Edit(**edit) for edit in rest.get("edits", ()))
        return cls(kinds[0], data[kinds[0]], **rest)


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    recipe: str
    part: str
    license: str
    status: str
    depends: tuple[Relation, ...]
    provides: tuple[str, ...]
    sources: tuple[Source, ...]
    install: tuple[Item, ...]
    omitted: tuple[str, ...]

    @classmethod
    def load(cls, name: str, data: dict) -> Package:
        recipe = data["recipe"]
        return cls(
            name=name,
            version=data["version"],
            recipe=recipe,
            part=data.get("part", ""),
            license=data["license"],
            status=data["status"],
            depends=tuple(Relation.parse(text) for text in data["depends"]),
            provides=tuple(data.get("provides", ())),
            sources=tuple(Source(recipe=recipe, **source) for source in data["sources"]),
            install=tuple(Item.load(item) for item in data["install"]),
            omitted=tuple(data.get("omitted", ())),
        )


@dataclass(frozen=True)
class Catalog:
    repository: str
    commit: str
    epoch: int
    packages: dict[str, Package]

    @classmethod
    def load(cls, path: Path = HERE / "catalog.json") -> Catalog:
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            repository=data["repository"],
            commit=data["commit"],
            epoch=data["epoch"],
            packages={name: Package.load(name, item) for name, item in data["packages"].items()},
        )

    def provider(self, name: str) -> Package | None:
        if name in self.packages:
            return self.packages[name]
        found = [package for package in self.packages.values() if name in package.provides]
        return found[0] if len(found) == 1 else None


@dataclass(frozen=True)
class Feature:
    name: str
    title: str
    packages: tuple[str, ...]
    checks: tuple[str, ...]
    note: str = ""
    covered_by: str = ""


@dataclass(frozen=True)
class Build:
    qt: str = ""
    system: dict[str, str] = field(default_factory=dict)
    staging: str = ""


@dataclass(frozen=True)
class Profile:
    title: str
    package: str
    machine: str
    arch: str
    other_models: dict[str, str]
    builds: dict[str, Build]
    foundation: tuple[str, ...]
    sets: dict[str, tuple[str, ...]]
    features: dict[str, Feature]
    risks: dict[str, str]
    refused: dict[str, str]
    palette: dict

    @property
    def firmware(self) -> tuple[str, ...]:
        return tuple(self.builds)

    @classmethod
    def load(cls, path: Path = HERE / "profile.json") -> Profile:
        data = json.loads(path.read_text(encoding="utf-8"))
        features = {
            name: Feature(
                name=name,
                title=item["title"],
                packages=tuple(item["packages"]),
                checks=tuple(item["checks"]),
                note=item.get("note", ""),
                covered_by=item.get("covered_by", ""),
            )
            for name, item in data["features"].items()
        }
        return cls(
            title=data["title"],
            package=data["model"]["package"],
            machine=data["model"]["machine"],
            arch=data["model"]["arch"],
            other_models=data["other_models"],
            builds={
                name: Build(item.get("qt", ""), item.get("system", {}), item.get("staging", ""))
                for name, item in data["firmware"]["builds"].items()
            },
            foundation=tuple(data["foundation"]),
            sets={name: tuple(items) for name, items in data["sets"].items()},
            features=features,
            risks=data["risks"],
            refused=data["refused"],
            palette=data["palette"],
        )
