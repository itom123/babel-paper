from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from test_device_support import LOADER, READER, READER_FILES, Workshop, tar_bytes, zip_bytes

from device import bundle, tablet
from device.catalog import Item
from device.facts import SYSTEM_FILES
from device.versions import Relation

SHELL = shutil.which("sh")


class Build(Workshop):
    def build(self) -> dict:
        return bundle.build(self.plan(), self.artifacts, self.output)

    def members(self) -> dict[str, tarfile.TarInfo]:
        with tarfile.open(self.output / "payload.tar") as archive:
            return {info.name: info for info in archive}

    def read(self, name: str) -> bytes:
        with tarfile.open(self.output / "payload.tar") as archive:
            return archive.extractfile(name).read()

    def refused(self, words: str, plan=None) -> None:
        with self.assertRaisesRegex(bundle.BundleError, words):
            bundle.build(plan or self.plan(), self.artifacts, self.output)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["artifacts"])

    def test_payload_has_each_file_with_its_mode(self) -> None:
        self.build()
        found = {name: f"{info.mode:04o}" for name, info in self.members().items() if info.isreg()}
        self.assertEqual(
            found,
            {
                "babel-paper/files.sha256": "0644",
                "babel-paper/palette/quickTool.json": "0644",
                "babel-paper/palette/quickTool2.json": "0644",
                "babel-paper/palette/quickTool3.json": "0644",
                "babel-paper/start": "0755",
                "xovi/apps/reader/lib/device.lua": "0644",
                "xovi/apps/reader/reader.sh": "0755",
                "xovi/one.so": "0644",
                "xovi/patches/floating.qmd": "0644",
                "xovi/start": "0755",
            },
        )
        self.assertEqual(self.members()["xovi/services/one"].linkname, "/home/root/xovi/scripts")
        self.assertTrue(self.members()["xovi/scripts/pre-start"].isdir())

    def test_payload_belongs_to_root_and_has_one_time(self) -> None:
        self.build()
        owners = {(info.uid, info.gid, info.uname, info.gname, info.mtime) for info in self.members().values()}
        self.assertEqual(owners, {(0, 0, "root", "root", self.catalog.epoch)})

    def test_edit_changes_only_its_words(self) -> None:
        self.build()
        self.assertEqual(self.read("xovi/apps/reader/lib/device.lua"), b"updates = no\nname = made-up\n")

    def test_start_script_is_for_the_planned_tablet(self) -> None:
        self.build()
        text = self.read("babel-paper/start").decode()
        self.assertIn('!= "reMarkable Ferrari"', text)
        self.assertIn('!= "3.29.1.0"', text)
        self.assertNotIn("@", text)
        self.assertNotIn("\r", text)

    def test_sums_agree_with_the_files(self) -> None:
        manifest = self.build()
        lines = self.read("babel-paper/files.sha256").decode().splitlines()
        sums = dict(reversed(line.split("  ", 1)) for line in lines)
        self.assertEqual(set(sums), {record["path"] for record in manifest["files"]} - {"babel-paper/files.sha256"})
        for name, expected in sums.items():
            self.assertEqual(hashlib.sha256(self.read(name)).hexdigest(), expected)

    def test_two_builds_are_the_same(self) -> None:
        self.build()
        second = self.folder / "second"
        bundle.build(self.plan(), self.artifacts, second)
        for path in self.output.iterdir():
            self.assertEqual(path.read_bytes(), (second / path.name).read_bytes(), path.name)

    def test_firmware_is_part_of_the_payload(self) -> None:
        first = self.build()["payload"]["sha256"]
        other = bundle.build(self.plan(firmware="3.29.0.153"), self.artifacts, self.folder / "second")
        self.assertNotEqual(first, other["payload"]["sha256"])

    def test_bundle_says_that_it_is_untested(self) -> None:
        manifest = self.build()
        text = (self.output / "RUNBOOK.txt").read_text(encoding="utf-8")
        self.assertEqual(manifest["status"], {"recipe": "pinned", "tablet": "untested"})
        self.assertIn("STATUS: UNTESTED RECIPE", text)
        self.assertIn(manifest["payload"]["sha256"], text)
        self.assertIn("Title of reader: Made-up note.", text)
        self.assertIn("5. START XOVI", text)
        self.assertIn("ssh TABLET", text)
        self.assertNotIn("@", text)

    def test_runbook_does_not_delete(self) -> None:
        self.build()
        text = (self.output / "RUNBOOK.txt").read_text(encoding="utf-8")
        self.assertNotRegex(text, r"\b(rm|rmdir|unlink|shred|truncate|mkfs|dd)\b|-delete\b|--remove-files|--overwrite")

    def test_runbook_archives_only_after_a_restart_and_a_copy(self) -> None:
        self.build()
        text = (self.output / "RUNBOOK.txt").read_text(encoding="utf-8").split("ARCHIVE THE BUNDLE")[1]
        parts = ("A. Restart the tablet", "grep xovi.so", "B. Make an inventory", "C. On the computer", "D. On", "mv ")
        places = [text.index(words) for words in parts]
        self.assertEqual(places, sorted(places))
        self.assertIn("mv babel-paper xovi babel-paper-archive-", text)

    def test_commands_for_the_computer_have_no_path_that_git_bash_changes(self) -> None:
        for text in (tablet.SEND, tablet.SAVE):
            words = tablet.commands(text, "a" * 64, ["babel-paper", "xovi"], {}).split()
            self.assertFalse([word for word in words if word.startswith("/") or ":/" in word])

    def test_runbook_does_not_promise_a_fresh_hash_table(self) -> None:
        self.build()
        text = (self.output / "RUNBOOK.txt").read_text(encoding="utf-8")
        self.assertIn("It cannot tell if the hash table is old or damaged.", " ".join(text.split()))

    def test_files_have_no_path_of_this_computer(self) -> None:
        self.build()
        for name in ("manifest.json", "approval.json", "RUNBOOK.txt"):
            text = (self.output / name).read_text(encoding="utf-8")
            for private in (str(self.folder), self.folder.as_posix(), json.dumps(str(self.folder))[1:-1]):
                self.assertNotIn(private, text)

    def test_runbook_without_a_palette_has_no_palette_step(self) -> None:
        self.profile.features.pop("palette")
        self.build()
        text = (self.output / "RUNBOOK.txt").read_text(encoding="utf-8")
        self.assertNotIn("PALETTE", text)
        self.assertIn("4. START XOVI", text)
        self.assertNotIn("babel-paper/palette", "".join(self.members()))

    def test_missing_and_changed_sources_stop(self) -> None:
        (self.artifacts / "loader" / LOADER).write_bytes(b"changed")
        (self.artifacts / "reader" / READER).unlink()
        self.refused(f"loader/{LOADER} has the wrong SHA-512; reader/{READER} is missing")

    def test_blocked_plan_stops(self) -> None:
        self.refused("the plan is blocked", self.plan(firmware="3.30.0.1"))

    def test_full_tablet_stops(self) -> None:
        self.refused("not sufficient", self.plan(free_kb=1024))

    def test_existing_folder_stays_the_same(self) -> None:
        for name in ("bundle", "bundle.partial"):
            with self.subTest(name):
                folder = self.folder / name
                folder.mkdir()
                (folder / "mine.txt").write_text("mine", encoding="utf-8")
                with self.assertRaisesRegex(bundle.BundleError, "already exists"):
                    self.build()
                self.assertEqual((folder / "mine.txt").read_text(encoding="utf-8"), "mine")
                (folder / "mine.txt").unlink()
                folder.rmdir()

    def test_paths_outside_the_bundle_stop(self) -> None:
        for path in (
            "/etc/systemd/system/one.service",
            "/home/root/.bashrc",
            "/home/root/.local/share/remarkable/xochitl/one",
            "/home/root/xovi/../.bashrc",
            "/home/root/xovi//one",
            "/home/root/xovi/one\ntwo",
            "/home/root/xovi\\one",
            "/home/root/",
            "xovi/one",
        ):
            with self.subTest(path):
                self.change_package("loader", install=(Item("directory", path),))
                self.refused("outside the folders of the bundle")

    def test_link_outside_the_bundle_stops(self) -> None:
        self.change_package("loader", install=(Item("link", "/home/root/xovi/one", target="/etc"),))
        self.refused("outside the folders of the bundle")

    def test_archive_that_leaves_its_folder_stops(self) -> None:
        tree = [{"tree": "/home/root/xovi/apps/reader", "source": READER, "member": "reader"}]
        self.use_source("reader", tree, READER, zip_bytes({"reader/../../../etc/one": (b"", 0o100644)}))
        self.refused("outside the folders of the bundle")

    def test_archive_with_a_link_stops(self) -> None:
        tree = [{"tree": "/home/root/xovi/apps/reader", "source": READER, "member": "reader"}]
        self.use_source("reader", tree, READER, zip_bytes({"reader/one": (b"/etc/passwd", 0o120777)}))
        self.refused("is not a normal file")

    def test_archive_without_its_files_stops(self) -> None:
        tree = [{"tree": "/home/root/xovi/apps/reader", "source": READER, "member": "other"}]
        self.use_source("reader", tree, READER, zip_bytes(READER_FILES))
        self.refused("does not have the folder other")
        missing = [{"file": "/home/root/xovi/one", "source": LOADER, "member": "xovi/two", "mode": "0644"}]
        self.use_source("loader", missing, LOADER, tar_bytes({"xovi/one": (b"", 0o644)}))
        self.refused("does not have the f")

    def test_edit_that_does_not_fit_stops(self) -> None:
        for path, old in (("lib/device.lua", "updates = maybe"), ("lib/device.lua", "a"), ("lib/none.lua", "a")):
            with self.subTest(path=path, old=old):
                edits = [{"path": path, "old": old, "new": "b"}]
                tree = [{"tree": "/home/root/xovi/apps/reader", "source": READER, "member": "reader", "edits": edits}]
                self.use_source("reader", tree, READER, zip_bytes(READER_FILES))
                self.refused("does not have")

    def test_two_sources_for_one_file_stop(self) -> None:
        tree = [{"tree": "/home/root/xovi", "source": READER, "member": "reader"}]
        self.use_source("reader", tree, READER, zip_bytes({"reader/start": (b"", 0o100755)}))
        self.refused("two sources install the same file: xovi/start")

    def test_check_finds_each_change(self) -> None:
        self.build()
        manifest = self.output / "manifest.json"
        payload = self.output / "payload.tar"
        text, data = manifest.read_text(encoding="utf-8"), payload.read_bytes()
        self.assertEqual(bundle.inspect(self.output), json.loads(text))

        payload.write_bytes(data[:-1] + b"x")
        with self.assertRaisesRegex(bundle.BundleError, "is not the file in the manifest"):
            bundle.inspect(self.output)
        payload.write_bytes(data)

        def change(edit) -> str:
            changed = json.loads(text)
            edit(changed)
            return json.dumps(changed)

        cases = {
            "is different from the manifest": (
                lambda item: item["files"].pop(),
                lambda item: item["files"][0].update(sha256="0" * 64),
                lambda item: item["files"][0].update(mode="0777"),
                lambda item: item["links"].clear(),
            ),
            "does not have": (
                lambda item: item["files"].append({"path": "xovi/two", "mode": "0644", "sha256": ""}),
                lambda item: item.pop("payload"),
            ),
        }
        for words, edits in cases.items():
            for edit in edits:
                manifest.write_text(change(edit), encoding="utf-8")
                with self.subTest(words), self.assertRaisesRegex(bundle.BundleError, words):
                    bundle.inspect(self.output)
        manifest.write_text("not JSON", encoding="utf-8")
        with self.assertRaisesRegex(bundle.BundleError, "does not have a correct manifest.json"):
            bundle.inspect(self.output)


