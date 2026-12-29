from __future__ import annotations

import hashlib
import io
import sys
import tarfile
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device.catalog import Catalog, Feature, Package, Profile
from device.facts import Facts
from device.planner import Plan, make_plan

FACTS = Facts("reMarkable Ferrari", "aarch64", "3.29.1.0", 50_000_000, system=Profile.load().builds["3.29.1.0"].system)
READER = "reader-1.zip"
LOADER = "loader-1.tar.gz"


def tar_bytes(files: dict[str, tuple[bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, (data, mode) in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), mode
            archive.addfile(info, io.BytesIO(data))
    return buffer.getvalue()


def zip_bytes(files: dict[str, tuple[bytes, int]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, (data, mode) in files.items():
            info = zipfile.ZipInfo(name)
            info.create_system, info.external_attr = 3, mode << 16
            archive.writestr(info, data)
    return buffer.getvalue()


READER_FILES = {
    "reader/reader.sh": (b"#!/bin/sh\n", 0o100755),
    "reader/lib/device.lua": (b"updates = yes\nname = made-up\n", 0o100644),
}
SOURCES = {
    "loader": {LOADER: tar_bytes({"xovi/start": (b"#!/bin/sh\necho start\n", 0o755), "xovi/one.so": (b"one", 0o755)})},
    "reader": {READER: zip_bytes(READER_FILES)},
    "floating-toolbar": {"floating.qmd": b"made-up patch\n"},
}
LOADER_INSTALL = [
    {"directory": "/home/root/xovi/scripts/pre-start"},
    {"file": "/home/root/xovi/start", "source": LOADER, "member": "xovi/start", "mode": "0755"},
    {"file": "/home/root/xovi/one.so", "source": LOADER, "member": "xovi/one.so", "mode": "0644"},
    {"link": "/home/root/xovi/services/one", "target": "/home/root/xovi/scripts"},
]
READER_INSTALL = [
    {
        "tree": "/home/root/xovi/apps/reader",
        "source": READER,
        "member": "reader",
        "edits": [{"path": "lib/device.lua", "old": "updates = yes", "new": "updates = no"}],
    }
]
PALETTE_INSTALL = [{"file": "/home/root/xovi/patches/floating.qmd", "source": "floating.qmd", "mode": "0644"}]


def package(name: str, install: list[dict], depends: list[str], sources: dict[str, bytes]) -> Package:
    return Package.load(
        name,
        {
            "version": "1.0.0-r0",
            "recipe": name,
            "license": "MIT",
            "status": "maintained",
            "depends": depends,
            "sources": [
                {"name": file, "url": f"https://example.org/{file}", "sha512": hashlib.sha512(data).hexdigest()}
                for file, data in sources.items()
            ],
            "install": install,
        },
    )


def feature(name: str, packages: tuple[str, ...], **more: str) -> Feature:
    return Feature(name, f"Title of {name}", packages, (f"Check {name}.",), **more)


class Workshop(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.artifacts = self.folder / "artifacts"
        self.output = self.folder / "bundle"
        for recipe, files in SOURCES.items():
            for name, data in files.items():
                path = self.artifacts / recipe / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
        self.catalog = Catalog(
            "made-up/recipes",
            "0" * 40,
            1_700_000_000,
            {
                "loader": package("loader", LOADER_INSTALL, [], SOURCES["loader"]),
                "reader": package("reader", READER_INSTALL, ["loader>=1.0"], SOURCES["reader"]),
                "floating-toolbar": package(
                    "floating-toolbar", PALETTE_INSTALL, ["loader"], SOURCES["floating-toolbar"]
                ),
            },
        )
        self.profile = replace(
            Profile.load(),
            foundation=("loader",),
            sets={"core": ("reader", "palette"), "full": ("reader", "palette")},
            features={
                "loader": feature("loader", ("loader",)),
                "reader": feature("reader", ("reader",), note="Made-up note."),
                "palette": feature("palette", ("floating-toolbar",)),
            },
            risks={},
        )

    def change_package(self, name: str, **changes: object) -> None:
        packages = {**self.catalog.packages, name: replace(self.catalog.packages[name], **changes)}
        self.catalog = replace(self.catalog, packages=packages)

    def use_source(self, name: str, install: list[dict], file: str, data: bytes) -> None:
        made = package(name, install, [], {file: data})
        self.catalog = replace(self.catalog, packages={**self.catalog.packages, name: made})
        (self.artifacts / name / file).write_bytes(data)

    def plan(self, facts: Facts = FACTS, **changes: object) -> Plan:
        return make_plan(self.catalog, self.profile, replace(facts, **changes), set(self.profile.features))
