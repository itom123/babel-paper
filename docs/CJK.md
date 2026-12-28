# Chinese, Japanese and Korean reading

Opt-in style tweaks for KOReader, a font check and a proof book. The baseline is KOReader v2026.07.1. Nothing here changes a book file. No result comes from a tablet yet. Clear the [device release gates](../COORDINATOR.md) before you copy anything to a Paper Pro.

## Prepare

Run these commands from the root of the repository. `NEW_DIRECTORY` must not exist. It must be outside the repository.

```console
python -I reader/fonts.py NEW_DIRECTORY
python -m reader.cjk audit NEW_DIRECTORY
python -m reader.cjk proof proof.epub
```

The first command downloads the two pinned Noto Serif CJK collections and their licence. It puts them in `Regular/`, `Bold/` and `license/`. The other commands work offline.

The audit prints one line for each region and weight, and ends with exit code 1 if something is wrong. It checks the family name, the weight, the national character set, the licence and the embedding permission. The percentage is the share of characters that take the shape of another region when the text has that language tag. It must be 99% or more. Collections (`.ttc`) and single fonts (`.otf`) are accepted.

Copy these items into the KOReader folder and start KOReader again. The fonts use 51 MiB.

| Source | Destination |
|---|---|
| the two `.ttc` files and `LICENSE` | `fonts/noto-serif-cjk/` |
| `reader/cjk/styletweaks/CJK/` | `styletweaks/CJK/` |

To remove everything, delete the two destination folders.

Do not add Noto Sans CJK SC. KOReader contains it. The tweaks use it if the serif fonts are absent, but then bold text is synthetic.

## Use

Open *Style tweaks*, *User style tweaks*, *CJK*. All tweaks are off at first.

| Book | Action |
|---|---|
| Pages have language tags | Hold *By language tag* and select *Use on all books*. It changes only text with a Chinese, Japanese or Korean tag. |
| No change, because the tags are absent | Turn on the tweak for the language. Set *Typography rules* to the same language. |
| Tags are wrong | Do the same. Also clear *Respect embedded lang tags*. |
| Hong Kong, tags are absent | Turn on *Chinese Hong Kong* only. KOReader has no Hong Kong typography rules, and the Traditional entry gives Taiwan shapes. |
| Korean, lines must not break in a word | Also turn on *Korean whole words*. Do not use it on all books: Chinese or Japanese text without tags then breaks at wrong places. |
| English with some CJK words | Hold *Noto Serif CJK SC* in the font list and make it the fallback font. Language tags still select the regional shape. |

The tweaks replace the fonts of the book. If characters are missing or wrong, turn the tweak off for that book.

## What the tweaks set

| | Chinese | Japanese | Korean |
|---|---|---|---|
| Font | SC, TC or HK serif | JP serif | KR serif |
| First line | 2 em | 1 em | 1 em |
| Line height | 1.7 | 1.8 | 1.7 |
| Line breaks | KOReader rules | strict: no small kana or ー at the start of a line | between syllables, or between words |

These rules apply to all languages:

- Bold text uses the real bold font.
- `em`, `i` and `cite` are upright, and `em` is bold. A publisher class that sets italics still slants the text.
- Runs with another language tag, for example English, use your KOReader font and its true italic.
- Ruby has half the size of the text. In Japanese text it does not change the line spacing.
- A paragraph that starts with an ideographic space gets no second indent.
- The text width is a multiple of the character size.

The publisher's own indents, line heights and line-break rules have priority. Fonts and upright emphasis do not follow the publisher.

KOReader already narrows adjacent punctuation and adds a quarter em between Han and Latin text. The tweaks do not repeat this.

## Read the proof

Open `proof.epub` with *By language tag* on. All text in it is made up.

