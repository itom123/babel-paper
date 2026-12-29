from __future__ import annotations

import hashlib
import io
import json
import shutil
import stat
import tarfile
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable
from contextlib import ExitStack
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from device import approval, palette, tablet
from device.catalog import Item, Package, Source
from device.planner import Plan

HOME = "/home/root/"
OWN = "babel-paper"
PLACES = (OWN, "shims", "xovi")
SUMS = f"{OWN}/files.sha256"
PAYLOAD = "payload.tar"
MANIFEST = "manifest.json"
APPROVAL = "approval.json"
RUNBOOK = "RUNBOOK.txt"
PALETTE_PACKAGE = "floating-toolbar"
SPACE_MARGIN = 256 * 1024 * 1024

Archive = zipfile.ZipFile | tarfile.TarFile


class BundleError(ValueError):
    pass


@dataclass(frozen=True)
class Entry:
    path: str
    mode: int
    owner: str
    read: Callable[[], bytes]


@dataclass(frozen=True)
class Link:
    path: str
    target: str


@dataclass(frozen=True)
class Content:
    entries: list[Entry]
    links: list[Link]
    folders: list[str]


def home_path(path: str) -> str:
    inside = path.removeprefix(HOME)
    parts = inside.split("/")
    unsafe = any(part in ("", ".", "..") for part in parts) or any(mark in path for mark in "\\:\n\r\0")
    if inside == path or parts[0] not in PLACES or unsafe:
        raise BundleError(f"{path!r} is outside the folders of the bundle")
    return inside


def digest(path: Path, kind: str) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, kind).hexdigest()


def needed_sources(packages: Iterable[Package]) -> list[Source]:
    found = {source.place: source for package in packages for source in package.sources}
    return [found[place] for place in sorted(found)]


def check_artifacts(packages: Iterable[Package], folder: Path) -> dict[str, Path]:
    found, problems = {}, []
    for source in needed_sources(packages):
        path = folder / source.recipe / source.name
        if not path.is_file():
            problems.append(f"{source.place} is missing")
        elif digest(path, "sha512") != source.sha512:
            problems.append(f"{source.place} has the wrong SHA-512")
        else:
            found[source.place] = path
    if problems:
        raise BundleError("; ".join(problems))
    return found


def is_archive(path: Path) -> bool:
    return path.name.endswith((".zip", ".tar.gz"))


def open_archive(path: Path) -> Archive:
    return zipfile.ZipFile(path) if path.suffix == ".zip" else tarfile.open(path, "r:gz")


def read_member(archive: Archive, name: str) -> bytes:
    try:
        if isinstance(archive, zipfile.ZipFile):
            return archive.read(name)
        member = archive.getmember(name)
    except KeyError as error:
        raise BundleError(f"the archive does not have the file {name}") from error
    file = archive.extractfile(member) if member.isreg() else None
    if file is None:
        raise BundleError(f"{name} in the archive is not a normal file")
    return file.read()


def tree_members(archive: Archive, folder: str) -> list[tuple[str, int]]:
    if isinstance(archive, zipfile.ZipFile):
        members = [
            (info.filename, info.external_attr >> 16, stat.S_ISREG(info.external_attr >> 16))
            for info in archive.infolist()
            if not info.is_dir()
        ]
    else:
        members = [(info.name, info.mode, info.isreg()) for info in archive if not info.isdir()]
    found = [item for item in members if item[0].startswith(f"{folder}/")]
    if not found:
        raise BundleError(f"the archive does not have the folder {folder}")
    for name, _, normal in found:
        if not normal:
            raise BundleError(f"{name} in the archive is not a normal file")
    return [(name, mode) for name, mode, _ in found]


def read_edited(archive: Archive, name: str, old: str, new: str) -> bytes:
    data = read_member(archive, name)
    if data.count(old.encode()) != 1:
        raise BundleError(f"{name} does not have {old!r} one time")
    return data.replace(old.encode(), new.encode())


