import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from reader.cjk.proof import PAGES, build, documents
from reader.cjk.regions import CJK_BLOCKS, REGIONS, within

XHTML = "{http://www.w3.org/1999/xhtml}"
OPF = "{http://www.idpf.org/2007/opf}"
STANDARD = {"simplified": "gb2312", "traditional": "big5", "hong-kong": "big5hkscs", "japanese": "euc_jp", "korean": "johab"}


class ProofBook(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "proof.epub"
        build(self.path)

    def test_container_follows_the_epub_rules(self):
        with zipfile.ZipFile(self.path) as book:
            first = book.infolist()[0]
            self.assertEqual((first.filename, first.compress_type, book.read(first)), ("mimetype", zipfile.ZIP_STORED, b"application/epub+zip"))
            package = ElementTree.fromstring(book.read("content.opf"))
            listed = {item.get("href") for item in package.iter(OPF + "item")}
            self.assertEqual(listed | {"mimetype", "META-INF/container.xml", "content.opf"}, set(book.namelist()))
            spine = [item.get("idref") for item in package.iter(OPF + "itemref")]
            self.assertEqual(spine, [page[0] for page in PAGES])

    def test_the_same_book_is_written_each_time(self):
        first = self.path.read_bytes()
        build(self.path)
        self.assertEqual(self.path.read_bytes(), first)


class ProofPages(unittest.TestCase):
    def setUp(self):
        self.pages = {name.removesuffix(".xhtml"): ElementTree.fromstring(text.encode()) for name, text in documents().items() if name.endswith(".xhtml")}

    def test_each_page_declares_its_language(self):
        tags = {name: self.pages[name].get("lang") for name, *_ in PAGES}
        self.assertEqual({region.tag for region in REGIONS} - set(tags.values()), set())
        self.assertIsNone(tags["untagged"])
        self.assertFalse([node for node in self.pages["untagged"].iter() if node.get("lang")])

    def test_text_uses_only_the_national_character_set(self):
        for name, codec in STANDARD.items():
            for character in set("".join(self.pages[name].itertext())):
                if within(ord(character), CJK_BLOCKS):
                    with self.subTest(page=name, character=character):
                        self.assertTrue(character.encode(codec))

    def test_the_regions_page_repeats_each_probe_for_every_region(self):
        for row in list(self.pages["regions"].iter(XHTML + "tr"))[1:]:
            cells = row.findall(XHTML + "td")
            self.assertEqual([cell.get("lang") for cell in cells], [region.tag for region in REGIONS])
            self.assertEqual(len({cell.text for cell in cells}), 1)

    def test_ruby_and_unsupported_features_are_present(self):
        ruby = self.pages["ruby"]
        for tag in ("ruby", "rb", "rt", "rtc"):
            self.assertIsNotNone(ruby.find(f".//{XHTML}{tag}"), tag)
        limits = documents()["limits.xhtml"]
        self.assertRegex(limits, "writing-mode: vertical-rl")
        self.assertRegex(limits, "text-combine-upright: all")
        self.assertRegex(limits, "text-emphasis: filled dot")
        self.assertRegex(limits, "\u845b\U000e0100")

    def test_an_ideographic_indent_is_present(self):
        starts = [node.text for node in self.pages["simplified"].iter(XHTML + "p")]
        self.assertTrue(any(re.match("\u3000\u3000", text or "") for text in starts))


if __name__ == "__main__":
    unittest.main()
