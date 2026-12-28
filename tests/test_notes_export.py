from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_notes_made_up import OWNER, READER, MadePage, NotesCase, writing  # noqa: E402

from notes import NotFound, Reading, WrongPlace, markdown  # noqa: E402


class Exporting(NotesCase):
    def setUp(self) -> None:
        super().setUp()
        self.vault = self.home / "vault"
        self.vault.mkdir()
        self.name, self.pages = self.tablet.document(
            "课堂笔记: 1/2", MadePage().text((2, "标题"), "plain", (4, "one"), (4, "two"), (6, "to do")).highlight("marked", 4), MadePage().text("second page"))
        self.scan()

    def on(self) -> Path:
        markdown.turn_on(self.index, OWNER, self.name, self.vault)
        self.assertEqual(self.run_export(), [("written", 0)])
        return next(self.vault.glob("*.md"))

    def run_export(self) -> list[tuple[str, int]]:
        return [(one.state, one.edited_pages) for one in markdown.export(self.index, OWNER)]

    def change(self, at: int, page: MadePage) -> None:
        self.tablet.page(self.name, self.pages[at], page)
        self.tablet.describe(self.name, "课堂笔记: 1/2")
        self.scan()

    def edit(self, path: Path, old: str, new: str) -> None:
        text = path.read_bytes().decode("utf-8")
        self.assertIn(old, text)
        path.write_bytes(text.replace(old, new).encode("utf-8"))

    def test_nothing_is_written_until_the_owner_chooses_it(self):
        self.assertEqual((markdown.export(self.index, OWNER), list(self.vault.iterdir())), ([], []))
        with self.assertRaises(NotFound):
            markdown.turn_on(self.index, READER, self.name, self.vault)
        self.tablet.document("not chosen", MadePage().text("never"))
        self.scan()
        self.on()
        self.assertEqual([path.name for path in self.vault.iterdir()], ["课堂笔记 1 2.md"])

    def test_the_file_reads_well(self):
        text = self.on().read_text(encoding="utf-8")
        self.assertTrue(text.startswith(f"---\nbabel-note: {self.name}\n---\n\n# 课堂笔记: 1/2\n\n<!-- babel-page {self.pages[0]} "))
        self.assertIn("## Page 1\n\n### 标题\n\nplain\n\n- one\n- two\n- [ ] to do\n\n> marked\n<!-- babel-page-end -->", text)

    def test_a_second_run_does_not_touch_the_file(self):
        path = self.on()
        before = path.stat().st_mtime_ns
        self.assertEqual(self.run_export(), [("same", 0)])
        self.assertEqual((path.stat().st_mtime_ns, len(list(self.vault.iterdir()))), (before, 1))

    def test_text_around_the_pages_is_kept(self):
        path = self.on()
        self.edit(path, "---\nbabel-note", "---\ntags: [mine]\nbabel-note")
        self.edit(path, "# 课堂笔记: 1/2\n", "# My own title\n\nMy words before.\n")
        self.edit(path, "<!-- babel-page-end -->\n\n<!-- babel-page", "<!-- babel-page-end -->\n\nMy words between.\n\n<!-- babel-page")
        path.write_bytes(path.read_bytes() + "\nMy words after, 我的话.  \n\n\n".encode())
        self.change(1, MadePage().text("second page, changed"))
        self.assertEqual(self.run_export(), [("written", 0)])
        text = path.read_text(encoding="utf-8")
        for kept in ("tags: [mine]", "# My own title\n\nMy words before.\n", "My words between.", "second page, changed"):
            self.assertIn(kept, text)
        self.assertTrue(text.endswith("\nMy words after, 我的话.  \n\n\n"))

    def test_a_page_that_a_person_changed_is_never_written_again(self):
        path = self.on()
        self.edit(path, "second page", "second page, corrected by me")
        self.assertEqual(self.run_export(), [("same", 1)])
        self.change(1, MadePage().text("changed on the tablet"))
        self.change(0, MadePage().text("first page, new"))
        self.assertEqual(self.run_export(), [("written", 1)])
        text = path.read_text(encoding="utf-8")
        self.assertIn("second page, corrected by me", text)
        self.assertIn("first page, new", text)
        self.assertNotIn("changed on the tablet", text)

    def test_a_page_that_a_person_removed_stays_away(self):
        path = self.on()
        text = path.read_text(encoding="utf-8")
        found = list(markdown.BLOCK.finditer(text))
        path.write_text(text[:found[0].start()] + text[found[0].end():], encoding="utf-8", newline="\n")
        self.change(0, MadePage().text("first page, new"))
        self.assertEqual(self.run_export(), [("same", 0)])
        self.assertNotIn("first page", path.read_text(encoding="utf-8"))

    def test_a_new_page_goes_to_its_place(self):
        path = self.on()
        names = [self.pages[0], "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222", self.pages[1]]
        self.tablet.order(self.name, names)
        for name in names[1:3]:
            self.tablet.page(self.name, name, MadePage().text(f"new {name[0]}"))
        self.tablet.describe(self.name, "课堂笔记: 1/2")
        self.scan()
        self.assertEqual(self.run_export(), [("written", 0)])
        text = path.read_text(encoding="utf-8")
        self.assertEqual([found[1] for found in markdown.BLOCK.finditer(text)], names)
        self.assertIn("## Page 4\n\nsecond page", text)

    def test_a_file_that_a_person_moved_is_found(self):
        path = self.on()
        (self.vault / "Folder").mkdir()
        moved = path.rename(self.vault / "Folder" / "Renamed.md")
        self.change(1, MadePage().text("second page, changed"))
        self.assertEqual(self.run_export(), [("written", 0)])
        self.assertIn("second page, changed", moved.read_text(encoding="utf-8"))
        self.assertEqual([one.name for one in self.vault.rglob("*.md")], ["Renamed.md"])

    def test_another_note_at_the_old_place_is_left_alone(self):
        path = self.on()
        path.rename(self.vault / "Mine.md")
        other, _ = self.tablet.document("Other", MadePage().text("other words"))
        self.scan()
        markdown.turn_on(self.index, OWNER, other, self.vault)
        markdown.export(self.index, OWNER)
        (self.vault / "Other.md").rename(path)
        before = path.read_bytes()
        self.change(1, MadePage().text("second page, changed"))
        self.assertEqual(self.run_export(), [("written", 0), ("same", 0)])
        self.assertEqual(path.read_bytes(), before)
        self.assertIn("second page, changed", (self.vault / "Mine.md").read_text(encoding="utf-8"))

    def test_a_file_that_a_person_deleted_does_not_come_back(self):
        path = self.on()
        (self.vault / ".trash").mkdir()
        path.rename(self.vault / ".trash" / path.name)
        self.assertEqual(self.run_export(), [("removed by a person", 0)])
        self.assertEqual(list(self.vault.glob("*.md")), [])
        markdown.turn_on(self.index, OWNER, self.name, self.vault)
        self.assertEqual(self.run_export(), [("written", 0)])

    def test_a_file_with_the_same_name_is_not_overwritten(self):
        (self.vault / "课堂笔记 1 2.md").write_text("mine", encoding="utf-8")
        self.on()
        self.assertEqual((self.vault / "课堂笔记 1 2.md").read_text(encoding="utf-8"), "mine")
        self.assertTrue((self.vault / "课堂笔记 1 2 (2).md").exists())

    def test_damaged_marks_stop_the_export_of_that_file(self):
        path = self.on()
        for old, new in (("<!-- babel-page-end -->\n\n<!--", "\n\n<!--"), ("## Page 1", "\udcff")):
            whole = path.read_bytes()
            text = whole.decode("utf-8")
            self.assertIn(old, text)
            path.write_bytes(text.replace(old, new, 1).encode("utf-8", "surrogateescape"))
            before = path.read_bytes()
            self.change(1, MadePage().text(f"changed {len(old)}"))
            self.assertEqual(self.run_export(), [("the marks in the file are damaged", 0)])
            self.assertEqual(path.read_bytes(), before)
            path.write_bytes(whole)

    def test_windows_line_ends_are_kept(self):
        path = self.on()
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.run_export(), [("same", 0)])
        self.change(1, MadePage().text("second page, changed"))
        self.assertEqual(self.run_export(), [("written", 0)])
        self.assertNotIn(b"\n", path.read_bytes().replace(b"\r\n", b""))

    def test_an_edit_in_the_last_moment_is_not_lost(self):
        path = self.on()
        self.change(1, MadePage().text("second page, changed"))
        sync = os.fsync

        def late(number: int) -> None:
            sync(number)
            path.write_text("edited just now", encoding="utf-8")

        with mock.patch.object(os, "fsync", late):
            self.assertEqual(self.run_export(), [("changed by a person just now", 0)])
        self.assertEqual((path.read_text(encoding="utf-8"), len(list(self.vault.iterdir()))), ("edited just now", 1))

    def test_note_text_cannot_act_in_the_vault(self):
        self.change(0, MadePage().text("a <script>x</script> ![[file]] ![x](http://example.org/x.png) `= this` ```js <% tp %> %%%hidden %% \\<img src=x> $5 <!-- babel-page-end -->"))
        text = self.on().read_text(encoding="utf-8")
        line = next(line for line in text.split("\n") if "script" in line)
        self.assertIn("\\<script>x\\</script> !\\[[file]] !\\[x](http://example.org/x.png) \\`= this\\` \\`\\`\\`js \\<\\% tp %> %\\%\\%hidden %\\% \\\\\\<img src=x> \\$5 \\<!--", line)
        self.assertEqual(self.run_export(), [("same", 0)])

    def test_file_names_are_safe(self):
        for title, name in (("../../a\\b", "a b"), ("CON", "_CON"), ("com1.txt", "_com1.txt"), (" . ", "Untitled"), ("[[x]]#^|", "x"), (".hidden", "hidden"), ("字" * 300, "字" * 100)):
            with self.subTest(title):
                self.assertEqual(markdown.file_name(title), name)

    def test_handwriting_says_who_read_it(self):
        self.change(1, MadePage().write("中"))
        path = self.on()
        digest = self.index.waiting_ink(owner=OWNER)[0].digest
        self.index.add_reading(OWNER, digest, Reading("中\n大", "made-up", "1"))
        self.run_export()
        self.assertIn("## Page 2\n\n> [!note] Handwriting, read by a program\n> 中\n> 大\n", path.read_text(encoding="utf-8"))
        self.index.correct_ink(OWNER, digest, "中")
        self.run_export()
        self.assertIn("## Page 2\n\n> [!note] Handwriting\n> 中\n", path.read_text(encoding="utf-8"))

    def test_an_export_can_stop_and_the_file_stays(self):
        path = self.on()
        self.assertEqual((markdown.turn_off(self.index, OWNER, self.name), markdown.turn_off(self.index, OWNER, self.name)), (True, False))
        self.change(1, MadePage().text("second page, changed"))
        self.assertEqual((self.run_export(), "changed" in path.read_text(encoding="utf-8")), ([], False))

    def test_a_document_in_the_bin_is_not_written(self):
        path = self.on()
        before = path.read_bytes()
        self.tablet.describe(self.name, "a", "trash")
        self.scan()
        self.assertEqual((self.run_export(), path.read_bytes()), ([("not on the tablet now", 0)], before))

    def test_wrong_folders_are_refused(self):
        (self.home / "code" / ".git").mkdir(parents=True)
        for folder in (self.home / "code", self.tablet.root, self.path.parent):
            with self.subTest(folder.name), self.assertRaises(WrongPlace):
                markdown.turn_on(self.index, OWNER, self.name, folder)
        with self.assertRaises(FileNotFoundError):
            markdown.turn_on(self.index, OWNER, self.name, self.home / "absent")


