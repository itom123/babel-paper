import contextlib
import io
import struct
import tempfile
import unittest
from pathlib import Path

from reader.cjk.__main__ import main
from reader.cjk.audit import inspect
from reader.cjk.proof import PROBES
from reader.cjk.regions import REGIONS, repertoire
from reader.cjk.sfnt import FontError, read_faces

OPEN = "This Font Software is licensed under the SIL Open Font License, Version 1.1."


def blocks(items, start):
    offsets, body = [], b""
    for item in items:
        offsets.append(start + len(body))
        body += item
    return offsets, body


def tagged(items, start=0):
    offsets, body = blocks([data for _, data in items], start + 2 + 6 * len(items))
    records = b"".join(struct.pack(">4sH", tag.ljust(4).encode(), offset) for (tag, _), offset in zip(items, offsets))
    return struct.pack(">H", len(items)) + records + body


def listed(items):
    offsets, body = blocks(items, 2 + 2 * len(items))
    return struct.pack(f">{1 + len(items)}H", len(items), *offsets) + body


def name_table(names):
    texts = [text.encode("utf-16-be") for text in names.values()]
    offsets, body = blocks(texts, 0)
    records = b"".join(struct.pack(">6H", 3, 1, 0x409, ident, len(text), offset) for ident, text, offset in zip(names, texts, offsets))
    return struct.pack(">3H", 0, len(names), 6 + len(records)) + records + body


def cmap_groups(mapping):
    groups = []
    for codepoint, glyph in sorted(mapping.items()):
        if groups and codepoint == groups[-1][1] + 1 and glyph == groups[-1][2] + codepoint - groups[-1][0]:
            groups[-1][1] = codepoint
        else:
            groups.append([codepoint, codepoint, glyph])
    body = b"".join(struct.pack(">3I", *group) for group in groups)
    return struct.pack(">4HI", 0, 1, 3, 10, 12) + struct.pack(">2H3I", 12, 0, 16 + len(body), 0, len(groups)) + body


def cmap_segments(segments):
    segments = [*segments, (0xFFFF, 0xFFFF, 1, None)]
    count = len(segments)
    glyphs, ranges = [], []
    for index, (_, _, _, listed_glyphs) in enumerate(segments):
        ranges.append(2 * (count - index + len(glyphs)) if listed_glyphs else 0)
        glyphs += listed_glyphs or []
    starts, ends, deltas, _ = zip(*segments)
    words = [2 * count, 0, 0, 0, *ends, 0, *starts, *deltas, *ranges, *glyphs]
    body = struct.pack(f">{3 + len(words)}H", 4, 6 + 2 * len(words), 0, *words)
    return struct.pack(">4HI", 0, 1, 3, 1, 12) + body


def substitution(mapping, extension=False):
    glyphs = sorted(mapping)
    deltas = {(mapping[glyph] - glyph) & 0xFFFF for glyph in glyphs}
    if len(deltas) == 1:
        subtable = struct.pack(">3H", 1, 6, deltas.pop()) + struct.pack(f">{2 + len(glyphs)}H", 1, len(glyphs), *glyphs)
    else:
        ranges = b"".join(struct.pack(">3H", glyph, glyph, index) for index, glyph in enumerate(glyphs))
        subtable = struct.pack(f">{3 + len(glyphs)}H", 2, 6 + 2 * len(glyphs), len(glyphs), *(mapping[glyph] for glyph in glyphs))
        subtable += struct.pack(">2H", 2, len(glyphs)) + ranges
    if extension:
        subtable = struct.pack(">2HI", 1, 1, 8) + subtable
    return struct.pack(">4H", 7 if extension else 1, 0, 1, 8) + subtable


def gsub_table(languages, extension=False):
    plain = struct.pack(">3H", 0, 0xFFFF, 0)
    systems = [(tag, struct.pack(">4H", 0, 0xFFFF, 1, index)) for index, tag in enumerate(languages)]
    records = tagged(systems, 2)
    script = struct.pack(">H", 2 + len(records)) + records + plain
    features = [("locl", struct.pack(">3H", 0, 1, index)) for index in range(len(languages))]
    offsets, body = blocks([tagged([("hani", script)]), tagged(features), listed([substitution(mapping, extension) for mapping in languages.values()])], 10)
    return struct.pack(">5H", 1, 0, *offsets) + body


