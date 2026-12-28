import re
import unicodedata
from typing import Iterable, NamedTuple

UNSEEN = (0xAD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF)
ACCENTS = range(0x300, 0x370)
VARIANTS = (*range(0xFE00, 0xFE10), *range(0xE0100, 0xE01F0))
DROPPED = dict.fromkeys((*UNSEEN, *ACCENTS, *VARIANTS))
WORD = re.compile(r"[^\W_]+")
NUMBER = re.compile(r"(?:\d-?){6,}x?")
FIRST_CJK = "\u2e80"
INSIDE_LETTERS = 4
MOST_LETTERS = 200


class Words(NamedTuple):
    each: tuple[str, ...]
    joined: str


def fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).casefold().translate(DROPPED)
    return " ".join(unicodedata.normalize("NFKC", plain).split())


def words(text: str) -> Words:
    each = tuple(WORD.findall(fold(text)))
    return Words(each, "".join(each))


def query(text: str) -> Words:
    each = []
    for piece in fold(text[:MOST_LETTERS]).split():
        each += [piece.replace("-", "")] if NUMBER.fullmatch(piece) else WORD.findall(piece)
    return Words(tuple(each), "".join(each))


def _has(one: Words, word: str) -> bool:
    inside = len(word) >= INSIDE_LETTERS or any(letter >= FIRST_CJK for letter in word)
    return inside and word in one.joined or any(known.startswith(word) for known in one.each)


def _all_in(asked: Words, fields: list[Words]) -> bool:
    return all(any(_has(one, word) for one in fields) for word in asked.each)


def rank(asked: Words, title: str, names: Iterable[str], others: Iterable[str]) -> int | None:
    if not asked.each:
        return None
    first = words(title)
    if _all_in(asked, [first]):
        return 0 if first.joined == asked.joined else 1 if first.joined.startswith(asked.joined) else 2
    named = [first, *map(words, names)]
    if _all_in(asked, named):
        return 3
    return 4 if _all_in(asked, [*named, *map(words, others)]) else None
