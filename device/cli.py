from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from device import approval, bundle, facts, recipes, tablet
from device.catalog import Catalog, Profile
from device.palette import PaletteError
from device.planner import COVERED, NEEDED, SELECTED, Plan, SelectionError, feature_risks, make_plan, risk_text, select

OK, REFUSED = 0, 1
CURL_OPTIONS = ("create-dirs", "fail", "location", 'proto = "=https"', 'proto-redir = "=https"')


def show_features(catalog: Catalog, profile: Profile) -> int:
    groups = {
        "Always": profile.foundation,
        "Set core": profile.sets["core"],
        "Set full adds": [name for name in profile.sets["full"] if name not in profile.sets["core"]],
    }
    builds = [f"{name}{' (staging only)' if build.staging else ''}" for name, build in profile.builds.items()]
    print(f"{profile.title}\nFirmware {', '.join(builds)}")
    for label, names in groups.items():
        print(f"\n{label}")
        for name in names:
            feature = profile.features[name]
            print(f"  {name:<20}{feature.title}")
            risks = feature_risks(catalog, profile, feature)
            details = [
                f"{feature.covered_by} already does this." if feature.covered_by else "",
                feature.note,
                f"Needs --accept-writer {name}: {risk_text(risks)}." if risks else "",
            ]
            for detail in filter(None, details):
                print(f"  {'':<20}{detail}")
    print("\nRefused")
    for name, reason in profile.refused.items():
        print(f"  {name:<24}{reason}")
    return OK


def show_plan(plan: Plan) -> None:
    print(f"{plan.profile.title}\n{plan.facts.machine}, firmware {plan.facts.firmware}")
    print(f"Recipe: pinned, {plan.catalog.repository} {plan.catalog.commit[:12]}")
    print("Tablet: untested. No one has approved this plan on a tablet.")
    if plan.exact:
        print(f"Build: the interface program and Qt {plan.build.qt} are the files of this firmware.")
    elif plan.facts.firmware in plan.profile.builds and not plan.build.system:
        print("Build: known only by its version number.")
    if plan.build.staging:
        print(f"Staging only. {plan.build.staging}")
    isolated = [choice for choice in plan.choices if choice.isolated]
    print("\nFeatures")
    for choice in plan.choices:
        if choice.isolated:
            continue
        title = {
            SELECTED: choice.feature.title,
            COVERED: f"Covered by {choice.feature.covered_by}",
            NEEDED: f"{choice.feature.title}. A selected feature needs it",
        }[choice.state]
        print(f"  {choice.feature.name:<20}{title}")
        if choice.risks:
            print(f"  {'':<20}{'Accepted' if choice.accepted else 'Not accepted'}: {risk_text(choice.risks)}.")
    if isolated:
        print("\nNot on this firmware")
        for choice in isolated:
            print(f"  {choice.feature.name:<20}{' '.join(choice.reasons)}")
    print("\nPackages")
    for package in plan.packages:
        print(f"  {package.name:<30}{package.version}")
    if plan.blocked:
        print("\nBlocked")
        for reason in plan.blocked:
            print(f"  {reason}")


def read_plan(args: argparse.Namespace, catalog: Catalog, profile: Profile) -> Plan:
    selected = select(profile, args.set, args.feature, args.without)
    return make_plan(catalog, profile, facts.load(args.facts), selected, args.accept_writer, args.feature)


def run_plan(args: argparse.Namespace, catalog: Catalog, profile: Profile) -> int:
    plan = read_plan(args, catalog, profile)
    if args.json:
        print(json.dumps(plan.summary(), indent=2))
    else:
        show_plan(plan)
    return OK if plan.ready else REFUSED


def refuse(plan: Plan) -> int:
    for reason in plan.blocked:
        print(f"Blocked: {reason}", file=sys.stderr)
    return REFUSED


def run_sources(args: argparse.Namespace, catalog: Catalog, profile: Profile) -> int:
    plan = read_plan(args, catalog, profile)
    if not plan.ready:
        return refuse(plan)
    print("\n".join(CURL_OPTIONS))
    for source in bundle.needed_sources(plan.packages):
        print(f'\nurl = "{source.url}"\noutput = "{source.place}"')
    return OK


