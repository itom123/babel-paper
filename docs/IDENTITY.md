# Content identity

`bridge/identity.py` compares the PDF and EPUB originals of a reMarkable snapshot with the files of the owner in the Library of Babel. It compares checksums (SHA-256), never titles. A private ledger keeps the checksums, so each file is read one time.

It needs Python 3.13 or later and no other package.

## Rules

1. The snapshot and the library are only read. The ledger is the only file that is written.
2. Only identical bytes are a match. A document on the tablet and a book in the library keep their own ids, also if they have the same bytes.
3. The PDF that the tablet makes from an EPUB is never opened and never matched.
4. Only books of the bootstrap owner count.
5. The command prints counts only. The ledger holds document ids and checksums, but no titles, paths or text.

## Use

```
python -m bridge.identity --snapshot <snapshot folder> --database <folder>\user-library.sqlite3 --ledger <private folder>\identity.sqlite3
```

`--full` reads all originals again.

Put the ledger beside the notes index and name it `identity.sqlite3`. Use one ledger for one tablet. These places are refused: a Git checkout, the snapshot, the folder of the library database, and a network drive. The library database can be in a Git checkout.

If the audit is refused, the command prints the reason and stops with code 1. The reason has no path and no id.

## What an original is

The field `fileType` in the `.content` file decides.

| `fileType` | Files | Kind | What is read |
|---|---|---|---|
| `pdf` | `.pdf` | `pdf` | The PDF |
| `epub` | `.epub`, usually also `.pdf` | `epub` | The EPUB. The PDF comes from the tablet. |
| `notebook` or empty | No `.pdf` and no `.epub` | `notebook` | Nothing |
| All other cases | | `unclear` | Nothing |

Documents in the trash of the tablet are counted and not read.

## Verdicts

| Verdict | Meaning | Transfer |
|---|---|---|
| `identical` | A book of the owner has these bytes now. | No |
| `edition` | The library had these bytes and replaced them later, for example with cut pages or a text layer. | No |
| `divergent` | The library ties this document to a book with other bytes, or the original of this document was replaced. A person must decide. | No |
| `handled` | The intake of the library has a record of this document, or of another document with the same bytes, or the book is in the trash of the library. | No |
| `absent` | The library knows neither the bytes nor the document. | Yes |
| `unsettled` | There is no answer yet. The next audit tries again. | No |
| `no_original` | It is a notebook. | No |

`unsettled` has one of these reasons:

| Reason | Meaning |
|---|---|
| `unclear` | The files do not agree with `fileType`, or the `.content` file cannot be read. |
| `missing` | The original is not in the snapshot. |
| `arriving` | The file changed less than 5 seconds ago. |
| `changed` | A file of the document changed during the read. |
| `unreadable` | The file cannot be opened. |
| `unfinished` | The PDF has no end mark, or the EPUB is not a complete archive. |

## When a file is read

- The ledger knows a file by its document, type, size and time. If all four are the same, the file is not opened. A copy of the snapshot that keeps the times needs no new read.
- One file is read at a time, in blocks of 1 MiB.
- Each checksum is stored immediately. A stopped audit continues where it was.
- The size, time and file number must be the same before and after the read. If not, nothing is stored.
- Only `--full` finds bytes that changed without a new size or time. The ledger then has two checksums for the same state. It does not trust that state again and reads the file in each audit.

## The library

- **The owner** is the account in the first `user.bootstrap_admin` record of the audit log. The library uses the same rule. The account must be active, an admin, have access to the library, and be older than the record. You cannot select another account. The ledger belongs to this owner and is refused for another library.
- **The columns** in `READABLE` are the only ones that can be read. SQLite refuses all others, for example titles, file names, email addresses and password hashes.
- **No file appears beside the database.** SQLite makes two files there if it opens a closed database in the usual read-only mode. The audit opens a closed database as a fixed file, and reads again if it changed.

## Transfers

```python
from bridge.identity import audit

found = audit(snapshot, database, ledger)
found.counts
found.identities
found.transfers()
```

- `transfers()` gives `{sha256: (document ids)}` for all `absent` documents. Transfer each key one time. Its documents stay separate.
- `identities` has one entry for each document: `document_id`, `kind`, `verdict`, `sha256`, `size`, `item_ids`, `reason`. It is private: do not log it.
- The ledger keeps no list of transfers. Each audit asks the library. After an interrupted transfer the file is still `absent`, so you can try again. After a complete transfer it is `identical`.
- Do an audit immediately before a transfer. Calculate the checksum again while you copy, and compare it with the key.
- Expected errors raise `Refused`.

## Links from a note to a page

```python
from bridge.identity import Ledger, exact_pdf_link

with Ledger(ledger) as held:
    exact_pdf_link(library_connection, held, member_id, hit.document_id, hit.source_page)
```

The answer is `{'itemIds': [...], 'page': number}` or `None`. There is a link only if all of these are true at that moment:

