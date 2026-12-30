# From the tablet to the library

New books and notes can come over three ways. They all end in the same place, so none of them can add something twice.

| Way | When | What it does |
| --- | --- | --- |
| Windows app | When the owner opens the app | The app fills its own folder. We only read it |
| USB | Every 15 minutes while the cable is in | `bridge.collect` and `bridge.originals` read the tablet |
| Wi-Fi | One minute after the last change, if there is a network | `send-changes.sh` sends changes to the library over `https` |

## Rules

1. **The folder of the Windows app is never written.** No file, no time, no name.
2. **A document has one id on all ways.** The library keeps one row for each id.
3. **The Windows app comes first.** A book that is in its folder is not brought over another way. If it arrives there later, nothing is added.
4. **The SHA-256 decides if a book is new.** The library also knows earlier editions, cut files and books that the owner removed.
5. **A newer page wins, on each way.** `lastModified` decides. An older copy never replaces a newer one.
6. **Only originals are books.** For an EPUB this is the EPUB, never the PDF that the tablet makes from it.
7. **Nothing is deleted on the other side.** Only our own waiting folders are cleaned, after the library has decided about the book.
8. **The library remembers.** A book that goes to the trash of the tablet, or disappears from it, stays in the library with all its notes, and the notes stay in the reader and in the search. If the same file comes back as a new document, it finds them again. The same is true for a notebook since 30 December 2026. `keep` in `notes/scan.py` names the kinds that stay, and `is_kept` in `bridge/identity.py` does the same for the files. Tested on a private copy of the real data: all 446 books with notes were deleted, and all 4,973 pages stayed.
9. **What the library cannot identify goes to a room of its own.** `bridge/room.py` copies each file that the intake left out to the folder `0 New, not judged yet` of the room, with its reason, one time. The room is a normal folder outside the library: nothing in it is in the database, in the search or on the page. A file that the owner deletes there does not come back.

## Notebooks that are deleted

A notebook in the bin of the tablet says so in its own description, and this comes over each way. If the bin was emptied before anything was sent, only the list of documents shows that the notebook is gone:

- Over USB the list is always complete.
- Over Wi-Fi `send-changes.sh` sends the list when it changes (`documents.txt`). A list counts only for descriptions that are older than it.

The copy in the mirror then gets `deleted`, and nothing is erased. Books of the library are never touched. The same is true for a PDF or an EPUB that is no book of the library (`in_library` in `bridge/routes.py`): one without a record, one that was left out, and one that the owner deleted in the library.

To be safe, a list takes nothing away if it knows none of our documents (a tablet that was reset). If more than half would go at once, and more than three, they wait in `absent.json`, and go if they are still absent 12 hours later. The bin works at once.

## Pictures on a page

A picture lies in `<document>/<page>/`. Its name belongs to one picture and never changes. Thus a picture that is missing comes from any of the three ways, also if the page itself is known already. It goes to the recovery store too, and it stays when the tablet removes it. Over Wi-Fi this needs the `send-changes.sh` of 30 December 2026 on the tablet.

## What it costs the battery

Measured on a Paper Pro on 29 and 30 December 2026 (`current_now` of the fuel gauge, and the battery level that the kernel writes at each sleep):

- Asleep, the tablet uses 0.39% in an hour. Nothing of ours runs or wakes it: in 11 hours of one night there was no run.
- Awake and at rest it uses 97 to 103 mA. While our script looks for changes without a pause, it uses 115 mA. One look takes about one second of the processor.
- In 16 hours our scripts used 30 seconds of the processor, the interface of the tablet 166.
- The list of originals took 6 seconds each time, because it read each description. It asks only about new files now and takes 1.2 seconds, with the same result for 1,664 books.

## What comes over Wi-Fi is checked again

A sending key could be stolen. Thus a document that changed over Wi-Fi is marked, and the next USB connection compares it with the tablet. The tablet wins, also in the search index. One thing stays open: a document that never was on the tablet stays in the private index until the owner cancels the key and removes it.

## Parts

| Part | Task |
| --- | --- |
| `bridge/routes.py` | Joins the three ways |
| `bridge/room.py` | The room for files that the library left out |
| `bridge/originals.py` | The list of original files, and the books that are really new |
| `notes/layers.py` | Drawable pages of annotated PDFs for the reader of the library, the tied notes of EPUBs, and the pages of notebooks |
| `notes/tied.py` | [Ties the notes in an EPUB to their words](NOTES.md#notes-in-an-epub) |
| `reader/originals.sh` | On the tablet: the SHA-256 of each original, made one time |
| `reader/send-changes.sh` | On the tablet: sends changed notes, then new originals that the library asks for |
| `reader/send-when-still.sh` | On the tablet: waits until nobody writes, then sends one time |
| `reader/send-start.sh` | On the tablet: starts the sender until the next restart |

## The sender on the tablet

It needs `/home/root/babel-library/connection.json` with `address` and `send`, a key that can only send. It also needs the file `sent`, the list of notes that the library already has. Without them it does nothing.

- The `wget` of the tablet ends a file at the first zero byte. Thus each body goes as Base64 text, and the SHA-256 is that of the real file.
- It only reads the documents. It sends a document when nobody changed it for one minute.
- **An EPUB with new ink also sends the pages that the tablet made from it,** one time for each version and 128 MiB at most. They go to a folder of their own (`renderings`), which no intake reads. `notes/tied.py` needs them to find the words beside the ink.
- If the library does not answer, it tries again after 15 minutes while something waits.
- **It does not look by the clock.** `babel-send.path` asks the system to wake it when a document is saved or a network comes. Between these moments it uses no power. A timer looks after a start and each six hours, for changes that could not go. Measured on 29 December 2026: one look with nothing new took 0.8 seconds of one processor core and used no network.
- The description of a document goes last, so an unfinished document is never used.
- **It starts by itself** if the owner wants this. `send-install.sh install` adds four files and three links to `/usr/lib/systemd/system`, changes no file that is there, and closes the system partition again. The first send is three minutes after a start of the tablet. `send-install.sh remove` takes all of it away. An update of the tablet also removes it. Without it, the computer starts the sender when the cable is in.
