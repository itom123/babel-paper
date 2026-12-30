# Private tablet notes

`notes/` reads typed text, highlights and handwriting from a snapshot of a reMarkable tablet. It keeps them in a private search index on this computer. It does not use the network.

It needs Python 3.12 or later and no other package. `rmscene` is optional.

## Rules

1. The snapshot is only read.
2. Nothing is deleted. A changed page gets a new revision and the old revision stays. The database refuses each deletion. To remove all notes, delete the index file.
3. Only the owner sees a note. There is no public setting.
4. A page that cannot be read stays in the list with a reason. Its last readable text stays in search.
5. The program reads what the tablet shows. It leaves out hidden layers, erased ink, deleted text and the bin.
6. Reports contain ids and reasons. They contain no titles and no note text.

## Use

Put the index on a local disk, outside each Git checkout. The program refuses other places.

```
set BABEL_NOTES_INDEX=<private folder>\notes.sqlite3
set BABEL_NOTES_OWNER=<account id>
python -m notes scan <snapshot folder>
python -m notes status
python -m notes search 手写 笔记
python -m notes documents
python -m notes pages <document id>
```

Each command writes JSON. `python -m notes --help` lists all commands.

`scan` has these options:

| Option | Use |
|---|---|
| `--source NAME` | Name the tablet. Use a different name for each tablet of one owner. |
| `--part` | The folder holds only some documents. No document is marked as missing. |
| `--full` | Read all pages again. Accept this folder as the truth, also where a document is older. |
| `--reader NAME` | `auto`, `builtin` or `rmscene`. |

A second scan of an unchanged folder opens no page files and writes nothing. If a document in the folder is older than the one in the index, the newer one stays, and no document is marked as missing.

## Use from the library

```python
from notes import NoteIndex, Reading, scan

with NoteIndex(path, write=True) as index:
    report = scan(index, folder, owner=str(user["id"]))

with NoteIndex(path) as index:
    found = index.search("手写 笔记", viewer=str(user["id"]), kinds=("typed", "ink"), limit=20, offset=0)
```

- Open one `NoteIndex` for each thread or request. Without `write=True` it cannot change the file.
- `viewer` and `owner` are the id of the signed-in account, as text. Always take them from the session. An empty value, a number, or a name such as `public` or `guest` raises `NotAllowed`.
- `found.total` is the number of notes. `found.hits` holds one part of them.
- `hit.marks` gives the places of the found words in `hit.snippet`. The text is plain text: escape it before you put it on a page.
- `hit.origin` is `tablet`, `machine` or `person`.
- `hit.source_page` is the page of the PDF, from 1. It is empty for a notebook and for an inserted page.
- `index.page(revision_id, viewer=...)` gives all notes of one revision. `index.note(note_id, viewer=...)` gives one note.

`note_id` stays the same when the text of the note changes. `revision_id` changes with each change of the page file. A new index gives the same ids.

A document belongs to the first account that scans it. For another account it is reported and skipped.

## Search

All words must be in the same note. Chinese, Japanese and Korean words of 1 or 2 characters work. A Latin word matches from its start. Case, accents, full width and half width make no difference. Spaces that a program puts between Chinese or Japanese characters make no difference.

`words.py` holds all folding rules. To change them, change `FOLDING` too. The next scan then renews the search words.

## Sharing

```
python -m notes share <revision id> <reader account id>
python -m notes withdraw <revision id> <reader account id>
```

- A share is for one revision of one page and one reader.
- It covers the text that is there at that moment. A later change, a later reading of the ink and a later correction stay private until the owner shares again.
- The reader sees the title and the page number of that moment. The reader does not see the folder or the ink.
- A share of a newer revision replaces the older share of that page.
- When the page leaves the tablet, the reader sees nothing.

## Pages and formats

| Format | Typed text | Highlights | Ink |
|---|---|---|---|
| Version 6 | Yes | Yes | Yes |
| Versions 5 and 3 | They have none | From the `.highlights` list | Yes |
| Other | Pending | Pending | Pending |

The page list comes from `cPages`, then from `pages`. A page that only `pages` names comes last. If no list names a page, the program uses the page files. A notebook needs no PDF and no EPUB.

**The built-in reader comes first,** because only it knows the size of the paper, subheadings, numbered lists and pictures. If it cannot read a part of a page, `auto` tries `rmscene` and keeps the result that loses less. Until 30 December 2026 the order was the other way round. The rows had been measured with the built-in reader, but most pages were made with `rmscene`: with the wrong paper width, and with subheadings as `bold`. So measure with `auto`, the reader that is really in use. `rmscene` drops such parts without an error, so the program counts them and marks the page as `partial`. The program also stops its log messages, because they can contain note text.

## Ink

```python
for ink in index.waiting_ink(owner=account, document=None, limit=50):
    index.add_reading(account, ink.digest, recognize(ink))
```

