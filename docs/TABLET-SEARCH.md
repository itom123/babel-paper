# Library of Babel in the tablet search

`reader/library-search.qmd` adds one section to the search of the tablet. It shows the books of the owner. The results of the tablet stay as they are.

`library.tablet.make` writes the catalogue for it: title, authors, year, search words, and the tablet documents with exactly the same file. The catalogue has no file names, checksums, descriptions or notes. Keep it in `/home/root/babel-library/catalogue.json`, readable only by root.

State on 29 December 2026: version 1 loads on 3.29.1.0 without a warning. A person has not yet checked the search on the screen.

## Connection to one account

`/home/root/babel-library/connection.json` has the `https` address of the library and the key of this tablet. Only root can read it. Bring it over USB. The key is for one account and can only read its books. The library can cancel it.

Each time the search opens, the tablet shows its own copy first and then asks for a newer list. Without a network, or with a cancelled key, the copy stays. An empty answer never replaces the copy.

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
3. New notes from the tablet without the Windows app, with a read-only copy.
4. Get a book from a search result.
5. Notes, and later the text of books, in the search on the tablet.

## Planned: converted EPUB files of the tablet

The tablet makes its own PDF from each EPUB. Its pages are not the pages of the book in the library. Notes and highlights in an EPUB belong to this PDF. The search must find them, but the PDF is not a book.

**Principle:** the library keeps a *tablet copy* as its own kind of entry. It is never an item in the vault.

| Question | Decision |
| --- | --- |
| What identifies it? | The document on the tablet, together with the SHA-256 of its EPUB |
| Where is the PDF? | Only in the private store of the notes. Never in the vault, a feed, a download or a public page |
| How does it belong to a book? | By the exact SHA-256 of the EPUB. Without a match it stands alone. A title is only a suggestion that the owner confirms |
| Which page number is shown? | "Tablet page 12". Never a page of the book |
| What if the text size changes? | The tablet makes a new PDF. The old notes stay with the version in which they were written |
| Who sees it? | Only the owner |

Order of work, later:

1. Decide the kind of a document from the `fileType` in its `.content` file, not from the files that are there. An EPUB whose PDF arrives first must wait. Test: a converted PDF never becomes a book.
2. Give the search its own group for tablet copies, with the name of the book and the tablet page.
3. Show the page from the private PDF, with the handwriting on it.
4. Find the place in the EPUB from the highlighted text. If the text occurs more than one time, show no place.
5. Put this group into the search of the library and of the tablet.

It is complete when a word that was highlighted or written in an EPUB is found in both searches, opens the correct tablet page, and the vault has no more entries than before.