class CommandLine(NotesCase):
    def run_cli(self, *words: str, said: str = "", owner: str = OWNER) -> tuple[int, object, str]:
        done = subprocess.run(
            [sys.executable, "-B", "-m", "notes", "--index", str(self.path), "--owner", owner, *words], cwd=HERE.parent, input=said.encode("utf-8"), capture_output=True, timeout=60,
            env={name: value for name, value in os.environ.items() if not name.startswith("BABEL_NOTES")})
        return done.returncode, json.loads(done.stdout) if done.stdout else None, done.stderr.decode("utf-8", "replace")

    def test_the_whole_way_from_the_tablet_to_the_vault(self):
        self.index.close()
        self.path.unlink()
        name, _ = self.tablet.document("我的笔记", MadePage().text("手写笔记").write("中"), b"damaged")
        (self.home / "vault").mkdir()
        self.assertEqual(self.run_cli("status")[0], 1)
        code, report, _ = self.run_cli("scan", str(self.tablet.root), "--reader", "builtin")
        self.assertEqual((code, report["documents"], report["pages"], report["problems"][0]["reason"]), (0, 1, 2, "this is not a tablet page"))
        self.assertEqual(self.run_cli("documents")[1][0]["title"], "我的笔记")
        page = self.run_cli("pages", name)[1][0]
        self.assertEqual(self.run_cli("ink", "write", page["ink"], said="中文 by hand\n")[1], {"changed": True})
        found = self.run_cli("search", "中文", "--kind", "ink")[1]
        self.assertEqual((found["total"], found["hits"][0]["text"], found["hits"][0]["origin"]), (1, "中文 by hand", "person"))
        self.assertEqual(self.run_cli("search", "笔记", "--viewer", READER)[1]["total"], 0)
        self.assertEqual(self.run_cli("share", page["revision_id"], READER)[1], {"shared_notes": 2})
        self.assertEqual((self.run_cli("search", "笔记", "--viewer", READER)[1]["total"], len(self.run_cli("shares")[1])), (1, 1))
        self.assertEqual(self.run_cli("withdraw", page["revision_id"], READER)[1], {"withdrawn": True})
        self.assertEqual(self.run_cli("export", "on", name, str(self.home / "vault"))[0], 0)
        self.assertEqual(self.run_cli("export", "run")[1][0]["state"], "written")
        self.assertIn("手写笔记", (self.home / "vault" / "我的笔记.md").read_text(encoding="utf-8"))
        self.assertEqual(self.run_cli("export", "off", name)[1], {"stopped": True})
        self.assertEqual(self.run_cli("status")[1]["ink"], {"pages": 1, "read": 1})

    def test_ink_goes_out_and_comes_in(self):
        self.tablet.document("a", MadePage().write("中"))
        self.scan()
        self.assertEqual(self.run_cli("ink", "out", str(self.home / "ink"))[1], {"handed_out": 1})
        file = self.home / "readings.json"
        file.write_text(json.dumps({"format": "babel-paper-readings/1", "engine": "a", "engine_version": "1", "readings": [{"ink": "x", "input_sha256": "y", "text": "z"}]}), encoding="utf-8")
        code, done, _ = self.run_cli("ink", "in", str(file))
        self.assertEqual((code, done["added"], len(done["problems"])), (0, 0, 1))
        self.assertGreater(len(writing("中")), 0)

    def test_an_account_is_needed(self):
        for owner in ("", "public"):
            with self.subTest(owner):
                code, said, trouble = self.run_cli("search", "a", owner=owner)
                self.assertNotEqual(code, 0)
                self.assertEqual((said, bool(trouble)), (None, True))
        self.assertEqual(self.run_cli("search", "a", "--viewer", "")[0], 1)
        self.assertEqual(self.run_cli("share", "none", READER)[0], 1)


if __name__ == "__main__":
    unittest.main()
