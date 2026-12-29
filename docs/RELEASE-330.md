# Full-size Paper Pro · 3.30.0.121

**Qualification: host staging only.** The exact image is distinguished by the application and Qt checksums, not just the displayed version. The original encrypted boot, Xochitl, sync service, document store and cloud endpoint are not modified. An exact build match is not installation approval.

## Evidence, 29 December 2026

- Two independent final builds of the base were byte-identical. The connected tablet computed the same digest from an input stream without writing the archive or executing it. The base comprises XOVI and the Qt resource machinery. See [device checks](DEVICE.md).
- An ephemeral, bound SSH reverse tunnel carried a made-up, password-protected OPDS catalogue. Anonymous requests returned 401. The catalogue, a CJK query and an acquisition succeeded. Both ends agreed on SHA-256. This tests transport, not the KOReader UI. No permanent listener or credentials were installed.
- The patched UI was rehearsed **off-device** against the stock Qt resources with QMLDiff `25681c3cc7addb93fdbb41ceac1f1bdce8b2625d` from the v19 rebuilder. Only temporary local copies were used. Neither the resources nor the resulting modified files belong in Git. No runtime compatibility or device approval follows from this test.

## Offline results

| Result | Modules |
|---|---|
| Applied unchanged | AppLoad v0.6.0 template with its two additional resources, battery percentage, battery correction, default template, Paper Pro page size, EPUB size selector, annotated-page filter, refresh and zoom indicator |
| Applied with local changes | Bounded pages, independent selection scroll, duplicate annotated pages, extract selected pages, contents from selection |
| Blocked | Original floating toolbar and BetterToC. Stock toolbar loading and event bindings changed. Do not substitute the earlier components. |
| New module | [Study](../reader/study.qmd) applied on its own and in the conservative combined rehearsal. It is not included in the staged payload. |

`python -m rehearsal.offline --exe TOOL --root QML --table TABLE --patches INPUTS --scratch EMPTY_DIRECTORY` applies 15 standalone patches from the pinned catalogue. Use only reviewed, local tooling and a private scratch space. This command is separate from `device`, which cannot start any program. Supply each patch as `INPUTS/PACKAGE/FILE` and use a table for the matching firmware. The AppLoad template is embedded in its library and was rehearsed separately. The programme verifies the standalone patch digests before applying the transformations. Never promote a test output to an install directory.

Study is a separate prototype. Hold a slot to remember the active pen in one of three workspaces. Select a saved slot to ask the native view to pick that pen. Mark pages by native page ID for the current session. Switching documents clears the list. No settings, content, custom contents table, network request or reader position are written by Study itself. Stock navigation can still record normal reading activity. It does not implement persistent or cross-document links.

The two scroll alternatives must not be combined. The operations that create documents must remain disabled: successful syntax does not prove the correctness of the new document layout or authorise another copy. The contents-from-selection port still needs BetterToC. Official Vellum bounds still exclude these UI releases on 3.30, including AppLoad. No automatic activation, no changes to the official boot service, no use during an active restore. Keep the original OS and test on throwaway data before accepting any runtime profile.

## Publication identity and private recovery

- [Identity](IDENTITY.md) uses existing owner checksums and tracks replacement history. The authenticated Library adapter can open a PDF only if it still has one exact match. An inserted page has no original page. Never overlay tablet EPUB notes on an independently typeset EPUB. A generated PDF is not a new PDF original.
- `python -m bridge.recovery --snapshot CURRENT --backup PREVIOUS --manifest PRIOR_HASHES --destination PRIVATE_DIRECTORY` accepts the existing SHA-256 manifest, checks independent native files and stores only new content by digest. `--include-books` is for recovery only. The API accepts `ledger=Ledger(...)` for reusing original checksums. Archival preservation of the tablet layout is not permission to catalogue that file. `--full` checks mutable inputs again instead of trusting unchanged metadata. Preserve the previous backup, the new objects and the SQLite map together. Copy them to independent media for protection against drive failure.
- A repeat scan of unchanged files performed no new recovery copies. The recovery check restored and reopened sample native pages without writing to the live snapshot. A restore verifies its output and refuses an existing target. No deletion propagates from a device to the library.
- `ink.batch` processes notebooks and original PDF ink before EPUB ink. Each row is sent once per batch to the available local language engines. Failed work is isolated. Successful language results are not retried. Do not publish unconfirmed candidates or merge their positions into unrelated editions.