class Staging(Workshop):
    def setUp(self) -> None:
        super().setUp()
        self.change_package("reader", depends=tuple(map(Relation.parse, ("loader", "remarkable-os<3.30"))))
        build = self.profile.builds["3.30.0.121"]
        plan = self.plan(firmware="3.30.0.121", system=build.system)
        self.system, self.reason = build.system, build.staging
        self.manifest = bundle.build(plan, self.artifacts, self.output)
        self.text = (self.output / "RUNBOOK.txt").read_text(encoding="utf-8")

    def test_isolated_feature_is_only_a_reason(self) -> None:
        states = {item["name"]: item["state"] for item in self.manifest["features"]}
        self.assertEqual(states, {"loader": "selected", "reader": "isolated", "palette": "selected"})
        self.assertNotIn("reader", {item["feature"] for item in self.manifest["checks"]})
        self.assertNotIn("reader", {item["package"] for item in self.manifest["files"]})
        self.assertNotIn(READER, json.dumps(self.manifest["sources"]))
        self.assertIn("NOT IN THIS BUNDLE\n\n- Title of reader: reader needs remarkable-os<3.30.\n", self.text)
        self.assertNotIn("Made-up note.", self.text)

    def test_bundle_says_that_it_is_for_staging(self) -> None:
        self.assertEqual(self.manifest["status"]["staging"], self.reason)
        self.assertIn("STATUS: UNTESTED RECIPE, STAGING ONLY\n", self.text)
        self.assertIn(self.reason, self.text)
        self.assertNotIn("@", self.text)

    def test_bundle_has_the_hashes_of_the_system_files(self) -> None:
        self.assertEqual(self.manifest["tablet"]["system"], self.system)
        with tarfile.open(self.output / "payload.tar") as archive:
            start = archive.extractfile("babel-paper/start").read().decode()
        steps = self.text.split("2. CHECK AND UNPACK")[1].split("tar -xf")[0]
        for file, sha256 in self.system.items():
            self.assertIn(f"{sha256}  {file}", start)
            self.assertIn(f"{sha256}  {file}", steps)