def font(cmap, names, weight=400, embedding=0, gsub=None):
    tables = {"OS/2": struct.pack(">5H", 4, 0, weight, 5, embedding), "cmap": cmap, "name": name_table(names)}
    if gsub:
        tables["GSUB"] = gsub
    return tables


def assembled(tables, base=0):
    offsets, body = blocks([data + bytes(-len(data) % 4) for data in tables.values()], base + 12 + 16 * len(tables))
    records = b"".join(struct.pack(">4s3I", tag.encode(), 0, offset, len(data)) for (tag, data), offset in zip(tables.items(), offsets))
    return struct.pack(">4s4H", b"OTTO", len(tables), 0, 0, 0) + records + body


def collection(fonts):
    start = 12 + 4 * len(fonts)
    offsets, body = [], b""
    for tables in fonts:
        offsets.append(start + len(body))
        body += assembled(tables, offsets[-1])
    return struct.pack(f">4s2HI{len(fonts)}I", b"ttcf", 1, 0, len(fonts), *offsets) + body


EVERY = {codepoint: index + 1 for index, codepoint in enumerate(sorted(set().union(*map(repertoire, REGIONS))))}


def shapes(region):
    first = 60000 + len(PROBES) * REGIONS.index(region)
    return {ord(character): first + index for index, character in enumerate(PROBES)}


def regional(weight, omit=(), license=OPEN, embedding=0, switching=True):
    fonts = []
    for region in REGIONS:
        own = shapes(region)
        mapping = {codepoint: glyph for codepoint, glyph in (EVERY | own).items() if codepoint not in omit}
        languages = {other.system: {own[codepoint]: glyph for codepoint, glyph in shapes(other).items()} for other in REGIONS if other is not region}
        fonts.append(font(cmap_groups(mapping), {1: region.family, 13: license}, weight, embedding, gsub_table(languages) if switching else None))
    return collection(fonts)


class Scratch(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, name, data):
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return path


class OpenTypeReader(Scratch):
    def face(self, cmap, gsub=None, names=None):
        return read_faces(self.write("one.otf", assembled(font(cmap, names or {1: "Made Up"}, gsub=gsub))))[0]

    def test_segment_and_group_maps_agree(self):
        segments = cmap_segments([(0x41, 0x43, 0xFFFF, None), (0x4E00, 0x4E03, 0, [7, 0, 9, 8]), (0x5000, 0x5001, 5, [1, 2])])
        expected = {0x41: 0x40, 0x42: 0x41, 0x43: 0x42, 0x4E00: 7, 0x4E02: 9, 0x4E03: 8, 0x5000: 6, 0x5001: 7}
        self.assertEqual(self.face(segments).cmap, expected)
        self.assertEqual(self.face(cmap_groups(expected)).cmap, expected)

    def test_supplementary_characters_are_mapped(self):
        self.assertEqual(self.face(cmap_groups({0x282E2: 3})).cmap, {0x282E2: 3})

    def test_language_picks_the_regional_glyph(self):
        languages = {"JAN": {5: 6, 7: 8}, "KOR": {5: 9, 7: 2}}
        for extension in (False, True):
            face = self.face(cmap_groups({0x9AA8: 5, 0x76F4: 7}), gsub_table(languages, extension))
            found = {language: [face.localized(codepoint, "hani", language) for codepoint in (0x9AA8, 0x76F4)] for language in ("JAN", "KOR", "ZHS")}
            self.assertEqual(found, {"JAN": [6, 8], "KOR": [9, 2], "ZHS": [5, 7]})

    def test_family_prefers_the_typographic_name(self):
        self.assertEqual(self.face(cmap_groups({0x41: 1}), names={1: "Made Up Medium", 16: "Made Up"}).family, "Made Up")

    def test_a_collection_keeps_each_family_and_weight(self):
        faces = read_faces(self.write("two.ttc", collection([font(cmap_groups({0x41: 1}), {1: "First"}), font(cmap_groups({0x42: 2}), {1: "Second"}, 700)])))
        self.assertEqual([(face.family, face.weight, face.cmap) for face in faces], [("First", 400, {0x41: 1}), ("Second", 700, {0x42: 2})])

    def test_damaged_files_are_refused(self):
        whole = assembled(font(cmap_groups({0x41: 1}), {1: "Made Up"}))
        endless = assembled(font(cmap_groups({0x41: 1}).replace(struct.pack(">2I", 0x41, 0x41), struct.pack(">2I", 0x41, 0xFFFFFFFF)), {1: "Made Up"}))
        for data in (b"", b"plain text, not a font", whole[:60], whole[:-20], endless, b"ttcf" + bytes(20)):
            with self.subTest(size=len(data)):
                self.assertRaises(FontError, read_faces, self.write("bad.otf", data))


