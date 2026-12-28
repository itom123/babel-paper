from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1])]

from device import facts, tablet

SHELL = shutil.which("sh")
GOOD = "machine=reMarkable Ferrari\narch=aarch64\nos=3.29.1.0\nfree_kb=1000\nexists=/home/root/xovi\nend=1\n"


class Parse(unittest.TestCase):
    def test_reads_all_facts(self) -> None:
        self.assertEqual(
            facts.parse(GOOD),
            facts.Facts("reMarkable Ferrari", "aarch64", "3.29.1.0", 1000, ("/home/root/xovi",)),
        )

    def test_reads_files_from_different_terminals(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "facts.txt"
            windows = GOOD.replace("\n", "\r\n")
            for data in (GOOD.encode(), windows.encode("utf-8-sig"), windows.encode("utf-16")):
                path.write_bytes(data)
                self.assertEqual(facts.load(path), facts.parse(GOOD))
            path.write_bytes(b"machine=\xff\xfe\xfd")
            with self.assertRaises(facts.FactsError):
                facts.load(path)

    def test_stops_on_facts_that_are_not_complete(self) -> None:
        lines = GOOD.splitlines()
        cases = {
            "empty": "",
            "cut": "\n".join(lines[:-1]),
            "twice": "\n".join([lines[0], *lines]),
            "unknown": "\n".join(["serial=1", *lines]),
            "message": "\n".join(["Welcome", *lines]),
            "no value": GOOD.replace("aarch64", ""),
            "folder": GOOD.replace("/home/root/xovi", "/home/root/other"),
            "after the end": GOOD + "exists=/home/root/shims\n",
            "bad end": GOOD.replace("end=1", "end=0"),
            "bad number": GOOD.replace("1000", "many"),
            "not ASCII": GOOD.replace("1000", "\u0661"),
        }
        cases.update({f"without {line}": "\n".join(item for item in lines if item != line) for line in lines[:4]})
        for name, text in cases.items():
            with self.subTest(name), self.assertRaises(facts.FactsError):
                facts.parse(text)


@unittest.skipUnless(SHELL, "this computer has no sh")
class Scripts(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("sys/devices/soc0/machine", "reMarkable Ferrari\n")
        self.write("etc/os-release", 'ID=codex\nIMG_VERSION="3.29.1.0"\n')
        self.write("home/root/xovi/start", "#!/bin/sh\necho started\n")
        self.write("home/root/xovi/exthome/qt-resource-rebuilder/hashtab", "made-up")

    def write(self, name: str, text: str) -> None:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        path.chmod(0o755)

    def run_script(self, text: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run([SHELL, "-c", text], capture_output=True, text=True, timeout=60)

    def start(self) -> subprocess.CompletedProcess[str]:
        return self.run_script(tablet.start_script("reMarkable Ferrari", "3.29.1.0", self.root.as_posix()))

    def refused(self, words: str) -> None:
        result = self.start()
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertIn(words, result.stderr)

    def test_facts_script_gives_facts(self) -> None:
        result = self.run_script(tablet.facts_script(self.root.as_posix()))
        found = facts.parse(result.stdout)
        self.assertEqual((found.machine, found.firmware), ("reMarkable Ferrari", "3.29.1.0"))
        self.assertEqual(found.folders, ("/home/root/xovi",))
        self.assertGreater(found.free_kb, 0)

    def test_facts_script_only_reads(self) -> None:
        before = sorted(path.relative_to(self.root) for path in self.root.rglob("*"))
        self.run_script(tablet.facts_script(self.root.as_posix()))
        self.assertEqual(before, sorted(path.relative_to(self.root) for path in self.root.rglob("*")))
        words = tablet.facts_script().split()
        self.assertFalse({"rm", "mv", "cp", "tee", "mount", "umount", "systemctl", "reboot", ">", ">>"} & set(words))

    def test_start_runs_on_the_planned_tablet(self) -> None:
        result = self.start()
        self.assertEqual((result.returncode, result.stdout.strip()), (0, "started"), result.stderr)

    def test_start_prefers_the_version_of_the_update_file(self) -> None:
        self.write("usr/share/remarkable/update.conf", "[General]\nREMARKABLE_RELEASE_VERSION=3.30.0.1\n")
        self.refused("not for 3.30.0.1")

    def test_start_reads_the_system_file_if_the_update_file_is_empty(self) -> None:
        self.write("usr/share/remarkable/update.conf", "REMARKABLE_RELEASE_VERSION=\n")
        self.assertEqual(self.start().returncode, 0)

    def test_start_stops_on_a_different_version(self) -> None:
        for text, words in (
            ('IMG_VERSION="3.29.1.0-beta"', "not for 3.29.1.0-beta"),
            ("VERSION=3.29.1.0", "an unknown version"),
        ):
            with self.subTest(text):
                self.write("etc/os-release", f"{text}\n")
                self.refused(words)

    def test_start_stops_on_a_different_model(self) -> None:
        self.write("sys/devices/soc0/machine", "reMarkable Chiappa\n")
        self.refused("not for reMarkable Chiappa")

    def test_start_stops_without_a_hash_table(self) -> None:
        self.write("home/root/xovi/exthome/qt-resource-rebuilder/hashtab", "")
        self.refused("There is no hash table")


if __name__ == "__main__":
    unittest.main()