- `member_id` is the bootstrap owner. Another admin gets no link.
- The document is a PDF, and the ledger has seen only one complete original for it.
- A book of the owner has the same bytes.
- `source_page` is a number from 1, and not more than the page count, if the library knows it.

Use `hit.source_page`, not `hit.number`: `number` also counts inserted pages. `page` is the page in the PDF, not a printed page number. `itemIds` has more than one id if the owner has the file more than one time.

Pages of an EPUB never give a link. The tablet sets the text of an EPUB again, so its page numbers are only correct on the tablet.

## Read the ledger with SQL

A program that does not import this module can read the two views. They stay the same for version 1. The tables can change with a new version.

- Open the ledger with `mode=ro` on its own connection. Do not attach it to the connection of the library.
- `PRAGMA application_id` is 1112557873 and `PRAGMA user_version` is 1. If not, do not read the file.
- During an audit the ledger can be locked for a moment.

**`pdfs`** is for exact page links. It has one row for each document that has a complete PDF original in the latest audit. `owner` is the account id as text. A document that was replaced, went away, or went to the trash has no row. A replaced document never gets a row again, because a stored page number can come from the old file.

```sql
SELECT sha256 FROM pdfs WHERE document=? AND owner=?
```

**`known_files`** has the checksums of all PDF and EPUB originals that were read.

```sql
SELECT sha256 FROM known_files WHERE document=? AND kind=? AND size=? AND changed_ns=?
```

`listed` has the checksums that the tablet itself reported, for documents that are not in the snapshot. Each audit replaces the whole list, so a wrong row does not stay. It never changes a file that this computer has read.

`changed_ns` is `st_mtime_ns`. Do not calculate it from `st_mtime`. `checked_at` is the time when an audit read these bytes.

```sql
CREATE TABLE facts(name TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE originals(document TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('pdf','epub')), size INTEGER NOT NULL CHECK(size >= 0), changed_ns INTEGER NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256) = 64), is_whole INTEGER NOT NULL CHECK(is_whole IN (0,1)), read_at TEXT NOT NULL, PRIMARY KEY(document, kind, size, changed_ns, sha256)) WITHOUT ROWID;
CREATE TABLE latest(document TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, changed_ns INTEGER NOT NULL) WITHOUT ROWID;
CREATE VIEW known_files AS SELECT document, kind, size, changed_ns, min(sha256) AS sha256, min(is_whole) AS is_whole, min(read_at) AS checked_at FROM originals GROUP BY document, kind, size, changed_ns HAVING count(*) = 1;
CREATE TABLE listed(document TEXT PRIMARY KEY, kind TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL CHECK(length(sha256) = 64), read_at TEXT NOT NULL) WITHOUT ROWID;
CREATE VIEW pdfs AS SELECT k.document, f.value AS owner, k.sha256, k.size, k.checked_at FROM latest l JOIN known_files k ON k.document = l.document AND k.kind = l.kind AND k.size = l.size AND k.changed_ns = l.changed_ns JOIN facts f ON f.name = 'account' WHERE k.kind = 'pdf' AND k.is_whole = 1 AND NOT EXISTS (SELECT 1 FROM originals o WHERE o.document = k.document AND o.is_whole = 1 AND o.sha256 <> k.sha256) UNION ALL SELECT t.document, f.value, t.sha256, t.size, t.read_at FROM listed t JOIN facts f ON f.name = 'account' WHERE t.kind = 'pdf' AND NOT EXISTS (SELECT 1 FROM latest l WHERE l.document = t.document) AND NOT EXISTS (SELECT 1 FROM originals o WHERE o.document = t.document AND o.is_whole = 1 AND o.sha256 <> t.sha256);
```

## Checksums for a recovery

`Ledger(path).known(file)` gives the checksum of an original, or `None`.

- `None` means: read this file yourself. It never means that you can skip the file. You get it for the PDF that the tablet makes from an EPUB, for the trash, and for each file that is new or changed.
- The answer comes from the ledger. It does not prove that a second copy is intact, because a damaged copy can have the same size and time. Read a copy to check it.
- Do not add checksums from another list. Without the size and time of the file, they do not show which state they belong to. Use such a list only to compare.

## Tests

```
python -B -m unittest discover -s tests -p "test_identity*.py"
```

The tests make their own tablet, books and library in the temporary folder. To use the real `schema.sql`, name a checkout of the Library of Babel. The tests only read this one file there.

```
BABEL_CHECKOUT=<folder> python -B -m unittest discover -s tests -p "test_identity*.py"
```

## Limits

- It was not tried on a real snapshot or on the real library yet.
- A public book of another member that the owner keeps is not a match. The intake of the library recognises such a file itself.
- If the owner deletes a book permanently and the intake has no record of it, the file is `absent` again.
- The ledger is not encrypted. Windows protects the file.
