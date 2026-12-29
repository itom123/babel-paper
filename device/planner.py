from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from device.catalog import Build, Catalog, Feature, Package, Profile
from device.facts import Facts
from device.versions import Relation

SYSTEM = "remarkable-os"
MODELS = ("rm1", "rm2", "rmpp", "rmppmove", "rmppure")
SELECTED, COVERED, NEEDED, ISOLATED = "selected", "covered", "needed", "isolated"


class SelectionError(ValueError):
    pass


@dataclass(frozen=True)
class Choice:
    feature: Feature
    state: str
    risks: dict[str, str]
    accepted: bool
    reasons: tuple[str, ...] = ()

    @property
    def covered(self) -> bool:
        return self.state == COVERED

    @property
    def isolated(self) -> bool:
        return self.state == ISOLATED


@dataclass(frozen=True)
class Plan:
    catalog: Catalog
    profile: Profile
    facts: Facts
    choices: tuple[Choice, ...]
    packages: tuple[Package, ...]
    blocked: tuple[str, ...]

    @property
    def ready(self) -> bool:
        return not self.blocked

    @property
    def build(self) -> Build:
        return self.profile.builds.get(self.facts.firmware, Build())

    @property
    def exact(self) -> bool:
        return bool(self.build.system) and self.build.system.items() <= self.facts.system.items()

    def summary(self) -> dict:
        exact = {"qt": self.build.qt, "system": self.build.system} if self.exact else {}
        staging = {"staging": self.build.staging} if self.build.staging else {}
        return {
            "profile": self.profile.title,
            "ready": self.ready,
            "blocked": list(self.blocked),
            "tablet": {
                "machine": self.facts.machine,
                "arch": self.facts.arch,
                "firmware": self.facts.firmware,
                **exact,
            },
            "status": {"recipe": "pinned", "tablet": "untested", **staging},
            "upstream": {"repository": self.catalog.repository, "commit": self.catalog.commit},
            "features": [
                {
                    "name": choice.feature.name,
                    "title": choice.feature.title,
                    "state": choice.state,
                    "covered_by": choice.feature.covered_by if choice.covered else "",
                    "risks": choice.risks,
                    "accepted": choice.accepted,
                    "note": choice.feature.note,
                    **({"reasons": list(choice.reasons)} if choice.isolated else {}),
                }
                for choice in self.choices
            ],
            "packages": [
                {"name": package.name, "version": package.version, "license": package.license}
                for package in self.packages
            ],
        }


def select(profile: Profile, chosen_set: str, added: Iterable[str] = (), removed: Iterable[str] = ()) -> set[str]:
    added, removed = set(added), set(removed)
    for name in sorted(added | removed):
        if name in profile.refused:
            raise SelectionError(f"{name} is refused: it {profile.refused[name]}")
        if name not in profile.features:
            raise SelectionError(f"{name} is not a feature")
    for name in sorted(removed & set(profile.foundation)):
        raise SelectionError(f"{name} is the foundation of all features")
    for name in sorted(added & removed):
        raise SelectionError(f"{name} is both added and removed")
    return (set(profile.foundation) | set(profile.sets[chosen_set]) | added) - removed


def build_problems(profile: Profile, facts: Facts) -> list[str]:
    build = profile.builds.get(facts.firmware)
    if build is None:
        return [f"The firmware {facts.firmware} is not one of the known builds: {', '.join(profile.firmware)}."]
    found = []
    for file, expected in build.system.items():
        if file not in facts.system:
            found.append(f"The facts do not have the SHA-256 of {file}. Read the facts again.")
        elif facts.system[file] != expected:
            found.append(f"{file} is not the file of firmware {facts.firmware}.")
    return found


def tablet_problems(profile: Profile, facts: Facts) -> list[str]:
    found = []
    if facts.machine != profile.machine:
        name = profile.other_models.get(facts.machine)
        found.append(
            f"This tablet is a {name}. This profile is only for the {profile.title}."
            if name
            else f"The model {facts.machine!r} is unknown."
        )
    if facts.arch != profile.arch:
        found.append(f"The processor type is {facts.arch}, not {profile.arch}.")
    found.extend(build_problems(profile, facts))
    found.extend(f"{folder} is already on the tablet. The bundle does not mix with it." for folder in facts.folders)
    return found


def closure(catalog: Catalog, names: Iterable[str]) -> tuple[list[Package], list[str]]:
    ordered: list[Package] = []
    problems: list[str] = []
    seen: set[str] = set()

    def visit(name: str, wanted_by: str) -> None:
        package = catalog.provider(name)
        if package is None:
            problems.append(f"{wanted_by} needs {name}, and the catalogue does not have it.")
            return
        if package.name in seen:
            return
        seen.add(package.name)
        for relation in package.depends:
            if not relation.deny and relation.name != SYSTEM and relation.name not in MODELS:
                visit(relation.name, package.name)
        ordered.append(package)

    for name in names:
        visit(name, "The profile")
    return ordered, problems


