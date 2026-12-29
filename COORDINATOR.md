# Babel Paper · coordinator

**Target:** full-size Paper Pro with stock Connect, original Windows client and one-way Library of Babel intake. **Release state: in use on one tablet with 3.29.1.0, started by hand. No certified tablet builds.** Start at [Issues](https://github.com/itom123/babel-paper/issues/new/choose). [Integration case](https://github.com/itom123/babel-paper/issues/1) · [Source registry](sources.json) · [Worker policy](docs/AUTOMATION.md).

Use one row per outcome. [x] means evidence exists for precisely the named step. [ ] means work or verification remains. A recipe, successful import, upstream badge or passing CI is not a hardware result. Update the evidence and the remaining step in the same change. Put private evidence in the operator log, never in issues.

## 3.29.1.0 · 29 December 2026

This is the version that the project maintains. It is the newest stable version. Do not use the beta.

- [x] Install the official signed image, turn on Developer Mode and pair again over USB.
- [x] Start XOVI by hand with small interface changes: text size, bounded pages, default template, full refresh, zoom value and battery value. KOReader, its launcher and the pen palette are off, because the owner does not need them.
- [x] Pin the checksums of the interface program and Qt Core. A plan for this version stops if they are different.
- [x] Show the books of one library account in the search of the tablet, with a key that can only read. [Search](docs/TABLET-SEARCH.md)
- [x] Get a book from the library over the encrypted connection. Asking again gives the same document, not a second one.
- [x] Collect notes directly from the tablet, read-only. [Notes](docs/NOTES.md)
- [x] Take new original books straight from the tablet over USB, and join this with the folder of the Windows app. [Ways](docs/ROUTES.md)
- [ ] The same over Wi-Fi with a key that can only send. Tested with made-up files; not yet used for a week.
- [ ] A person checks handwriting results in the search of the tablet, and opens one page from there.
- [ ] Record sleep, battery and a day of normal writing with the changes on.
- [ ] A separate index for the notes in converted EPUB files. [Plan](docs/TABLET-SEARCH.md)

## 3.30.0.121 · stopped


See the [compatibility report](docs/RELEASE-330.md) and [checksum ledger](docs/IDENTITY.md). Do not confuse offline application with tablet certification.

- [x] Confirm the full-size model, firmware and both stock binary hashes. Reproduce the staging payload and compare its digest over USB.
- [x] Rehearse the launcher and 15 interface patches. Nine applied without edits, five with local ports. Test the separate Study panel and the conservative group on the host.
- [x] Verify existing recovery objects, restore sampled native pages, measure repeat work and check a synthetic OPDS download through a temporary private USB tunnel.
- [x] Separate EPUB layout, prioritise PDF and notebook ink, and connect exact-match checks to the [Library Notes change](https://github.com/itom123/swarmholler-AA/pull/105).
The beta is no longer a target. These results stay for a later stable 3.30.

## Completed host work

See the [verification record](docs/VERIFICATION.md). The open gates below require a separate decision or more evidence, not another automatic installation.

- [x] Build the offline full-size device planner, dependency checks, three palette profiles and stock-first recovery runbook. [Device](docs/DEVICE.md)
- [x] Verify the two regional font collections, inspect glyph coverage and provide opt-in reading styles and a generated proof. In the Linux KOReader build, across 14 sizes, the Japanese proof went from 19 prohibited line starts to zero. Ruby spacing became even. The English control stayed pixel-identical. [CJK](docs/CJK.md)
- [x] Run the combined host suite with Library dependencies, rmscene and Windows Ink: 339 passed, two conditional checks skipped (no external page fixtures and the missing-parser fallback).
- [x] Test a read-only OPDS bridge and owner-scoped acquisition against synthetic Library data. [OPDS](docs/LIBRARY.md)
- [x] Build the local index, separate candidate search, owner-only book-link adapter and selective Markdown export. Check repeat intake without duplicate reads. [Notes](docs/NOTES.md)
- [x] Register independent scheduled Windows tasks for snapshot intake and private handwriting candidates. Sharing stays off until the owner acts on an individual page.

## Dispatch

| Track | Branch prefix | Dependencies | Gate to clear next |
|---|---|---|---|
| Operations | `ops/` | local GitHub CLI, signed-in desktop | First scheduled issue through reviewed PR |
| Device | `feature/device` | exact build, stock baseline | A single reversible display change |
| Reading | `feature/cjk` | AppLoad and AArch64 reader | Check regional glyphs on the real panel |
| Library | `feature/library` | trusted member identity and private transport | Acquire a synthetic title from KOReader |
| Ink | `feature/ink` | native language packs, page visibility | Validate correction and erasure behaviour |
| Notes | `feature/notes` | stable local snapshots, ink | Verify private indexing and recovery |
| Search | `feature/search` | authenticated library boundary | Negative tests before any client exposure |

Work in separate sibling worktrees. Branch each case from the latest main. Keep the default branches of mirror forks free of local work. Only merge reviewed Babel Paper source and manifests into main. Never merge an upstream repository history into it. The main branch is an integrated source tree, not a deployment channel.

## Operations

- [x] Reserve owner-only cases atomically. Verify that a claimed case disappears from the queue. Reject unrelated identities and public contributions from automatic processing.
- [x] Track 22 sources independently. Verify 16 named GitHub forks with Actions disabled and six external bare mirrors. Validate first scheduled run and isolated status files. The six local entries are not public forks.
- [x] Register a recurring Opus 5.6 desktop case worker. Approval mode, availability and review are separate from assignment.
- [ ] Verify a complete scheduled issue run, failure recovery and review. Audit permissions before expanding autonomy. Code changes require a PR. No automatic device writes or publication rights.
- [ ] Review matching recipe revisions, build reproducibly, record dependencies, hashes, licences, source availability and removal steps. Re-test after every firmware update. Do not automatically promote observed heads. No keys, personal files or generated documents in any branch.

## Device release gates · strictly in order

1. [ ] Confirm model, exact software build, recovery cable and working manufacturer recovery tools. Verify a native offline backup by reopening a copy. A clean library book is not an ink backup. Do not reset a tablet that is already initialised.
2. [ ] Confirm stock boot, sign-in, stable sync, offline edits and bidirectional colour ink on a disposable document in the official Windows client. Confirm normal library intake once, duplicate-free on repeat. Record sleep, battery and pen baselines.
3. [ ] Stage only validated dependencies. On-demand XOVI and Qt resource rebuilder first. Keep encrypted startup and Xochitl service unchanged. Check manual refresh, disable and cold stock restart. An ordinary restart does not turn off Developer Mode.
4. [ ] Verify one reading or writing extension at a time. Check the saved file in a stock client after every writer. Reject a stale hash table, unsupported build, overlapping gesture or unreviewed helper. Restore the last disabled profile on failure.
5. [ ] Test AppLoad, exit, suspend, background activity and return to Connect. Test KOReader only with separate reading copies. Keep reader annotations independent until mapping and conflict tests pass.
6. [ ] Only after the above, evaluate optional triple-press activation, reManager, package management and additional applications. No always-on hook, replacement firmware, second sync engine, brightness overdrive or alternate cloud. The Move has a separate roadmap.

## Reading and writing acceptance

- [ ] Verify quick pen presets for reading (highlight, underline, margin pencil), academic correction (red, blue, green, fine black) and writing (fountain pen, pencil, selection, undo). Test left and right hands, docking, snap, minimise, saved positions, layer controls and conflict-free gestures.
- [ ] Test annotated-page filtering, duplicate annotated pages, create document from selection, precise font sizes, physical boundaries, default template, bounded selection, screen refresh, zoom indicator, battery and page dimensions. Keep conflicting scrolling behaviours in separate profiles.
- [ ] Verify contents from selection, betterToC and cross-document links on disposable copies. Check EPUB reflow drift and cloud round trips. Do not modify live documents to test.
- [ ] Review Simplified and Traditional Chinese regional glyphs, Japanese kana, Korean Hangul and Hanja, mixed Latin, punctuation, ruby, emphasis, footnotes, vertical text, page anchors and font embedding rights. Verify actual rendered pages, not only selectors. Never rewrite the master file.
- [ ] Verify dictionaries, reflow, margins, cropping, page statistics and reading progress. Preserve printed page numbers only when reliable. Verify native mode fallback for unsupported layouts.

## Private research acceptance

- [x] Test native Windows Ink with synthetic v5 strokes for 三 in Chinese, Japanese and Korean recognisers. Not a handwriting accuracy result.
- [ ] Verify current and legacy pages, hidden layers, erasures, highlighters, ambiguous page mappings, stale snapshots, deleted sources, reordered pages and text recognition against a private reference set. Keep uncertain pages out of automatic publication. Add suitable Traditional Chinese recognition or report the missing language pack.
- [ ] Reconcile notebook, document and page IDs with actual library ownership. Never infer access from title, book visibility, device membership or an admin role. Preserve handwritten and typed content separately from the original file.
- [ ] Prove isolated search, counts, snippets, cached results and links across accounts, including logged out, suspended, unapproved and unrelated members. Explicit owner sharing only, one reviewed revision at a time. Revoke on edit and removal. No automatic publication, remote OCR, prompts containing notes, or inclusion in catalogue feeds.
- [ ] Test the local Windows worker on copies before recurring indexing. Recovery, retry and duplicate tests must precede bulk ingestion. Never mirror deletions to the library. Keep private indexes out of the WebDAV folder.
- [ ] Verify local Markdown export to a private Obsidian subfolder. Test WebDAV conflicts, offline clients, repeated exports and preservation of manual edits. Never write WebDAV credentials here. Link to authoritative book metadata and proven page numbers only.
- [ ] Test private OPDS on the tablet over authenticated encrypted transport. Test discovery, CJK search, navigation, authors, collections, acquisition, permission revocation and offline reading. Do not expose the development service directly to a network.
- [ ] Add signed-in Library search and reading links through a separate reviewed Library of Babel change. Leave the current one-way Windows book intake intact. No deployment through this project.

## Optional work after the release gates

- [ ] Evaluate local schedule and reading digest generation with Ephemeris and Goosepaper, without third-party cloud delivery. Keep personal planners out of book intake.
- [ ] Review local templates, presentation and screen sharing, custom research workspace, dictionary and cross-document reference panel. Accept only when there is a clear advantage over stock behaviour.

## Handover rule

Record the case, source revision, synthetic tests, operator-only checks, rollback and next gate. A failed or unknown test stays open. Do not put serials, user identities, note text, credentials, document identifiers, catalogue records, private endpoints or logs in a public report. For recovery use [manufacturer instructions](https://developer.remarkable.com/documentation/recovery-mode). See [Developer Mode](https://developer.remarkable.com/documentation/developer-mode) and [Xochitl and sync](https://developer.remarkable.com/documentation/xochitl).