def tree_entries(item: Item, archive: Archive, owner: str) -> list[Entry]:
    edits = {f"{item.member}/{edit.path}": edit for edit in item.edits}
    found = []
    for name, mode in tree_members(archive, item.member):
        edit = edits.pop(name, None)
        read = partial(read_edited, archive, name, edit.old, edit.new) if edit else partial(read_member, archive, name)
        path = home_path(item.path + name.removeprefix(item.member))
        found.append(Entry(path, 0o755 if mode & 0o111 else 0o644, owner, read))
    if edits:
        raise BundleError(f"the archive does not have the file {', '.join(edits)}")
    return found


def presets(plan: Plan) -> dict[str, bytes]:
    names = [package.name for package in plan.packages]
    return palette.documents(plan.profile.palette) if PALETTE_PACKAGE in names else {}


def own_entries(plan: Plan) -> list[Entry]:
    texts = {f"palette/{name}": (0o644, data) for name, data in presets(plan).items()}
    start = tablet.start_script(plan.profile.machine, plan.facts.firmware, plan.build.system)
    texts["start"] = (0o755, start.encode())
    return [
        Entry(home_path(f"{HOME}{OWN}/{name}"), mode, OWN, partial(bytes, data))
        for name, (mode, data) in texts.items()
    ]


def compose(plan: Plan, files: dict[str, Path], archives: dict[str, Archive]) -> Content:
    entries, links, folders = own_entries(plan), [], set()
    for package in plan.packages:
        for item in package.install:
            path, place = home_path(item.path), f"{package.recipe}/{item.source}"
            if item.kind == "directory":
                folders.add(path)
            elif item.kind == "link":
                home_path(item.target)
                links.append(Link(path, item.target))
            elif item.kind == "tree":
                entries.extend(tree_entries(item, archives[place], package.name))
            else:
                read = partial(read_member, archives[place], item.member) if item.member else files[place].read_bytes
                entries.append(Entry(path, int(item.mode, 8), package.name, read))
    names = [SUMS, *(entry.path for entry in entries), *(link.path for link in links)]
    twice = [name for name, count in Counter(names).items() if count > 1]
    if twice:
        raise BundleError(f"two sources install the same file: {', '.join(sorted(twice))}")
    for name in (*names, *folders):
        parts = name.split("/")
        folders.update("/".join(parts[:length]) for length in range(1, len(parts)))
    return Content(
        sorted(entries, key=lambda entry: entry.path), sorted(links, key=lambda link: link.path), sorted(folders)
    )


def tar_member(path: str, mode: int, epoch: int, kind: bytes = tarfile.REGTYPE) -> tarfile.TarInfo:
    info = tarfile.TarInfo(path)
    info.type, info.mode, info.mtime = kind, mode, epoch
    info.uname = info.gname = "root"
    return info


def write_payload(path: Path, content: Content, epoch: int) -> list[dict]:
    records: list[dict] = []
    with tarfile.open(path, "w", format=tarfile.USTAR_FORMAT) as archive:

        def add(entry: Entry) -> None:
            data = entry.read()
            info = tar_member(entry.path, entry.mode, epoch)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
            records.append(
                {
                    "path": entry.path,
                    "mode": f"{entry.mode:04o}",
                    "size": len(data),
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "package": entry.owner,
                }
            )

        for folder in content.folders:
            archive.addfile(tar_member(folder, 0o755, epoch, tarfile.DIRTYPE))
        for entry in content.entries:
            add(entry)
        for link in content.links:
            info = tar_member(link.path, 0o777, epoch, tarfile.SYMTYPE)
            info.linkname = link.target
            archive.addfile(info)
        sums = "".join(f"{record['sha256']}  {record['path']}\n" for record in records).encode()
        add(Entry(SUMS, 0o644, OWN, lambda: sums))
    return records


