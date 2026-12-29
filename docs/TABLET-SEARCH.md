# Library of Babel in the tablet search

`reader/library-search.qmd` puts the books of the owner into the list of results of the tablet. They come after the results of the tablet, in the same rows (`ContentListItem`), and scroll with them. Nothing lies over the page. They have a heading of their own. A chip beside the number of matches says how many there are, also when the keyboard covers the list. A tap on it shows only the books of the library, and a second tap shows all. The number of matches counts both. A book that the tablet already shows by its name is not shown again. A book that is not on the tablet has a sign at the right end of its title. The signs are `library.svg`, `cloud.svg`, `pdf.svg`, `epub.svg` and `ink.svg` in `/home/root/babel-library/`, drawings of the owner's choice that are not in this repository. `pdf.svg`, `epub.svg` and `ink.svg` (97 × 130) fill the frame of a book, and the frame has the size and the hairline of the tablet. `cloud.svg` and `library.svg` have the box (48 × 48) of the tablet's own icons. All lines are 3 pixels with hard corners, as in those icons. There are no covers and no colours, because each book must look the same. The page corner that the tablet draws on its own PDFs is off in these rows, because it covers the picture. Without these files the tablet shows its own signs. The filters PDFs, Ebooks and Handwriting and the sorting by name operate on both.

`library.tablet.make` writes the catalogue for it: title, authors, year, search words, and the tablet documents with exactly the same file. The catalogue has no file names, checksums, descriptions or notes. Keep it in `/home/root/babel-library/catalogue.json`, readable only by root.

State on 29 December 2026: the section loads on 3.29.1.0 and shows the books of the account. A book arrives in some seconds. A person has not yet checked the handwriting results on the screen.

## Get a book

A book with this sign is not on the tablet. A tap gets it. `fetch-book.sh` does the work: the search writes the number of the book in the file `wanted`, and a systemd unit starts the script.

1. The script asks the library for the SHA-256 of the file.
2. If a document with the same file is on the tablet, the search opens that document. There is no download.
3. If not, the script gets the file over `https`, compares the SHA-256, and gives it to the interface program through `librarian`. The book goes to the folder "Library of Babel".

Install `fetch-start.sh` in `xovi/scripts/post-start` and `fetch-stop.sh` in `xovi/scripts/pre-stock`. 

## After a restart of the tablet

The search comes back by itself. `babel-search.service` runs `search-start.sh boot` at the moment when the encrypted storage opens (`xochitl-home-ready.target`), about five seconds after the start. The interface has not opened a document yet.

- It uses the normal start of XOVI, with one difference: the interface is not closed, it is started anew. A close made the tablet restart one time in nine stops.
- **It cannot hold the tablet in a loop.** Each start is counted in `search.tries`, and 90 seconds of normal work clear the count. After three starts that did not last, the tablet stays plain for one start.
- The start of XOVI looks at the model and the firmware first. On another firmware nothing changes.
- `send-install.sh install` puts the unit in its place, and `remove` takes it away. An update of the tablet also removes it.
- Tested on 29 December 2026 with real restarts: the search and the sender were back 15 seconds after the start.

## Handwriting

The search of the tablet finds handwriting in Latin letters. `library.tablet.handwriting` adds the Chinese, Japanese and Korean handwriting that the computer read. It writes `handwriting.json`: the document, its title, the page and the words. It has only pages of the owner, and only the version that is on the tablet now. The results show "Possible handwriting" and open the document at the page.

## Connection to one account

`/home/root/babel-library/connection.json` has the `https` address of the library and the key of this tablet. Only root can read it. Bring it over USB. The key is for one account and can only read its books. The library can cancel it.

Each time the search opens, the tablet shows its own copies first and then asks for newer ones: the books (`/tablet/catalogue`) and the handwriting (`/tablet/handwriting`). Neither needs the cable. Without a network, or with a cancelled key, the copy stays. An empty answer never replaces the copy.

## Rules for each later step

1. **One file is one book.** The SHA-256 of the original file decides. A title never links two files.
2. **A book that the Library sends keeps its bytes.** When it returns from the tablet, the intake finds the same SHA-256 and adds nothing.
3. **Nothing is deleted on the other side.** A book that is absent on the tablet stays in the Library. An empty or reset tablet is not a reason to remove a note, a link or a book.
4. **Notes are private.** Only the owner finds them in the Library, until the owner shares one page.
5. **An EPUB has no common page numbers.** Only a PDF with the same file opens at the same page.
6. **Handwriting results are possible matches** until a person confirms them.
7. **The Library stays closed to the network.** A download needs an encrypted connection and a key for this tablet that can only read the books of the owner and that the owner can cancel.

## Order of work

1. Titles and authors on the tablet, without a network.
2. Notes in the main search of the Library, also possible handwriting.
3. New notes from the tablet without the Windows app, with a read-only copy: `bridge.collect`.
4. Get a book from a search result.
5. Notes, and later the text of books, in the search on the tablet.
6. New books and notes [over all ways](ROUTES.md), and the notes as a layer in the reader of the library.

## Planned: a separate index for converted EPUB files

The tablet makes its own PDF from each EPUB, and makes it again when the owner changes the text size. It is a different way to read, with its own pages. The owner wants to find the research notes in it, for a long time. It must not touch the EPUBs of the library.

**Principle:** this is an index of notes, not a collection of files. It is a system of its own, for the owner only.

| Question | Decision |
| --- | --- |
| What does it keep? | The words of the notes: highlights, typed text and possible handwriting, with the date and the text around them |
| Does it keep the PDF? | No. The PDF changes too often. Only a picture of a page with notes, if the owner wants it |
| What identifies a note? | The document on the tablet and the note itself. Not the page number and not the checksum of the PDF |
| What if the tablet makes the PDF again? | The note stays one note. Its page is updated. The version in which it was written is kept |
| How does it meet the library? | A result can name the EPUB with exactly the same file. It changes nothing in that book: no page, no layout, no reading position |
| Who sees it? | Only the owner. It has no share button |

**The intake of books does not change.** It takes the original EPUB of the tablet first and always. The converted PDF is never a book, also if it arrives first or alone.

Order of work, later:

1. Give each note a name that survives a new PDF. Test with made-up documents in three text sizes.
2. Join the notes of all versions into one list without repeats.
3. Show them as their own group, "Reading notes", in the search of the library, and then of the tablet.
4. Open the document on the tablet at the current page of the note.
5. Optional: find the sentence in the EPUB of the library, and only show it if there is exactly one place.

It is complete when a note is found one time after three changes of the text size, and the vault and all EPUB pages are the same as before.
