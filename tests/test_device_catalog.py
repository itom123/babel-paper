from __future__ import annotations

import re
import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device.bundle import home_path
from device.catalog import Catalog, Item, Profile
from device.facts import SYSTEM_FILES
from device.palette import documents
from device.planner import MODELS, SYSTEM

REQUESTED = {
    "xovi": "xovi",
    "resource-rebuilder": "qt-resource-rebuilder",
    "appload": "appload",
    "koreader": "koreader",
    "palette": "floating-toolbar",
    "annotated-filter": "filter-annotated-pages",
    "duplicate-annotated": "duplicate-annotated-pages",
    "extract-pages": "create-document-from-pages",
    "font-size": "ebook-font-size-picker",
    "bounded-pages": "disable-infinite-scroll",
    "default-template": "default-template",
    "selection-scroll": "disable-selection-autoscroll",
    "ghostbuster": "ghostbuster",
    "toc": "toc-from-selection",
    "bettertoc": "bettertoc",
    "zoom": "hide-zoom-indicator",
    "battery": "battery-percentage",
    "page-size": "createpages-paperpro",
}


class CatalogData(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.catalog = Catalog.load()
        cls.profile = Profile.load()

    def test_catalogue_is_pinned_to_one_commit(self) -> None:
        self.assertEqual(self.catalog.repository, "vellum-dev/vellum")
        self.assertEqual(self.catalog.commit, "e84555b26a4721d2e3b3d9e3ffc44c31cdbc463a")

    def test_sources_are_pinned(self) -> None:
        for package in self.catalog.packages.values():
            self.assertTrue(package.sources, package.name)
            for source in package.sources:
                with self.subTest(package=package.name, source=source.name):
                    self.assertRegex(source.sha512, r"\A[0-9a-f]{128}\Z")
                    self.assertRegex(source.url, r"\Ahttps://(github|raw\.githubusercontent)\.com/")
                    self.assertIsNone(re.search(r"/(latest|HEAD|main|master)/|arm32|armv7", source.url))
                    self.assertRegex(source.place, r"\A[a-z0-9-]+/[A-Za-z0-9._-]+\Z")

    def test_items_stay_in_the_folders_of_the_bundle(self) -> None:
        for package in self.catalog.packages.values():
            names = {source.name for source in package.sources}
            for item in package.install:
                with self.subTest(package=package.name, path=item.path):
                    self.assertIn(home_path(item.path).split("/")[0], ("shims", "xovi"))
                    if item.kind == "link":
                        home_path(item.target)
                    if item.kind in ("file", "tree"):
                        self.assertIn(item.source, names)
                    if item.kind == "file":
                        self.assertIn(item.mode, ("0644", "0755"))

    def test_nothing_starts_with_the_tablet(self) -> None:
        paths = [item.path for package in self.catalog.packages.values() for item in package.install]
        endings = (".service", ".timer", ".socket", ".profile", ".bashrc")
        self.assertFalse([path for path in paths if path.endswith(endings)])
        self.assertFalse(set(self.profile.refused) & set(self.catalog.packages))

    def test_each_dependency_has_one_provider(self) -> None:
        for package in self.catalog.packages.values():
            for relation in package.depends:
                if not relation.deny and relation.name not in (SYSTEM, *MODELS):
                    with self.subTest(package=package.name, needs=relation.name):
                        self.assertIsNotNone(self.catalog.provider(relation.name))

    def test_requested_features_are_there(self) -> None:
        self.assertEqual(set(REQUESTED), set(self.profile.features))
        for name, package in REQUESTED.items():
            self.assertIn(package, self.profile.features[name].packages)
        self.assertEqual(set(REQUESTED), {*self.profile.foundation, *self.profile.sets["full"]})
        self.assertLess(set(self.profile.sets["core"]), set(self.profile.sets["full"]))

    def test_profile_names_exist(self) -> None:
        for feature in self.profile.features.values():
            with self.subTest(feature=feature.name):
                self.assertTrue(feature.checks)
                self.assertLessEqual(set(feature.packages), set(self.catalog.packages))
                self.assertIn(feature.covered_by, {"", *self.profile.features})
        self.assertLessEqual(set(self.profile.risks), set(self.catalog.packages))

    def test_profile_is_for_the_full_size_model(self) -> None:
        self.assertEqual((self.profile.machine, self.profile.package), ("reMarkable Ferrari", "rmpp"))
        self.assertNotIn(self.profile.machine, self.profile.other_models)
        self.assertEqual(self.profile.firmware, ("3.29.0.153", "3.29.1.0", "3.30.0.121"))

    def test_staging_build_has_the_hashes_of_its_system_files(self) -> None:
        staging = {name: build for name, build in self.profile.builds.items() if build.staging}
        self.assertEqual(list(staging), ["3.30.0.121"])
        for name, build in staging.items():
            with self.subTest(name):
                self.assertEqual(build.qt, "6.10.3")
                self.assertEqual(tuple(build.system), SYSTEM_FILES)
                self.assertEqual(len(set(build.system.values())), len(SYSTEM_FILES))
                for sha256 in build.system.values():
                    self.assertRegex(sha256, r"\A[0-9a-f]{64}\Z")

    def test_palette_builds_three_presets(self) -> None:
        self.assertEqual(list(self.profile.palette["presets"]), ["reading", "annotation", "writing"])
        files = ["quickTool.json", "quickTool2.json", "quickTool3.json"]
        self.assertEqual(list(documents(self.profile.palette)), files)

    def test_item_needs_one_kind(self) -> None:
        for data in ({}, {"file": "/a", "link": "/b"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                Item.load(data)


if __name__ == "__main__":
    unittest.main()