def run_build(args: argparse.Namespace, catalog: Catalog, profile: Profile) -> int:
    plan = read_plan(args, catalog, profile)
    if not plan.ready:
        return refuse(plan)
    manifest = bundle.build(plan, args.artifacts, args.output)
    payload = manifest["payload"]
    print(f"{args.output / bundle.PAYLOAD}\n{len(manifest['files'])} files, {payload['size']} bytes")
    print(f"SHA-256 {payload['sha256']}\nStatus: {approval.UNTESTED}{', staging only' if plan.build.staging else ''}")
    print(f"Read {args.output / bundle.RUNBOOK}")
    return OK


def run_status(args: argparse.Namespace) -> int:
    manifest = bundle.inspect(args.bundle)
    path = args.approval or args.bundle / bundle.APPROVAL
    try:
        record = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError:
        record = None
    verdict = approval.evaluate(manifest, record)
    print(f"Payload: correct, {manifest['tablet']['machine']}, firmware {manifest['tablet']['firmware']}")
    print(f"Status: {verdict.status}")
    for reason in verdict.reasons:
        print(f"  {reason}")
    return OK if verdict.status == approval.APPROVED else REFUSED


def run_audit(args: argparse.Namespace, catalog: Catalog, profile: Profile) -> int:
    differences = recipes.audit(catalog, profile.refused, args.vellum)
    for difference in differences:
        print(difference)
    if not differences:
        print(f"{len(catalog.packages)} packages agree with the recipes")
    return REFUSED if differences else OK


def make_parser(profile: Profile) -> argparse.ArgumentParser:
    choice = argparse.ArgumentParser(add_help=False)
    choice.add_argument("--facts", type=Path, required=True, help="the facts that a person read from the tablet")
    choice.add_argument("--set", choices=tuple(profile.sets), default="core", help="the features to start with")
    choice.add_argument("--feature", action="append", default=[], metavar="NAME", help="add a feature")
    choice.add_argument("--without", action="append", default=[], metavar="NAME", help="remove a feature")
    choice.add_argument(
        "--accept-writer", action="append", default=[], metavar="NAME", help="accept the risks of one feature"
    )
    parser = argparse.ArgumentParser(
        prog="python -m device",
        description="Plan and build a bundle for the reMarkable Paper Pro. No command connects to a tablet.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("features", help="show the features, their risks and the refused packages")
    commands.add_parser("facts-script", help="print a script that only reads; a person runs it on the tablet")
    plan = commands.add_parser("plan", parents=[choice], help="check the features against the tablet")
    plan.add_argument("--json", action="store_true", help="print the plan as JSON")
    commands.add_parser("sources", parents=[choice], help="print a curl configuration for the source files")
    build = commands.add_parser("build", parents=[choice], help="build a bundle from source files on this computer")
    build.add_argument("--artifacts", type=Path, required=True, help="the folder with the source files")
    build.add_argument("--output", type=Path, required=True, help="the new folder for the bundle")
    status = commands.add_parser("status", help="check a bundle and its approval")
    status.add_argument("--bundle", type=Path, required=True)
    status.add_argument("--approval", type=Path, help="use this approval record")
    audit = commands.add_parser("audit", help="compare the catalogue with a copy of the Vellum recipes")
    audit.add_argument("--vellum", type=Path, required=True)
    return parser


def main(arguments: Sequence[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    catalog, profile = Catalog.load(), Profile.load()
    args = make_parser(profile).parse_args(arguments)
    try:
        if args.command == "features":
            return show_features(catalog, profile)
        if args.command == "facts-script":
            print(tablet.facts_script(), end="")
            return OK
        if args.command == "status":
            return run_status(args)
        run = {"plan": run_plan, "sources": run_sources, "build": run_build, "audit": run_audit}[args.command]
        return run(args, catalog, profile)
    except (bundle.BundleError, facts.FactsError, PaletteError, SelectionError, OSError) as error:
        print(f"Stop: {error}", file=sys.stderr)
        return REFUSED