def write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8", newline="\n")


def write_bundle(plan: Plan, files: dict[str, Path], folder: Path) -> dict:
    payload = folder / PAYLOAD
    with ExitStack() as stack:
        archives = {place: stack.enter_context(open_archive(path)) for place, path in files.items() if is_archive(path)}
        content = compose(plan, files, archives)
        records = write_payload(payload, content, plan.catalog.epoch)
    size = payload.stat().st_size
    if plan.facts.free_kb * 1024 < 2 * size + SPACE_MARGIN:
        raise BundleError(f"the tablet has {plan.facts.free_kb // 1024} MB free. This is not sufficient.")
    summary = {name: value for name, value in plan.summary().items() if name not in ("ready", "blocked")}
    manifest = {
        **summary,
        "payload": {"file": PAYLOAD, "sha256": digest(payload, "sha256"), "size": size, "unpack_in": HOME.rstrip("/")},
        "sources": [
            {"place": source.place, "url": source.url, "sha512": source.sha512}
            for source in needed_sources(plan.packages)
        ],
        "checks": [
            {"feature": choice.feature.name, "check": check}
            for choice in plan.choices
            if not choice.isolated
            for check in choice.feature.checks
        ],
        "links": [{"path": link.path, "target": link.target} for link in content.links],
        "files": records,
    }
    notes = [
        f"{choice.feature.title}: {choice.feature.note}"
        for choice in plan.choices
        if choice.feature.note and not choice.covered and not choice.isolated
    ]
    isolated = [f"{choice.feature.title}: {' '.join(choice.reasons)}" for choice in plan.choices if choice.isolated]
    text = tablet.runbook(
        plan.profile.title,
        plan.facts.firmware,
        plan.build.system,
        plan.build.staging,
        manifest["payload"]["sha256"],
        [name for name in content.folders if "/" not in name],
        list(presets(plan)),
        any(package.name == "koreader" for package in plan.packages),
        isolated,
        notes,
    )
    write_text(folder / MANIFEST, json.dumps(manifest, indent=2) + "\n")
    write_text(folder / APPROVAL, json.dumps(approval.template(manifest), indent=2) + "\n")
    write_text(folder / RUNBOOK, text)
    return manifest


def inspect(folder: Path) -> dict:
    try:
        manifest = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        files = {record["path"]: (record["mode"], record["sha256"]) for record in manifest["files"]}
        links = {link["path"]: link["target"] for link in manifest["links"]}
        expected = manifest["payload"]["sha256"]
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise BundleError(f"{folder} does not have a correct {MANIFEST}") from error
    payload = folder / PAYLOAD
    if not payload.is_file() or digest(payload, "sha256") != expected:
        raise BundleError(f"{PAYLOAD} is not the file in the manifest")
    with tarfile.open(payload, "r:") as archive:
        for info in archive:
            home_path(HOME + info.name)
            if info.isreg():
                found = (f"{info.mode:04o}", hashlib.sha256(read_member(archive, info.name)).hexdigest())
                correct = files.pop(info.name, None) == found
            elif info.issym():
                home_path(info.linkname)
                correct = links.pop(info.name, None) == info.linkname
            else:
                correct = info.isdir()
            if not correct:
                raise BundleError(f"{info.name} is different from the manifest")
    if files or links:
        raise BundleError(f"the payload does not have {', '.join(sorted([*files, *links])[:3])}")
    return manifest


def build(plan: Plan, artifacts: Path, output: Path) -> dict:
    if not plan.ready:
        raise BundleError("the plan is blocked")
    work = output.with_name(f"{output.name}.partial")
    for path in (output, work):
        if path.exists():
            raise BundleError(f"{path} already exists")
    files = check_artifacts(plan.packages, artifacts)
    work.mkdir(parents=True)
    try:
        write_bundle(plan, files, work)
        manifest = inspect(work)
        work.rename(output)
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
    return manifest
