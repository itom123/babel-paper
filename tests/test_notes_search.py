from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_notes_made_up import OWNER, READER, MadePage, NotesCase  # noqa: E402

from notes import NotAnIndex, NoteIndex, words  # noqa: E402


class Searching(NotesCase):
    def hold(self, *texts: str) -> None:
        self.tablet.document("Notebook", MadePage().text(*texts))
        self.scan()

    def test_chinese_words_of_any_length_are_found(self):
        self.hold("今天学习手写笔记的整理方法。", "明天再写", "手 写 体")
        for query, count in (("写", 3), ("手写", 2), ("笔记", 1), ("手写笔记", 1), ("学习手写笔记的整理方法", 1), ("法", 1), ("记笔", 0), ("学手", 0), ("今天 整理", 1), ("今天 明天", 0)):
            with self.subTest(query):
                self.assertEqual(self.index.search(query, viewer=OWNER).total, count)

    def test_japanese_and_korean_words_are_found(self):
        self.hold("東京でカメラを買いました", "ﾊﾟｿｺﾝ と ガラス", "한국어를 공부합니다", "한국 사람")
        for query, count in (("カメラ", 1), ("東京", 1), ("買い", 1), ("パソコン", 1), ("ｶﾞﾗｽ", 1), ("한국", 2), ("한국어", 1), ("공부", 1), ("니다", 1), ("국사", 0), ("를", 1)):
            with self.subTest(query):
                self.assertEqual(self.index.search(query, viewer=OWNER).total, count)

    def test_decomposed_korean_and_accents_are_the_same_words(self):
        self.hold("\u1112\u1161\u11ab\u1100\u1173\u11af 메모", "cafe\u0301 Ünïcode STRASSE", "ＦＵＬＬ　ｗｉｄｔｈ", "eﬃcient ﬁle", "so\u00adft hy\u200bphen")
        for query in ("한글", "café", "CAFE", "unicode", "straße", "full width", "ｆｕｌｌ", "efficient", "file", "soft", "hyphen"):
            with self.subTest(query):
                self.assertEqual(self.index.search(query, viewer=OWNER).total, 1)

    def test_latin_words_match_from_their_start(self):
        self.hold("The reMarkable tablet, version 3.15")
        for query, count in (("remark", 1), ("markable", 0), ("tablet version", 1), ("3.15", 1), ("tablet missing", 0)):
            with self.subTest(query):
                self.assertEqual(self.index.search(query, viewer=OWNER).total, count)

    def test_chinese_beside_latin_is_split(self):
        self.hold("学习Python笔记3本")
        for query in ("python", "学习", "笔记", "3", "学习python"):
            with self.subTest(query):
                self.assertEqual(self.index.search(query, viewer=OWNER).total, 1)

    def test_signs_in_a_query_are_not_commands(self):
        self.hold("alpha beta", "手写")
        for query in ('"', "alpha OR beta", "NEAR(alpha beta)", "alpha*", "-beta", 'alpha" OR "x', "words:alpha", "'; DROP TABLE search; --", "^alpha", "(", "手写*", "%", "\0", "😀"):
            with self.subTest(query):
                self.index.search(query, viewer=OWNER)
        self.assertEqual((self.texts("alpha* beta"), self.texts("alpha OR beta"), self.index.search("  \n", viewer=OWNER)), (["alpha beta"], [], (0, ())))
        with self.assertRaises(ValueError):
            self.index.search("字" * 301, viewer=OWNER)

    def test_the_marks_point_at_the_found_words(self):
        self.hold("Naïve ﬁle of 手写笔记 and " + "long words " * 40 + "最后的手写")
        hit = self.index.search("naive FILE 笔记", viewer=OWNER).hits[0]
        self.assertEqual([hit.snippet[start:end] for start, end in hit.marks], ["Naïve", "ﬁle", "笔记"])
        self.assertLess(len(hit.snippet), 165)
        late = self.index.search("最后", viewer=OWNER).hits[0]
        self.assertEqual(([late.snippet[start:end] for start, end in late.marks], late.snippet[0]), (["最后"], "…"))

    def test_results_come_in_pages(self):
        self.hold(*(f"word number{at}" for at in range(25)))
        first = self.index.search("word", viewer=OWNER, limit=20)
        rest = self.index.search("word", viewer=OWNER, limit=20, offset=20)
        self.assertEqual((first.total, len(first.hits), len(rest.hits)), (25, 20, 5))
        self.assertEqual(len({hit.note_id for hit in first.hits + rest.hits}), 25)
        for more in ({"limit": 0}, {"limit": 101}, {"offset": -1}, {"kinds": ("other",)}):
            with self.subTest(more), self.assertRaises(ValueError):
                self.index.search("word", viewer=OWNER, **more)

    def test_kinds_and_documents_can_be_chosen(self):
        name, _ = self.tablet.document("a", MadePage().text("same word").highlight("same mark", 4))
        self.tablet.document("b", MadePage().text("same again"))
        self.scan()
        self.assertEqual(self.index.search("same", viewer=OWNER).total, 3)
        self.assertEqual(self.texts("same", kinds=("highlight",)), ["same mark"])
        self.assertEqual(self.index.search("same", viewer=OWNER, document=name).total, 2)

    def test_a_new_way_of_folding_renews_the_words_once(self):
        self.hold("手写笔记")
        self.index.close()
        with mock.patch.object(words, "FOLDING", "test"):
            with self.assertRaises(NotAnIndex):
                NoteIndex(self.path)
            with NoteIndex(self.path, write=True) as index:
                self.assertEqual(index.search("笔记", viewer=OWNER).total, 1)
            with NoteIndex(self.path) as index:
                self.assertEqual(index.search("笔记", viewer=OWNER).total, 1)

    def test_a_reader_and_a_writer_can_work_at_the_same_time(self):
        self.hold("手写笔记")
        with NoteIndex(self.path) as reader:
            with self.index.writing() as conn:
                conn.execute("UPDATE documents SET title='changed'")
                self.assertEqual(reader.search("笔记", viewer=OWNER).hits[0].title, "Notebook")
            self.assertEqual(reader.search("笔记", viewer=OWNER).hits[0].title, "changed")


class Words(unittest.TestCase):
    def test_tokens(self):
        self.assertEqual(words.tokens("手写笔记 Ünï-code 한국 사람"), "手写 写笔 笔记 记 uni code 한국 국 사람 람")
        self.assertEqual(words.tokens("手 写，笔\n记"), "手写 写 笔记 记")
        self.assertEqual(words.tokens("—…!? \n"), "")

    def test_clean_text_can_always_be_saved(self):
        self.assertEqual(words.clean("a\r\nb\u2028c\0\ud800 \n"), "a\nb\nc")
        self.assertEqual(words.one_line(" a \n\t b "), "a b")


if __name__ == "__main__":
    unittest.main()
