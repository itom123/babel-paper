from dataclasses import dataclass
from functools import lru_cache

CJK_BLOCKS = ((0x2E80, 0x9FFF), (0xAC00, 0xD7A3), (0xF900, 0xFAFF), (0xFE30, 0xFE4F), (0xFF00, 0xFFEF), (0x20000, 0x3FFFF))
HAN_BLOCKS = ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x3FFFF))


@dataclass(frozen=True)
class Region:
    tag: str
    family: str
    system: str
    codec: str


REGIONS = (
    Region("zh-Hans", "Noto Serif CJK SC", "ZHS", "gbk"),
    Region("zh-Hant", "Noto Serif CJK TC", "ZHT", "big5"),
    Region("zh-HK", "Noto Serif CJK HK", "ZHH", "big5hkscs"),
    Region("ja", "Noto Serif CJK JP", "JAN", "euc_jis_2004"),
    Region("ko", "Noto Serif CJK KR", "KOR", "johab"),
)


def within(codepoint, blocks):
    return any(first <= codepoint <= last for first, last in blocks)


@lru_cache(None)
def repertoire(region):
    text = set()
    for prefix in (b"", b"\x8f"):
        for lead in range(0x81, 0xFF):
            for trail in range(0x31, 0xFF):
                try:
                    text.update((prefix + bytes((lead, trail))).decode(region.codec))
                except UnicodeDecodeError:
                    continue
    return frozenset(codepoint for codepoint in map(ord, text) if within(codepoint, CJK_BLOCKS))


def script(codepoint):
    if within(codepoint, HAN_BLOCKS):
        return "hani"
    if 0x3041 <= codepoint <= 0x30FF:
        return "kana"
    if within(codepoint, ((0xAC00, 0xD7A3), (0x3131, 0x318E))):
        return "hang"
    return None
