import re
import unittest
from pathlib import Path

from reader.cjk.regions import REGIONS

FOLDER = Path(__file__).resolve().parents[1] / "reader" / "cjk" / "styletweaks" / "CJK"
SHEETS = {path.stem: path.read_text(encoding="utf-8") for path in FOLDER.glob("*.css")}
LANGUAGES = dict(zip(("Chinese_Simplified", "Chinese_Traditional", "Chinese_Hong_Kong", "Japanese", "Korean"), REGIONS))
FAMILIES = {region.tag: region.family for region in REGIONS}
BUNDLED = "Noto Sans CJK SC"
GENERIC = {"serif", "monospace", "inherit"}
ENGINE = {
    "font-style": {"normal", "italic"},
    "font-weight": {"bold", "inherit"},
    "line-break": {"auto", "normal", "loose", "strict", "anywhere"},
    "white-space": {"normal", "nowrap", "pre", "pre-line", "pre-wrap"},
    "word-break": {"normal", "break-all", "keep-all"},
    "-cr-hint": {"cjk-tailored", "strut-confined"},
    "-cr-only-if": {"inline", "-inline"},
}
MEASURES = {"font-size": r"\d+%", "line-height": r"\d(\.\d+)?", "text-indent": r"[012](em)?"}


def rules(text):
    found = []
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
        pairs = [line.strip().split(": ", 1) for line in body.strip().split(";") if line.strip()]
        found.append((selector.strip(), [(name, value.removesuffix(" !important")) for name, value in pairs]))
    return found


def matches(selector, tag):
    for operator, value, folded in re.findall(r'^\[lang(\|=|\^=)"([^"]+)"( i)?\]$', selector):
        text = tag.lower() if folded else tag
        return text.startswith(value) if operator == "^=" else text == value or text.startswith(value + "-")
    return False


def family_for(tag):
    chosen = None
    for selector, body in rules(SHEETS["By_language_tag"]):
        if "(" not in selector and any(matches(part.strip(), tag) for part in selector.split(",")):
            chosen = dict(body)["font-family"].split('"')[1]
    return chosen


class Tweaks(unittest.TestCase):
    def test_menu_names_are_unique_and_plain(self):
        self.assertEqual(set(SHEETS), {"By_language_tag", "Korean_whole_words", *LANGUAGES})
        for name in SHEETS:
            self.assertRegex(name, r"^[A-Z][A-Za-z_]+$")

    def test_only_syntax_that_the_engine_reads(self):
        for name, text in SHEETS.items():
            with self.subTest(name):
                self.assertEqual(text.count("{"), text.count("}"))
                self.assertNotRegex(text, r"/\*|@|:lang\(|writing-mode|text-emphasis")
                self.assertNotRegex(text, r'\|="[^"]*" i\]')
                self.assertLessEqual(set(re.findall(r":([a-z-]+)\(", text)), {"is", "not"})
                for selector, body in rules(text):
                    for property_name, value in body:
                        if property_name == "font-family":
                            names = {part.strip().strip('"') for part in value.split(",")}
                            self.assertLessEqual(names, GENERIC | set(FAMILIES.values()) | {BUNDLED})
                        elif property_name in MEASURES:
                            self.assertRegex(value, f"^{MEASURES[property_name]}$")
                        else:
                            self.assertIn(value, ENGINE[property_name], selector)

    def test_each_language_uses_its_own_family_first(self):
        for name, region in LANGUAGES.items():
            selector, body = rules(SHEETS[name])[0]
            self.assertEqual((selector, dict(body)["font-family"]), ("body", f'"{region.family}", "{BUNDLED}"'))

    def test_first_lines_follow_the_language(self):
        indents = {name: dict(dict(rules(SHEETS[name]))["body p"])["text-indent"] for name in LANGUAGES}
        self.assertEqual({name for name, value in indents.items() if value == "2em"}, {"Chinese_Hong_Kong", "Chinese_Simplified", "Chinese_Traditional"})
        self.assertEqual({name for name, value in indents.items() if value == "1em"}, {"Japanese", "Korean"})

    def test_only_japanese_uses_strict_line_breaks(self):
        strict = {name for name in LANGUAGES if dict(rules(SHEETS[name])[0][1]).get("line-break") == "strict"}
        self.assertEqual(strict, {"Japanese"})

    def test_whole_words_spare_chinese_and_japanese(self):
        first, second = rules(SHEETS["Korean_whole_words"])
        self.assertEqual(first, ("body", [("word-break", "keep-all")]))
        self.assertEqual(second, (':is([lang|="zh"], [lang|="ja"]) body, :is([lang|="zh"], [lang|="ja"])', [("word-break", "normal")]))

    def test_shared_rules_stay_the_same(self):
        shared = [[rule for rule in rules(SHEETS[name]) if rule[0] not in ("body", "body p", "body :is(rt, rubyBox[T=rt])")] for name in LANGUAGES]
        for other in shared[1:]:
            self.assertEqual(shared[0], other)

    def test_tag_rules_repeat_the_language_rules(self):
        tagged = [dict(body) for _, body in rules(SHEETS["By_language_tag"])]
        for name in LANGUAGES:
            own = dict(rules(SHEETS[name])[0][1])
            self.assertIn({"-cr-only-if": "-inline", **own}, tagged, name)


class LanguageTags(unittest.TestCase):
    def test_tags_found_in_books_reach_the_right_region(self):
        expected = {
            "zh-Hans": ("zh", "zh-CN", "zh-cn", "zh-Hans", "zh-Hans-CN", "zh-SG"),
            "zh-Hant": ("zh-TW", "zh-tw", "zh-Hant", "zh-hant", "zh-Hant-TW"),
            "zh-HK": ("zh-HK", "zh-hk", "zh-Hant-HK", "zh-MO", "zh-Hant-MO"),
            "ja": ("ja", "ja-JP"),
            "ko": ("ko", "ko-KR"),
        }
        for region, tags in expected.items():
            for tag in tags:
                self.assertEqual(family_for(tag), FAMILIES[region], tag)

    def test_other_languages_are_left_alone(self):
        for tag in ("en", "en-GB", "fr", "jam", "jv", "kok", ""):
            self.assertIsNone(family_for(tag), tag)


if __name__ == "__main__":
    unittest.main()
