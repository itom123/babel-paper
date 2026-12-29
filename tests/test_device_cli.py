from __future__ import annotations

import ast
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from test_device_support import Workshop

from device import cli
from device.catalog import Catalog, Profile

STABLE = "3.29.1.0"
STAGING = "3.30.0.121"


def facts_of(firmware: str) -> str:
    system = Profile.load().builds[firmware].system
    hashes = "".join(f"sha256={sha256} {file}\n" for file, sha256 in system.items())
    return f"machine=reMarkable Ferrari\narch=aarch64\nos={firmware}\nfree_kb=50000000\n{hashes}end=1\n"


GOOD = facts_of(STABLE)
ACCEPT = [
    word
    for name in ("annotated-filter", "duplicate-annotated", "extract-pages", "bettertoc", "toc")
    for word in ("--accept-writer", name)
]
FORBIDDEN = {
    "asyncio", "ctypes", "ftplib", "http", "importlib", "multiprocessing", "os", "paramiko", "pty", "requests",
    "runpy", "smtplib", "socket", "socketserver", "ssl", "subprocess", "telnetlib", "urllib", "webbrowser",
}


class Commands(Workshop):
    def setUp(self) -> None:
        super().setUp()
        self.facts = self.folder / "facts.txt"
        self.facts.write_text(GOOD, encoding="utf-8")

    def run_command(self, *arguments: object) -> tuple[int, str, str]:
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            code = cli.main([str(item) for item in arguments])
        return code, output.getvalue(), errors.getvalue()

    def use_staging_facts(self) -> None:
        self.facts.write_text(facts_of(STAGING), encoding="utf-8")

    def use_made_up_data(self) -> None:
        for kind, value in ((Catalog, self.catalog), (Profile, self.profile)):
            patch = mock.patch.object(kind, "load", return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_features_show_risks_and_refusals(self) -> None:
        code, text, _ = self.run_command("features")
        self.assertEqual(code, 0)
        self.assertIn("Needs --accept-writer bettertoc: bettertoc writes toc.rm into document folders.", text)
        self.assertIn("bounded-pages already does this.", text)
        self.assertIn("tripletap", text.split("Refused")[1])
        self.assertIn("Firmware 3.29.0.153, 3.29.1.0, 3.30.0.121 (staging only)\n", text)

    def test_facts_script_is_plain_shell_text(self) -> None:
        code, text, _ = self.run_command("facts-script")
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("version() {\n") and text.endswith('echo "end=1"\n'))
        self.assertNotIn("@", text)

    def test_plan_shows_the_state(self) -> None:
        code, text, _ = self.run_command("plan", "--facts", self.facts)
        self.assertEqual(code, 0)
        self.assertIn("Tablet: untested. No one has approved this plan on a tablet.", text)
        self.assertIn("Build: the interface program and Qt 6.10.3 are the files of this firmware.", text)
        for words in ("Blocked", "Staging only", "Not on this firmware"):
            self.assertNotIn(words, text)

    def test_build_without_hashes_is_known_only_by_its_number(self) -> None:
        self.facts.write_text(facts_of("3.29.0.153"), encoding="utf-8")
        code, text, _ = self.run_command("plan", "--facts", self.facts)
        self.assertEqual(code, 0)
        self.assertIn("Build: known only by its version number.", text)

    def test_staging_plan_shows_what_it_leaves_out(self) -> None:
        self.use_staging_facts()
        code, text, _ = self.run_command("plan", "--facts", self.facts)
        self.assertEqual(code, 0)
        self.assertIn("Build: the interface program and Qt 6.10.3 are the files of this firmware.", text)
        self.assertIn("Staging only.", text)
        shown, left_out = text.split("\nNot on this firmware\n")
        self.assertNotIn("koreader", shown)
        self.assertRegex(left_out, r"koreader +appload needs remarkable-os<3\.30\.")
        code, text, _ = self.run_command("sources", "--facts", self.facts)
        self.assertEqual((code, text.count("url = ")), (0, 2))
        code, text, errors = self.run_command("sources", "--facts", self.facts, "--feature", "palette")
        self.assertEqual((code, text), (1, ""))
        self.assertIn("Blocked: floating-toolbar needs remarkable-os<3.30.", errors)

    def test_plan_without_the_hashes_of_a_staging_build_stops(self) -> None:
        self.facts.write_text("".join(line for line in facts_of(STAGING).splitlines(True) if "sha256" not in line), encoding="utf-8")
        code, text, _ = self.run_command("plan", "--facts", self.facts)
        self.assertEqual(code, 1)
        self.assertIn("The facts do not have the SHA-256 of /usr/bin/xochitl. Read the facts again.", text)
        self.assertNotIn("Build:", text)

    def test_blocked_plan_has_its_own_exit_code(self) -> None:
        self.facts.write_text(GOOD.replace("3.29.1.0", "3.30.0.1"), encoding="utf-8")
        code, text, _ = self.run_command("plan", "--facts", self.facts)
        self.assertEqual(code, 1)
        self.assertIn("The firmware 3.30.0.1 is not one of the known builds", text)
        self.assertNotIn("Build:", text)
        code, text, errors = self.run_command("sources", "--facts", self.facts)
        self.assertEqual((code, text), (1, ""))
        self.assertIn("Blocked: The firmware 3.30.0.1", errors)

    def test_plan_as_json(self) -> None:
        code, text, _ = self.run_command("plan", "--facts", self.facts, "--set", "full", "--json", *ACCEPT)
        plan = json.loads(text)
        self.assertEqual((code, plan["ready"], plan["blocked"]), (0, True, []))
        self.assertEqual(plan["status"]["tablet"], "untested")
        covered = {item["name"]: item["covered_by"] for item in plan["features"] if item["covered_by"]}
        self.assertEqual(covered, {"selection-scroll": "bounded-pages"})

    def test_wrong_input_stops_with_one_line(self) -> None:
        cases = {
            "nonsense is not a feature": ("plan", "--facts", self.facts, "--feature", "nonsense"),
            "tripletap is refused": ("plan", "--facts", self.facts, "--feature", "tripletap"),
            "none.txt": ("plan", "--facts", self.folder / "none.txt"),
            "does not have a correct manifest.json": ("status", "--bundle", self.folder),
        }
        for words, arguments in cases.items():
            with self.subTest(words):
                code, text, errors = self.run_command(*arguments)
                self.assertEqual((code, text, errors.count("\n")), (1, "", 1))
                self.assertIn(words, errors)

    def test_sources_are_a_curl_configuration(self) -> None:
        code, text, _ = self.run_command("sources", "--facts", self.facts, "--without", "koreader")
        blocks = text.strip().split("\n\n")
        self.assertEqual(code, 0)
        self.assertIn('proto = "=https"', blocks[0])
        self.assertNotIn("koreader", text)
        self.assertEqual(len(blocks[1:]), len({block.splitlines()[1] for block in blocks[1:]}))
        for block in blocks[1:]:
            self.assertRegex(block, r'\Aurl = "https://[^"\s]+"\noutput = "[\w.-]+/[\w.-]+"\Z')

    def test_build_and_status(self) -> None:
        self.use_made_up_data()
        build = ("build", "--facts", self.facts, "--artifacts", self.artifacts, "--output", self.output)
        code, text, errors = self.run_command(*build)
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("Status: untested recipe", text)
        code, text, errors = self.run_command(*build)
        self.assertEqual((code, text), (1, ""))
        self.assertIn("already exists", errors)

        code, text, _ = self.run_command("status", "--bundle", self.output)
        self.assertEqual(code, 1)
        self.assertIn("Status: untested recipe", text)

        path = self.output / "approval.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(tested_by="owner", tested_on="2026-12-28")
        for check in record["checks"]:
            check["result"] = "pass"
        path.write_text(json.dumps(record), encoding="utf-8")
        code, text, _ = self.run_command("status", "--bundle", self.output)
        self.assertEqual(code, 0)
        self.assertIn("Status: approved on the tablet", text)

        path.write_text("not JSON", encoding="utf-8")
        code, text, _ = self.run_command("status", "--bundle", self.output)
        self.assertEqual(code, 1)
        self.assertIn("Status: untested recipe", text)

    def test_staging_bundle_has_no_approval(self) -> None:
        self.use_staging_facts()
        self.use_made_up_data()
        build = ("build", "--facts", self.facts, "--artifacts", self.artifacts, "--output", self.output)
        code, text, errors = self.run_command(*build)
        self.assertEqual((code, errors), (0, ""))
        self.assertIn("Status: untested recipe, staging only", text)
        path = self.output / "approval.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record.update(tested_by="owner", tested_on="2026-12-28")
        for check in record["checks"]:
            check["result"] = "pass"
        path.write_text(json.dumps(record), encoding="utf-8")
        code, text, _ = self.run_command("status", "--bundle", self.output)
        self.assertEqual(code, 1)
        self.assertIn("Status: passed on the tablet, staging only", text)

    def test_audit_shows_a_folder_without_recipes(self) -> None:
        code, text, _ = self.run_command("audit", "--vellum", self.folder)
        self.assertEqual(code, 1)
        self.assertIn("has no recipes", text)


class Boundaries(unittest.TestCase):
    def test_project_files_have_no_address_and_no_account(self) -> None:
        files = [*(ROOT / "device").glob("*.*"), *(ROOT / "tests").glob("test_device*.py"), ROOT / "docs" / "DEVICE.md"]
        self.assertGreater(len(files), 20)
        for path in files:
            text = path.read_text(encoding="utf-8")
            with self.subTest(path.name):
                self.assertNotRegex(text, r"\w@\w")
                self.assertNotRegex(text, r"(?<![\w.])(?![34]\.)\d{1,3}(\.\d{1,3}){3}(?![\w.])")

    def test_program_cannot_connect_or_run_programs(self) -> None:
        for path in sorted((ROOT / "device").glob("*.py")):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            names = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names.update(item.name.split(".")[0] for item in node.names)
                elif isinstance(node, ast.ImportFrom):
                    names.add((node.module or "").split(".")[0])
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                    self.assertNotIn(node.func.id, ("__import__", "eval", "exec", "compile"), path.name)
            with self.subTest(path.name):
                self.assertFalse(names & FORBIDDEN)
                self.assertLessEqual(names, {*sys.stdlib_module_names, "device"})


if __name__ == "__main__":
    unittest.main()