`recognize` takes an `Ink` and gives a `Reading(text, engine, engine_version, language, confidence)`. If it fails, call `index.ink_failed(account, ink.digest)`: the ink then goes to the end of the line.

- `ink.rows` holds the rows from top to bottom. `stroke.points` holds `(x, y)` pairs.
- There are 226 units in an inch. `x` is 0 at the centre of the page. `y` is 0 at the top and grows downward.
- `ink.digest` depends only on the strokes. A reading stays when only the typed text of the page changes.
- The text of a person wins over each reading of a program. `index.readings(digest, owner=...)` lists all of them with their source.

To use a program that runs apart from this one:

1. `python -m notes ink out <private folder>` writes one JSON file for each waiting ink. The files contain handwriting: delete them when you are done.
2. Read them with a local program.
3. `python -m notes ink in <file>` takes in the results:

```json
{"format": "babel-paper-readings/1", "engine": "name", "engine_version": "1.0", "language": "ko",
 "readings": [{"ink": "<digest>", "input_sha256": "<SHA-256 of the JSON file>", "text": "...", "confidence": 0.9, "made_at": "2026-01-01T12:00:00+00:00"}]}
```

The engine, its version and `input_sha256` are necessary. A reading of a file that was not handed out is refused.

`python -m notes ink write <digest>` takes your own text from standard input.

## Markdown for Obsidian

```
python -m notes export on <document id> <folder>
python -m notes export run
python -m notes export off <document id>
```

Nothing is written before `export on`. Each document gets one file. `export run` writes only pages between their `babel-page` marks.

- Text outside the marks stays as it is.
- If you change a page between its marks, the program does not write that page again.
- If you remove a page or delete the file, it does not come back. Use `export on` again to start new.
- If you move or rename the file in the folder, the program finds it.
- If the marks are damaged, the program leaves the file alone and tells you.
- Note text cannot load pictures, run code or hide other text in the vault.

The folder must be on a local disk, outside a Git checkout, and apart from the index and the snapshot. Another program does the WebDAV sync.

## Tests

```
python -B -m unittest discover -s tests -p "test_notes*.py"
```

The tests make their own files in the temporary folder. Without `rmscene` its tests are skipped. To run them, use a separate environment:

```
python -m venv .venv-notes
.venv-notes\Scripts\python -m pip install rmscene==0.8.0
.venv-notes\Scripts\python -B -m unittest discover -s tests -p "test_notes*.py"
```

`BABEL_NOTES_PAGES=<folder>` compares both readers on the version 6 files of a folder. It prints file names only.

## Not done

- Versions 5 and 3 are tested only with made-up files. Their layout agrees with the public parsers `rmrl` and `remarks`, but the sign for a hidden layer in an old page is not confirmed. Check one old page with a hidden layer before you share old pages.
- Landscape pages: the strokes come as the tablet stores them. They are not turned.
- A highlight that is drawn by hand has no text. `status` counts these pages.
- Traditional and simplified characters are different characters in search.
- `ink.rows` finds rows by their height. Columns and drawings can give wrong rows.
- The program cannot see that a page file ends too early if it ends exactly between two blocks.
- Tags of the tablet are not read.
- The index is not encrypted. The program checks accounts, and Windows protects the file.

## Credit

