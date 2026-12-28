from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device.catalog import Catalog, Profile
from device.facts import Facts
from device.planner import Plan, SelectionError, make_plan, select
from device.versions import Relation

FACTS = Facts("reMarkable Ferrari", "aarch64", "3.29.1.0", 50_000_000)
WRITERS = {"annotated-filter", "duplicate-annotated", "extract-pages", "bettertoc", "toc"}


class Planning(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = Catalog.load()
        self.profile = Profile.load()

    def plan(self, chosen: str = "core", add=(), remove=(), accept=(), facts: Facts = FACTS) -> Plan:
        selected = select(self.profile, chosen, add, remove)
        return make_plan(self.catalog, self.profile, facts, selected, accept)

    def change(self, name: str, **changes: object) -> None:
        packages = {**self.catalog.packages, name: replace(self.catalog.packages[name], **changes)}
        self.catalog = replace(self.catalog, packages=packages)

    def names(self, plan: Plan) -> list[str]:
        return [package.name for package in plan.packages]

    def states(self, plan: Plan) -> dict[str, str]:
        return {choice.feature.name: choice.state for choice in plan.choices}

    def blocked(self, plan: Plan, words: str) -> None:
        self.assertFalse(plan.ready)
        self.assertTrue(any(words in reason for reason in plan.blocked), plan.blocked)

    def test_core_is_ready_on_each_known_build(self) -> None:
        for firmware in self.profile.firmware:
            with self.subTest(firmware):
                plan = self.plan(facts=replace(FACTS, firmware=firmware))
                self.assertEqual(plan.blocked, ())
                self.assertFalse(set(self.names(plan)) & set(self.profile.risks))

    def test_dependencies_come_first(self) -> None:
        order = self.names(self.plan("full", accept=WRITERS))
        self.assertEqual(order[:3], ["xovi", "xovi-extensions", "qt-resource-rebuilder"])
        self.assertLess(order.index("appload"), order.index("koreader"))
        self.assertLess(order.index("xovi-message-broker"), order.index("librarian"))
        self.assertLess(order.index("bettertoc"), order.index("toc-from-selection"))
        self.assertEqual(len(order), len(set(order)))

    def test_koreader_brings_its_launcher(self) -> None:
        plan = self.plan(remove=["appload"])
        self.assertTrue(plan.ready)
        self.assertIn("appload", self.names(plan))
        self.assertEqual(self.states(plan)["appload"], "needed")

    def test_plan_has_the_checks_of_all_that_it_installs(self) -> None:
        plan = self.plan(add=["toc"], accept=["toc"])
        self.assertTrue(plan.ready)
        self.assertEqual(self.states(plan)["bettertoc"], "needed")
        for chosen, accept in (("core", ()), ("full", WRITERS)):
            plan = self.plan(chosen, accept=accept)
            shown = {package for choice in plan.choices for package in choice.feature.packages}
            helpers = {"xovi-message-broker", "qt-command-executor", "librarian", "rm-pdfium"}
            self.assertLessEqual(set(self.names(plan)) - helpers, shown)

    def test_each_writer_needs_its_own_acceptance(self) -> None:
        self.assertEqual(self.plan("full", accept=WRITERS).blocked, ())
        self.assertEqual(len(self.plan("full").blocked), len(WRITERS))
        for writer in sorted(WRITERS):
            with self.subTest(writer):
                plan = self.plan("full", accept=WRITERS - {writer})
                self.assertEqual(len(plan.blocked), 1)
                self.blocked(plan, f"{writer} needs --accept-writer {writer}")

    def test_risk_comes_from_the_packages_and_not_from_the_name(self) -> None:
        plan = self.plan(add=["annotated-filter"])
        self.blocked(plan, "librarian can import, rename, move and delete documents")
        self.blocked(plan, "qt-command-executor runs shell commands as root")
        self.change("ghostbuster", depends=(Relation.parse("qt-command-executor"),))
        self.blocked(self.plan(), "ghostbuster needs --accept-writer ghostbuster")

    def test_acceptance_without_a_risk_stops(self) -> None:
        for name in ("koreader", "bettertoc", "misspelled"):
            with self.subTest(name):
                self.blocked(self.plan(accept=[name]), f"--accept-writer {name} has no use")

    def test_other_tablets_stop(self) -> None:
        cases = {
            "Paper Pro Move": {"machine": "reMarkable Chiappa"},
            "unknown": {"machine": "reMarkable Ferrari 2"},
            "processor": {"arch": "armv7l"},
            "/home/root/xovi is already": {"folders": ("/home/root/xovi",)},
            "/home/root/.vellum is already": {"folders": ("/home/root/.vellum",)},
        }
        for words, changes in cases.items():
            with self.subTest(words):
                self.blocked(self.plan(facts=replace(FACTS, **changes)), words)

    def test_unknown_firmware_stops(self) -> None:
        for firmware in ("3.28.0.172", "3.29.0.152", "3.29.2.0", "3.29", "3.30.0.1", "4.0.0.1", "text", ""):
            with self.subTest(firmware):
                self.blocked(self.plan(facts=replace(FACTS, firmware=firmware)), "is not one of the known builds")

    def test_package_range_stops_also_for_a_listed_build(self) -> None:
        self.profile = replace(self.profile, firmware=("3.30.0.1",))
        plan = self.plan(facts=replace(FACTS, firmware="3.30.0.1"))
        self.blocked(plan, "appload needs remarkable-os<3.30")

    def test_bounded_pages_covers_the_selection_scroll(self) -> None:
        plan = self.plan(add=["selection-scroll"])
        self.assertTrue(plan.ready)
        self.assertNotIn("disable-selection-autoscroll", self.names(plan))
        self.assertEqual(self.states(plan)["selection-scroll"], "covered")
        alone = self.plan(add=["selection-scroll"], remove=["bounded-pages"])
        self.assertTrue(alone.ready)
        self.assertIn("disable-selection-autoscroll", self.names(alone))

    def test_packages_that_refuse_each_other_stop(self) -> None:
        features = dict(self.profile.features)
        features["selection-scroll"] = replace(features["selection-scroll"], covered_by="")
        self.profile = replace(self.profile, features=features)
        plan = self.plan(add=["selection-scroll"])
        self.blocked(plan, "disable-infinite-scroll and disable-selection-autoscroll cannot be together")

    def test_versions_that_do_not_agree_stop(self) -> None:
        self.change("librarian", version="1.0.0-r0")
        self.blocked(self.plan("full", accept=WRITERS), "filter-annotated-pages needs librarian<1.0.0")
        self.change("xovi-extensions", version="17.0.0-r0")
        self.blocked(self.plan(), "xovi and xovi-extensions cannot be together")

    def test_other_models_in_a_recipe_stop(self) -> None:
        for relation in ("!rmpp", "rm2"):
            with self.subTest(relation):
                self.change("ghostbuster", depends=(Relation.parse(relation),))
                self.assertFalse(self.plan().ready)
        self.change("ghostbuster", depends=(Relation.parse("!rm2"), Relation.parse("rmpp")))
        self.assertTrue(self.plan().ready)

    def test_missing_unmaintained_and_refused_packages_stop(self) -> None:
        self.change("ghostbuster", depends=(Relation.parse("nothing-here"),))
        self.blocked(self.plan(), "ghostbuster needs nothing-here, and the catalogue does not have it")
        self.change("ghostbuster", depends=(), status="unmaintained")
        self.blocked(self.plan(), "ghostbuster is unmaintained upstream")
        self.change("ghostbuster", status="maintained")
        self.profile = replace(self.profile, refused={"ghostbuster": "is made-up"})
        self.blocked(self.plan(), "ghostbuster is refused: it is made-up")

    def test_two_packages_with_one_file_stop(self) -> None:
        self.change("ghostbuster", install=self.catalog.packages["default-template"].install)
        self.blocked(self.plan(), "both install")

    def test_selection_stops_on_wrong_names(self) -> None:
        cases = {
            "tripletap is refused: it starts XOVI": {"added": ["tripletap"]},
            "nonsense is not a feature": {"added": ["nonsense"]},
            "xovi is the foundation": {"removed": ["xovi"]},
            "zoom is both": {"added": ["zoom"], "removed": ["zoom"]},
        }
        for words, choice in cases.items():
            with self.subTest(words), self.assertRaisesRegex(SelectionError, words):
                select(self.profile, "core", **choice)

    def test_plan_never_says_that_a_tablet_approved_it(self) -> None:
        summary = self.plan("full", accept=WRITERS).summary()
        self.assertEqual(summary["status"], {"recipe": "pinned", "tablet": "untested"})
        self.assertTrue(summary["ready"])


if __name__ == "__main__":
    unittest.main()
