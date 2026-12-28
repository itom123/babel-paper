from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from device.catalog import Catalog, Package

FIELD = re.compile(r"^[ \t]*([A-Za-z_]\w*)=(\"[^\"]*\"|'[^']*'|[^\s\"']*)", re.M)
FUNCTION = re.compile(r"^([A-Za-z_]\w*)[ \t]*\(\)[ \t]*\{\n(.*?)^\}", re.M | re.S)
INNER_PACKAGE = re.compile(r"^([ \t]+)package[ \t]*\(\)[ \t]*\{\n(.*?)^\1\}", re.M | re.S)
VARIABLE = re.compile(r"\$\{?(\w+)\}?")
HOME_PATH = re.compile(r"/home/root/[^\s;]+")


def expand(value: str, fields: dict[str, str]) -> str:
    return VARIABLE.sub(lambda match: fields.get(match[1], match[0]), value)


@dataclass(frozen=True)
class Recipe:
    fields: dict[str, str]
    functions: dict[str, str]

    @classmethod
    def parse(cls, text: str) -> Recipe:
        text = text.replace("\r\n", "\n")
        fields: dict[str, str] = {}
        for name, value in FIELD.findall(FUNCTION.sub("", text)):
            if value[:1] in ("'", '"'):
                value = value[1:-1]
            fields[name] = expand(value, fields)
        return cls(fields, dict(FUNCTION.findall(text)))

    @property
    def version(self) -> str:
        return f"{self.fields['pkgver']}-r{self.fields['pkgrel']}"

    def field(self, name: str, part: str = "") -> str:
        if part:
            for key, value in FIELD.findall(self.functions[part]):
                if key == name:
                    return expand(value.strip("\"'"), self.fields)
        return self.fields.get(name, "")

    def sources(self) -> dict[str, tuple[str, str]]:
        words = self.fields.get("sha512sums", "").split()
        sums = dict(zip(words[1::2], words[0::2]))
        found = {}
        for text in self.fields.get("source", "").split():
            name, mark, url = text.partition("::")
            if not mark:
                name, url = text.rsplit("/", 1)[-1], text
            found[name] = (url, sums.get(name, ""))
        return found

    def package_lines(self, part: str = "") -> list[str]:
        body = self.functions.get(part or "package", "")
        if part:
            inner = INNER_PACKAGE.search(body)
            body = inner[2] if inner else ""
        body = re.sub(r"\\\n\s*", " ", body)
        fields = {**self.fields, "pkgdir": "", "subpkgdir": "", "srcdir": ""}
        return [expand(re.sub(r"[\"']", "", line), fields).strip() for line in body.splitlines()]


def covered(path: str, package: Package) -> bool:
    places = [*(item.path for item in package.install), *package.omitted]
    trees = [item.path for item in package.install if item.kind == "tree"]
    return any(place == path or place.startswith(path + "/") for place in places) or any(
        path.startswith(tree + "/") for tree in trees
    )


def compare_install(package: Package, recipe: Recipe) -> list[str]:
    lines = recipe.package_lines(package.part)
    found = []
    modes = {}
    for line in lines:
        words = line.split()
        if len(words) == 4 and words[0] == "install" and words[1].startswith("-Dm"):
            modes[words[3]] = words[1][3:]
    upstream = {path for line in lines for path in HOME_PATH.findall(line)}
    for path in sorted(upstream):
        if not covered(path.rstrip("/"), package):
            found.append(f"{package.name}: the recipe also installs {path}")
    for item in package.install:
        parent = item.path.rsplit("/", 1)[0]
        if item.path not in upstream and not (item.kind == "tree" and parent in upstream):
            found.append(f"{package.name}: the recipe does not install {item.path}")
        if item.kind == "file" and item.mode[-3:] != modes.get(item.path, ""):
            found.append(f"{package.name}: {item.path} has mode {modes.get(item.path, 'none')}, not {item.mode}")
    return found


def compare_package(package: Package, recipe: Recipe) -> list[str]:
    expected = {
        "version": (package.version, recipe.version),
        "license": (package.license, recipe.field("license", package.part)),
        "status": (package.status, recipe.fields.get("status") or "maintained"),
        "depends": (" ".join(map(str, package.depends)), " ".join(recipe.field("depends", package.part).split())),
        "provides": (" ".join(package.provides), " ".join(recipe.field("provides", package.part).split())),
    }
    found = [
        f"{package.name}: {name} is {theirs or 'empty'}, not {ours or 'empty'}"
        for name, (ours, theirs) in expected.items()
        if ours != theirs
    ]
    upstream = recipe.sources()
    for source in package.sources:
        if upstream.get(source.name) != (source.url, source.sha512):
            found.append(f"{package.name}: the source {source.name} is different")
    return [*found, *compare_install(package, recipe)]


def audit(catalog: Catalog, refused: dict[str, str], checkout: Path) -> list[str]:
    folder = checkout / "packages"
    names = {path.parent.name: path for path in folder.glob("*/VELBUILD")}
    if not names:
        return [f"{folder} has no recipes"]
    recipes = {name: Recipe.parse(path.read_text(encoding="utf-8")) for name, path in names.items()}
    found = []
    for package in catalog.packages.values():
        if package.recipe not in recipes:
            found.append(f"{package.name}: the recipe {package.recipe} is missing")
        elif package.part and package.part not in recipes[package.recipe].functions:
            found.append(f"{package.name}: the recipe part {package.part} is missing")
        else:
            found.extend(compare_package(package, recipes[package.recipe]))
    parts = {
        text.partition(":")[0]
        for recipe in recipes.values()
        for text in recipe.fields.get("subpackages", "").split()
    }
    found.extend(f"{name}: no recipe has this name" for name in refused if name not in recipes and name not in parts)
    return found