The built-in reader follows the format as `rmscene` 0.8.0 reads it. `rmscene` is Copyright (c) 2023 Rick Lupton, MIT licence. The rows of typed text are [measured](#typed-text-and-the-ink-beside-it).

## New notes without the Windows app

`bridge.collect` keeps one private copy of the native note files. It takes them from the folder of the Windows app and straight from the tablet over USB. It never writes to either of them.

- The tablet gets two commands: one lists files, the other sends the files that were asked for.
- A document is taken only if its `lastModified` is newer, or if a page is absent in the copy. The metadata file is written last, so a copy that was cut short is tried again.
- Nothing is deleted. An empty or reset tablet changes nothing.
- Equal bytes keep their time, so the scan does not read them again.
- Books are not copied: no PDF and no EPUB.

Scan the copy, not the two sources. [All ways to the library](ROUTES.md) are on a page of their own. Keep it in a folder that only the owner can open.

## Notes in an EPUB

The tablet makes its own pages from an EPUB, and other pages after each change of the text size. Thus a page number means nothing in another place. `notes/tied.py` ties each note to **words**. It reads the pages that the tablet made (`<document>.pdf`) only for this, and keeps no copy of them.

| Note | What is kept |
| --- | --- |
| Highlight (`lit`) | Its words, and 80 letters before and after |
| Line under words, ring around words (`on`) | The words, and each point of the stroke as a place between their letters and a height above their line |
| Line beside a paragraph (`by`) | The sentences beside it, the side, and the shape |
| Handwriting (`note`) | The words of the line beside it, and the strokes as they are |

- A page that was added has no words. Its notes stand after the last words before it.
- The pages are right only if their number is the one that the document names (`cPages.original` or `originalPageCount`). If not, or if they are not there, highlights keep their words and ink waits. The next run tries again.
- It needs `pypdfium2`. Without it, only highlights are tied.
- Measured on 29 December 2026 with all 73 real books, numbers only: 3,637 of 3,641 notes find their place in the text of the original EPUB. Of 1,482 highlights, 1,469 lie on their words, 12 stand beside them, and one is not found.

## Pages of a notebook

`layers.sqlite3` has each page of a notebook, and each page that was put into a PDF, as format 4. Table `sheets` has one row for each of them:

| Column | Meaning |
| --- | --- |
| `left`, `top`, `wide`, `high` | The page with all that is on it. It is never smaller than the screen it was written on |
| `screen` | The height of this screen: 1872, 2160 or 1458 |
| `template` | The paper: `lines`, `dots`, `grid`, `margin` or `hexagon`, and its size. Empty is blank. It follows the tablet without new ink |
| `small` | A light drawing for an overview, about a third of the page |

**Pictures.** A page can hold pictures: a photo, a screenshot, or the small calendar that the tablet puts on the notes of a meeting. Block 14 names the files, and block 15 has the four corners of each picture and the part of the file that it shows. The files lie in a folder with the name of the page. Both drawings have `pictures`: the name, three corners (upper left, upper right, lower left) and the part. Table `pictures` has the files. A row without data waits for its file, and each run looks for it again. Only PNG and JPEG are possible.

Before 30 December 2026 such a page was `partial`, so its handwriting was never read. A picture on a page of a PDF or an EPUB is read, but not shown yet. The tablet had none.

**Notebooks follow the tablet, books do not.** A notebook that goes to the bin, or a page that is deleted, leaves the search and the pages at the next run. If it comes back on the tablet, it comes back here. So `keep` names only `pdf` and `epub`, and `books` names the documents that the library really has. A PDF is not always a book: the guide of the tablet, or a PDF that the intake left out, goes with the tablet too. The files stay in the private recovery store.

## Typed text and the ink beside it

Ink beside typed text has no place of its own. It hangs from a letter. Thus the rows of the text must stand where the tablet puts them (`notes/typeset.py`).

- **Ink hangs from the baseline of the row that has its letter.** A line break belongs to the row before it. The end of the text is the place of its last letter or line break.
- **Deleted letters stay in the file, and ink can hang from them.** They have a place, but no width.
- `Look` has the size of the letters, the distance between rows, and the room above and below a paragraph. A heading has 63.5 units, a subheading 45.3, `bold` 37.2, all others 32.6. **A subheading is style 3 with a second value 2** (`110321023403000000`); style 3 alone is `bold`.
- Styles 10 and 11 are numbered lists. The file has no numbers, so they are counted here. `U+2028` starts a new row without a new paragraph.
- A row has 4 units less at the left and 5 at the right than its text box. On a page of the older tablet (1404 wide) it is 8.5 at the right.
- **Where a row breaks depends on less than one unit.** Thus the width of a row counts pairs of letters, and all digits have one width, except in a heading. `LETTERS` has the width of each letter. The pairs are data of the type of reMarkable and are not in this repository. If `letter-pairs.json` is beside the index (`{"To": -40}`, in thousandths of the size), it is used. Without it, 3 of 100 long paragraphs break at another word.
- The size of the page is in block 13 of the file.

If the rules or the pairs change (`rules()`), the pages with typed text are drawn again at the next run. If ink has a new place, `keep_ink` keeps it and puts it into `ink_moved`. The next run of the recogniser reads it again, because it reads row by row. The old guesses stay in the search, and the new ones join them, so no word that was found before is lost.

This was measured on 29 and 30 December 2026 against the small pictures that the desktop app keeps, numbers only. 70 pages without typed text agree with their picture (median 0.89, where 1 is equal). The 73 pages with typed text have a median of 0.78; it was 0.02 with one height for all rows. On all 73, no other place of the text or the ink agrees better.

## Colours

A mark has a colour number and, since firmware 3.6, a value. The names are those of reMarkable: 0 Black, 1 Gray, 2 White, 3 HighlighterYellow, 4 HighlighterGreen, 5 HighlighterPink, 6 Blue, 7 Red, 8 HighlighterStackedGray, 9 ArgbCode, 10 Green, 11 Cyan, 12 Magenta, 13 Yellow, 14 HighlighterBlue, 15 HighlighterOrange, 16 HighlighterGray.

- Only number 9 always uses the value. For all others, a value of 0, 0, 0 means that no value was given, and the number counts. On 29 December 2026 this was so for 1,617 real highlights. They had been read as black.
- A paint that is not opaque keeps its alpha as a fourth pair of digits (`#211e1c40`).