| Page | Correct result |
|---|---|
| Regional forms | Shapes change between the columns. 直 has a corner stroke at the lower left only in JP and KR. The comma and the full stop are in the centre only in TC and HK. |
| Four languages, five pages | Serif text, real bold headings, upright emphasis. The English title is in italics. The last paragraph of the Simplified page aligns with the others. |
| One light, four names | The English text does not change. |
| ルビ | All lines of the first paragraph have the same spacing. |
| 縦組みと圏点 | The limits below: no vertical text, no dots, a gap after the first 葛. |
| Last page | No language tag, so nothing changes. Turn on *Japanese* to change it. |

## Limits of KOReader v2026.07.1

| Feature | Result | Action |
|---|---|---|
| Vertical writing | Not available. Text runs from left to right. | None. A change that rotates the page is open upstream: [KOReader 16584](https://github.com/koreader/koreader/pull/16584), [crengine 775](https://github.com/koreader/crengine/pull/775). |
| Tate-chu-yoko, emphasis dots | Ignored. | None. |
| Ruby above and below | Available. A long reading makes its base wider. | None. |
| Bopomofo | Above the character, not beside it. A tone mark can move to a second line. | Set *Font Kerning* to *off* for the book. |
| Korean after Latin text or digits | A false gap: `km 였다` for `km였다`. | Set *Font Kerning* to *off* for the book. |
| Variation selectors | The standard shape appears, then a blank gap. | None. |
| Latin italics without a language tag in CJK text | Become upright. | None. |

With *Font Kerning* off, KOReader does not narrow punctuation and does not apply language tags inside a font. Use it only for these books.

For changes to the tweaks:

- A `font-family` list selects the first installed family. It does not supply missing characters. The fallback list of KOReader does.
- `:lang()`, `unicode-range`, `font-feature-settings` and `writing-mode` have no effect.
- `[lang|="zh-TW" i]` does not match a tag that contains capital letters. Use `[lang^="zh-tw" i]`.
- KOReader identifies a tweak by its file name. Keep each name unique.

## Evidence

Tested on 28 December 2026 with the official Linux x86_64 build, without a display, at 1620 × 2160 and 229 dpi. The style sheets, bundled fonts and reader modules that this work uses are the same files as in the `remarkable-aarch64` build. The compiled engine is not the same file.

The proof book was laid out at 14 text sizes, from 18 to 44.

| Check | KOReader default | With the tweaks |
|---|---|---|
| Small kana or ー at the start of a line, Japanese page | 19 | 0 |
| Closing mark at the start or opening mark at the end of a line | 0 | 0 |
| `……` or `——` divided between lines | 0 | 0 |
| Different line spacings on the ruby page | 2 at each size | 1 at each size |
| Korean lines that divide a word | 74 of 146 | 0 of 167 with *Korean whole words* |
| English page with *By language tag* on | | the same pixels |

The bundled Noto Sans CJK SC 1.004 gives Hong Kong text the Mainland shape for all 15,316 characters examined. The serif collections correct this.

The unit tests use made-up fonts and text. They need no download:

```console
python -m unittest discover -s tests -v
```

## Not verified

- The Paper Pro panel: thin strokes at small sizes, contrast, ghosting, speed, memory and battery.
- Real books with publisher styles or embedded fonts.
- Footnotes and page anchors.

## Sources

- crengine at the release revision: [language rules](https://github.com/koreader/crengine/blob/b32a88ffbbf505cf2ea5208c1a49002d70d3609f/crengine/src/textlang.cpp), [line layout](https://github.com/koreader/crengine/blob/b32a88ffbbf505cf2ea5208c1a49002d70d3609f/crengine/src/lvtextfm.cpp), [style properties](https://github.com/koreader/crengine/blob/b32a88ffbbf505cf2ea5208c1a49002d70d3609f/crengine/src/lvstsheet.cpp)
- KOReader: [style tweaks](https://github.com/koreader/koreader/blob/v2026.07.1/frontend/apps/reader/modules/readerstyletweak.lua), [typography rules](https://github.com/koreader/koreader/blob/v2026.07.1/frontend/apps/reader/modules/readertypography.lua)
- W3C layout requirements: [Chinese](https://www.w3.org/TR/clreq/), [Japanese](https://www.w3.org/TR/jlreq/), [Korean](https://www.w3.org/TR/klreq/)