def feature_risks(catalog: Catalog, profile: Profile, feature: Feature) -> dict[str, str]:
    packages, _ = closure(catalog, feature.packages)
    return {package.name: profile.risks[package.name] for package in packages if package.name in profile.risks}


def risk_text(risks: dict[str, str]) -> str:
    return "; ".join(f"{name} {text}" for name, text in risks.items())


def present(relation: Relation, packages: dict[str, Package], catalog: Catalog, profile: Profile, facts: Facts) -> bool:
    if relation.name == SYSTEM:
        try:
            return relation.accepts(facts.firmware)
        except ValueError:
            return False
    if relation.name in MODELS:
        return relation.name == profile.package and not relation.sign
    if relation.name in packages:
        return relation.accepts(packages[relation.name].version)
    provider = catalog.provider(relation.name)
    return provider is not None and provider.name in packages and not relation.sign


def relation_problems(packages: list[Package], catalog: Catalog, profile: Profile, facts: Facts) -> list[str]:
    by_name = {package.name: package for package in packages}
    found = []
    for package in packages:
        if package.status != "maintained":
            found.append(f"{package.name} is {package.status} upstream.")
        if package.name in profile.refused:
            found.append(f"{package.name} is refused: it {profile.refused[package.name]}.")
        for relation in package.depends:
            here = present(relation, by_name, catalog, profile, facts)
            if relation.deny and here:
                found.append(f"{package.name} and {relation.name} cannot be together.")
            known = relation.name in (SYSTEM, *MODELS) or catalog.provider(relation.name)
            if known and not relation.deny and not here:
                found.append(f"{package.name} needs {relation}.")
    owners: dict[str, str] = {}
    for package in packages:
        for item in package.install:
            if item.kind != "directory" and owners.setdefault(item.path, package.name) != package.name:
                found.append(f"{owners[item.path]} and {package.name} both install {item.path}.")
    return found


def firmware_limits(catalog: Catalog, profile: Profile, facts: Facts, feature: Feature) -> tuple[str, ...]:
    packages, _ = closure(catalog, feature.packages)
    return tuple(
        f"{package.name} needs {relation}."
        for package in packages
        for relation in package.depends
        if relation.name == SYSTEM and relation.deny == present(relation, {}, catalog, profile, facts)
    )


def isolate(catalog: Catalog, profile: Profile, facts: Facts, names: set[str]) -> dict[str, tuple[str, ...]]:
    build = profile.builds.get(facts.firmware)
    if build is None or not build.staging:
        return {}
    limits = {name: firmware_limits(catalog, profile, facts, profile.features[name]) for name in names}
    return {name: reasons for name, reasons in limits.items() if reasons}


def make_plan(
    catalog: Catalog,
    profile: Profile,
    facts: Facts,
    selected: set[str],
    accepted: Iterable[str] = (),
    named: Iterable[str] = (),
) -> Plan:
    blocked = tablet_problems(profile, facts)
    accepted = set(accepted)
    isolated = isolate(catalog, profile, facts, selected - set(profile.foundation) - set(named))
    selected = selected - set(isolated)
    covered = {name for name in selected if profile.features[name].covered_by in selected}
    wanted = [feature for name, feature in profile.features.items() if name in selected - covered]
    roots = [package for feature in wanted for package in feature.packages]
    packages, problems = closure(catalog, roots)
    installed = {package.name for package in packages}
    choices = []
    for name, feature in profile.features.items():
        if name in isolated:
            choices.append(Choice(feature, ISOLATED, {}, False, isolated[name]))
        elif name in covered:
            choices.append(Choice(feature, COVERED, {}, False))
        elif name in selected:
            risks = feature_risks(catalog, profile, feature)
            choices.append(Choice(feature, SELECTED, risks, name in accepted))
            if risks and name not in accepted:
                blocked.append(f"{name} needs --accept-writer {name}: {risk_text(risks)}.")
        elif installed.issuperset(feature.packages):
            choices.append(Choice(feature, NEEDED, {}, False))
    risky = {choice.feature.name for choice in choices if choice.risks}
    blocked.extend(f"--accept-writer {name} has no use in this plan." for name in sorted(accepted - risky))
    blocked.extend(problems)
    blocked.extend(relation_problems(packages, catalog, profile, facts))
    return Plan(catalog, profile, facts, tuple(choices), tuple(packages), tuple(blocked))
