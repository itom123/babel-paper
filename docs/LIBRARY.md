# The library

This part gives KOReader the books of one vault in the Library of Babel. It is an [OPDS 1.2](https://specs.opds.io/opds-1.2) catalogue. It can only read.

It is off until you switch it on, and it answers on the same computer only.

## Start it

You need Python 3.14, the version of the tests. No other package is necessary.

1. Make the settings. Do this on the computer that has the Library of Babel.

   ```
   python -m library setup --owner <account> --database <folder>/user-library.sqlite3 --reading-room <folder>
   ```

   `--owner` is the name of the account whose vault you want to read. There is no default. If you leave out `--reading-room`, the books of the Reading Room are not in the catalogue. If the folder `vault` is not next to the database, add `--vault <folder>`.

   The command asks two times for a new password, and does not show it. Use 12 letters, digits and signs or more, without spaces. `%` is not permitted, because KOReader changes it. Do not use the password of the account.

2. Open the settings file and set `"enabled"` to `true`. The option `--enable` does this for you.

3. Start the catalogue.

   ```
   python -m library serve
   ```

4. In KOReader, open **OPDS catalog**, select **Add catalog**, and type:

   | Field | Value |
   | --- | --- |
   | Catalog URL | `http://127.0.0.1:8760/opds` |
   | Username | The name of the account |
   | Password | The password from step 1 |

The settings are in `.babel-paper` in your user folder. `--config` selects another file. Keep it in a folder that only you can open, and not in this repository.

**To get a new password,** do step 1 again. The old password stops when you start the catalogue again. Do this if you lose the device, because KOReader stores the password as plain text.

## A reader on another device

The catalogue does not answer other devices, and there is no setting for this. Use an SSH tunnel from the computer to the device. Both ends stay local, and the connection is encrypted:

```
ssh -N -R 127.0.0.1:8760:127.0.0.1:8760 <device>
```

KOReader then uses the same address as in step 4.

## What it shows

The catalogue has the vault of the owner, as the Library of Babel shows it:

| Book | In the catalogue |
| --- | --- |
| Own book, private or public | Yes |
| Public book of another member that the owner keeps | Yes, with the title and authors that the owner gave it |
| Other public book | No |
| Private book of another member | No, also if the owner is an administrator |
| Book in the trash | No |
| The same file two times | One time |
| File that is not EPUB, PDF, MOBI, AZW3, FB2, DjVu or TXT | No |

| Address | Content |
| --- | --- |
| `/opds` | The start |
| `/opds/recent` | All books, the newest first |
| `/opds/titles` | All books by title |
| `/opds/authors`, `/opds/author?name=` | All authors, and the books of one author |
| `/opds/search?q=`, `/opds/search.xml` | The search, and its OpenSearch description |
| `/opds/books/<id>.<type>` | The file |

A page has 50 entries. KOReader gets the next page by itself.

**To get new books automatically,** add `/opds/recent` as a second catalogue in KOReader and select **Sync catalog**.

## Search

The search looks in title, subtitle, authors, publisher, journal, ISBN, year, subjects, keywords and the name of the file. It does not look in descriptions or in the text of a book.

- **Chinese, Japanese and Korean words are found at any place in a name,** also if they have only one character. These languages do not put spaces between all words. The full-text index of the Library of Babel sees such a name as one word, so this search does not use it.
- Other words are found at the start of a word. From four letters, they are found at any place.
- Each word must be found. The words can be in different details.
- Full width and half width, accents, capital letters, punctuation and invisible characters make no difference. `ガ` and `カ`, or `한` and `하`, stay different letters.
- The best title comes first.

## Safety

- **Off by default.** `serve` stops if `"enabled"` is not exactly `true`. An unknown setting is an error.
- **Local only.** The address `127.0.0.1` is fixed in the code. On Windows, no other program can share the port.
- **The password is in no file and no log.** You type it, and `setup` stops if the terminal cannot hide it. The settings have only a verifier: a slow sum with salt (`scrypt`, 32 MiB). It cannot be used to sign in. The server calculates it one time for the correct password and then keeps a mark in memory. A wrong password always costs the full time, and only one is calculated at a time.
- **Access is checked for each request,** also for each file. The account must be active and must have access to the library (`account_scope` or `product_access`). If the access ends, the catalogue closes at once.
- **Notes stay private.** The database connection is read-only. It can read only the columns in `READABLE` in `library/vault.py`. SQLite refuses all others: places, notes, marks, email addresses and password hashes. The catalogue takes no data from KOReader, so notes from the device do not go to the library.
- **Files** come only from the two folders in the settings. Links and paths that lead out of them are refused.
- **The log** has the method, the kind of page, the status and the time. It has no address, search word, book, name or password. An error has only its type and its place in the code.

## Parts

| File | Task |
| --- | --- |
| `library/__main__.py` | The commands `setup` and `serve` |
| `library/settings.py` | Reads, checks and writes the settings |
| `library/vault.py` | Reads the vault from the database, and finds the files |
| `library/search.py` | Compares words |
| `library/feeds.py` | Makes the OPDS and OpenSearch documents |
| `library/server.py` | Password, addresses, files and log |

## Tests

```
python -m unittest discover -s tests -p "test_library*.py"
```

All books, members and passwords in the tests are made up.

To compare with the Library of Babel itself, name a checkout of it. Use a Python that has its packages.

```
BABEL_CHECKOUT=<folder> python -m unittest discover -s tests -p "test_library*.py"
```

The tests then use its real `schema.sql`. `test_library_contract.py` also starts its real server with a made-up library in a temporary folder, and compares the books, the files and the access. It does not write to the checkout. Run it after each change of the vault, the accounts or the schema there.

## What KOReader expects

These facts are from the source code of KOReader, December 2026.

- It takes the type of a file from the end of its address. Thus each address ends with the type and has no query.
- It does not know the ending `azw3`. It accepts such a book only with the type `application/vnd.amazon.mobi8-ebook`. The type in the database of the Library of Babel is a different one, so `TYPES` in `library/vault.py` decides.
- It sends the `ETag` of a page again. If nothing changed, the answer is `304` without content.
- With **Use server filenames**, it decodes `%` characters in `filename`. Thus Chinese names arrive correctly.
- It shows its menu for the search only if the page has a search link. Thus each page has one, also a page without results.

## Limits

- It was not tried on a device yet. The OPDS code of KOReader read all pages and files in a test on a computer.
- There are no covers. The Library of Babel stores them as WebP, and OPDS 1.2 permits only GIF, JPEG and PNG.
- Simplified and traditional characters are different: `图书` does not find `圖書`.
- Chinese titles are in the order of their character codes, not of their pinyin or strokes.
- Each catalogue has one owner.
- It does not start with the computer.
- A download that breaks off starts again from the beginning.