class RegionalAudit(Scratch):
    def problems(self):
        return {(row.region.tag, row.weight): row.problems for row in inspect([self.folder]) if row.problems}

    def test_complete_set_passes_from_the_provisioned_folder(self):
        self.write("Regular/regular.ttc", regional(400))
        self.write("Bold/bold.ttc", regional(700))
        self.write("license/LICENSE", b"text")
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["audit", str(self.folder)]), 0)
        self.assertEqual(output.getvalue().count("ok\n"), 10)

    def test_a_missing_weight_fails(self):
        self.write("regular.ttc", regional(400))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(main(["audit", str(self.folder)]), 1)
        self.assertEqual(output.getvalue().count("no font"), 5)

    def test_a_single_family_is_not_blamed_for_the_absent_ones(self):
        japanese = next(region for region in REGIONS if region.tag == "ja")
        mapping = {codepoint: index + 1 for index, codepoint in enumerate(sorted(repertoire(japanese)))}
        self.write("one.otf", assembled(font(cmap_groups(mapping), {1: japanese.family, 13: OPEN})))
        self.assertNotIn(("ja", 400), self.problems())
        self.assertEqual(len(self.problems()), 9)

    def test_a_missing_character_is_named(self):
        self.write("regular.ttc", regional(400, omit=(0x282E2,)))
        self.write("bold.ttc", regional(700))
        self.assertEqual(self.problems(), {("zh-HK", 400): ("missing characters: 1, first U+282E2",)})

    def test_fonts_without_language_switching_fail(self):
        self.write("regular.ttc", regional(400, switching=False))
        self.write("bold.ttc", regional(700))
        self.assertEqual(set(self.problems()), {(region.tag, 400) for region in REGIONS})

    def test_licence_and_embedding_limits_fail(self):
        self.write("regular.ttc", regional(400, license="All rights reserved."))
        self.write("bold.ttc", regional(700, embedding=2))
        found = self.problems()
        self.assertIn("licence", found["ja", 400][0])
        self.assertIn("embedding", found["ja", 700][0])

    def test_unreadable_input_has_its_own_exit_code(self):
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["audit", str(self.write("note.otf", b"plain text, not a font"))]), 2)
            self.assertEqual(main(["audit", str(self.folder / "absent.otf")]), 2)


class Repertoires(unittest.TestCase):
    def test_national_sets_are_complete(self):
        counts = {region.tag: sum(0x4E00 <= codepoint <= 0x9FFF for codepoint in repertoire(region)) for region in REGIONS}
        self.assertEqual(counts["zh-Hans"], 20902)
        self.assertGreater(counts["zh-Hant"], 13000)
        self.assertGreater(counts["zh-HK"], counts["zh-Hant"])
        self.assertGreater(counts["ja"], 9000)
        korean = repertoire(REGIONS[-1])
        self.assertTrue(set(range(0xAC00, 0xD7A4)) <= korean)

    def test_probe_characters_exist_in_every_region(self):
        for region in REGIONS:
            self.assertTrue(set(map(ord, PROBES)) <= repertoire(region), region.tag)


if __name__ == "__main__":
    unittest.main()
