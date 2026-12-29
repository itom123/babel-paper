from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device.catalog import Build, Catalog, Profile
from device.facts import Facts
from device.planner import Plan, SelectionError, make_plan, select
from device.versions import Relation

FACTS = Facts("reMarkable Ferrari", "aarch64", "3.29.1.0", 50_000_000, system=Profile.load().builds["3.29.1.0"].system)
WRITERS = {"annotated-filter", "duplicate-annotated", "extract-pages", "bettertoc", "toc"}
STAGING = "3.30.0.121"
BASE = ["xovi", "xovi-extensions", "qt-resource-rebuilder"]


class Planning(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = Catalog.load()
        self.profile = Profile.load()

    def plan(self, chosen: str = "core", add=(), remove=(), accept=(), facts: Facts = FACTS) -> Plan:
        selected = select(self.profile, chosen, add, remove)
        return make_plan(self.catalog, self.profile, facts, selected, accept, add)

    def exact(self, firmware: str = STAGING) -> Facts:
        return replace(FACTS, firmware=firmware, system=self.profile.builds[firmware].system)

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
                plan = self.plan(facts=self.exact(firmware))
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
        for firmware in ("3.30.0.117", "3.30.0.120", "3.30.0.122", "3.30.1.0", "3.30.0.121-beta"):
            with self.subTest(firmware):
                plan = self.plan(facts=replace(self.exact(), firmware=firmware))
                self.blocked(plan, "is not one of the known builds")

    def test_staging_build_has_only_the_base(self) -> None:
        for chosen in ("core", "full"):
            with self.subTest(chosen):
                plan = self.plan(chosen, facts=self.exact())
                self.assertEqual((plan.blocked, self.names(plan)), ((), BASE))
                states = self.states(plan)
                self.assertEqual({states.pop(name) for name in self.profile.foundation}, {"selected"})
                self.assertEqual(set(states), set(self.profile.sets[chosen]))
                self.assertEqual(set(states.values()), {"isolated"})

    def test_isolated_feature_has_its_reasons(self) -> None:
        plan = self.plan(facts=self.exact())
        reasons = {choice.feature.name: choice.reasons for choice in plan.choices if choice.isolated}
        self.assertEqual(reasons["koreader"], ("appload needs remarkable-os<3.30.",))
        self.assertEqual(
            reasons["battery"],
            ("battery-percentage needs remarkable-os<3.30.", "fix-battery-indicator needs remarkable-os<3.30."),
        )
        shown = {item["name"]: item.get("reasons") for item in plan.summary()["features"]}
        self.assertEqual(shown["koreader"], ["appload needs remarkable-os<3.30."])
        self.assertIsNone(shown["xovi"])

    def test_feature_that_a_person_names_is_not_isolated(self) -> None:
        for name, words in (("palette", "floating-toolbar needs"), ("koreader", "appload needs")):
            with self.subTest(name):
                self.blocked(self.plan(add=[name], facts=self.exact()), f"{words} remarkable-os<3.30")
        plan = self.plan("full", accept=["bettertoc"], facts=self.exact())
        self.blocked(plan, "--accept-writer bettertoc has no use in this plan")

    def test_staging_build_takes_a_feature_when_upstream_permits_it(self) -> None:
        self.change("appload", depends=tuple(map(Relation.parse, ("qt-resource-rebuilder", "remarkable-os<3.31"))))
        plan = self.plan(facts=self.exact())
        self.assertEqual((plan.blocked, self.names(plan)), ((), [*BASE, "appload", "koreader"]))

    def test_staging_build_stops_when_upstream_does_not_permit_the_base(self) -> None:
        self.change("xovi-extensions", depends=tuple(map(Relation.parse, ("xovi", "remarkable-os<3.30"))))
        self.blocked(self.plan(facts=self.exact()), "xovi-extensions needs remarkable-os<3.30")

    def test_exact_build_stops_on_different_system_files(self) -> None:
        facts = self.exact()
        for file in facts.system:
            with self.subTest(file):
                changed = replace(facts, system={**facts.system, file: "0" * 64})
                self.blocked(self.plan(facts=changed), f"{file} is not the file of firmware {STAGING}")
                rest = {name: sha256 for name, sha256 in facts.system.items() if name != file}
                plan = self.plan(facts=replace(facts, system=rest))
                self.blocked(plan, f"The facts do not have the SHA-256 of {file}")
                self.assertFalse(plan.exact)
                self.assertNotIn("system", plan.summary()["tablet"])

    def test_plan_says_how_it_knows_the_build(self) -> None:
        plan = self.plan(facts=self.exact())
        self.assertEqual(plan.summary()["tablet"]["system"], self.profile.builds[STAGING].system)
        self.assertEqual(plan.summary()["tablet"]["qt"], "6.10.3")
        self.assertEqual(plan.summary()["status"]["staging"], self.profile.builds[STAGING].staging)
        for system in ({}, self.exact().system):
            plan = self.plan(facts=replace(FACTS, firmware="3.29.0.153", system=system))
            self.assertEqual((plan.ready, plan.exact), (True, False))
            self.assertEqual(set(plan.summary()["tablet"]), {"machine", "arch", "firmware"})

    def test_the_stable_build_is_checked_by_its_files(self) -> None:
        self.assertEqual((self.plan().ready, self.plan().exact), (True, True))
        self.blocked(self.plan(facts=replace(FACTS, system={})), "do not have the SHA-256 of /usr/bin/xochitl")
        self.blocked(self.plan(facts=replace(FACTS, system=self.exact().system)), "is not the file of firmware 3.29.1.0")

    def test_package_range_stops_also_for_a_listed_build(self) -> None:
        self.profile = replace(self.profile, builds={"3.30.0.1": Build()})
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