@unittest.skipUnless(SHELL, "this computer has no sh")
class RunbookCommands(Workshop):
    def setUp(self) -> None:
        super().setUp()
        items = self.catalog.packages["loader"].install
        self.change_package("loader", install=tuple(item for item in items if item.kind != "link"))
        self.digest = bundle.build(self.plan(), self.artifacts, self.output)["payload"]["sha256"]
        self.home = self.folder / "tablet" / "home" / "root"
        self.copy = self.home / f"babel-paper-copy-{self.digest[:12]}" / "payload.tar"
        self.copy.parent.mkdir(parents=True)
        (self.folder / "tablet" / "tmp").mkdir()
        self.system: dict[str, str] = {}
        shutil.copyfile(self.output / "payload.tar", self.copy)

    def run_commands(self, text: str) -> subprocess.CompletedProcess[str]:
        root = (self.folder / "tablet").as_posix()
        filled = tablet.commands(text, self.digest, ["babel-paper", "xovi"], self.system, root)
        return subprocess.run([SHELL, "-c", filled], capture_output=True, text=True, timeout=60)

    def files(self) -> dict[str, bytes]:
        return {
            path.relative_to(self.home).as_posix(): path.read_bytes() for path in self.home.rglob("*") if path.is_file()
        }

    def test_unpack_says_that_the_payload_is_complete(self) -> None:
        result = self.run_commands(tablet.UNPACK)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "The payload is complete.")
        self.assertEqual(self.files()["xovi/one.so"], b"one")

    def test_unpack_keeps_folders_that_are_there(self) -> None:
        for name in ("xovi", "shims", "babel-paper"):
            with self.subTest(name):
                mine = self.home / name / "mine.txt"
                mine.parent.mkdir()
                mine.write_bytes(b"mine")
                before = self.files()
                result = self.run_commands(tablet.UNPACK)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((result.stdout, self.files()), ("", before))
                shutil.rmtree(mine.parent)

    def test_unpack_stops_on_a_damaged_payload(self) -> None:
        self.copy.write_bytes(self.copy.read_bytes()[:-1] + b"x")
        before = self.files()
        result = self.run_commands(tablet.UNPACK)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("The payload is complete.", result.stdout)
        self.assertEqual(self.files(), before)

    def test_unpack_stops_on_different_system_files(self) -> None:
        for file in SYSTEM_FILES:
            path = self.folder / "tablet" / file[1:]
            path.parent.mkdir(parents=True)
            path.write_bytes(b"made-up")
            self.system[file] = hashlib.sha256(file.encode()).hexdigest()
        before = self.files()
        for file in SYSTEM_FILES:
            with self.subTest(file):
                result = self.run_commands(tablet.UNPACK)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("The payload is complete.", result.stdout)
                self.assertEqual(self.files(), before)
                (self.folder / "tablet" / file[1:]).write_text(file, encoding="utf-8")
        result = self.run_commands(tablet.UNPACK)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines()[-1], "The payload is complete.")

    def test_unpack_checks_each_file(self) -> None:
        sums = f"{'0' * 64}  xovi/one.so\n".encode()
        data = tar_bytes({"babel-paper/files.sha256": (sums, 0o644), "xovi/one.so": (b"one", 0o644)})
        self.digest = hashlib.sha256(data).hexdigest()
        copy = self.home / f"babel-paper-copy-{self.digest[:12]}" / "payload.tar"
        copy.parent.mkdir()
        copy.write_bytes(data)
        result = self.run_commands(tablet.UNPACK)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("The payload is complete.", result.stdout)

    def test_inventory_shows_changed_and_added_files(self) -> None:
        self.run_commands(tablet.UNPACK)
        (self.home / "xovi/apps/reader/lib/device.lua").write_bytes(b"changed")
        (self.home / "xovi/apps/reader/settings.reader.lua").write_bytes(b"settings")
        lines = self.run_commands(tablet.INVENTORY).stdout.splitlines()
        self.assertEqual(lines[0].split(": ")[0], "xovi/apps/reader/lib/device.lua")
        self.assertEqual(set(lines[1:]), {"babel-paper/files.sha256", "xovi/apps/reader/settings.reader.lua"})

    def test_archive_moves_all_files(self) -> None:
        self.run_commands(tablet.UNPACK)
        (self.home / "xovi/settings.lua").write_bytes(b"settings")
        before = self.files()
        self.assertEqual(self.run_commands(tablet.ARCHIVE).returncode, 0)
        folder = f"babel-paper-archive-{self.digest[:12]}/"
        moved = {name if name.startswith("babel-paper-copy-") else folder + name: data for name, data in before.items()}
        self.assertEqual(self.files(), moved)
        self.assertFalse((self.home / "xovi").exists())

    def test_archive_does_not_use_a_folder_that_is_there(self) -> None:
        self.run_commands(tablet.UNPACK)
        mine = self.home / f"babel-paper-archive-{self.digest[:12]}" / "mine.txt"
        mine.parent.mkdir()
        mine.write_bytes(b"mine")
        before = self.files()
        self.assertNotEqual(self.run_commands(tablet.ARCHIVE).returncode, 0)
        self.assertEqual(self.files(), before)


if __name__ == "__main__":
    unittest.main()
