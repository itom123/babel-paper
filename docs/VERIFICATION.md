# Host verification

## 28 December 2026

The first integration is a development build, not an approved device release.

| Area | Evidence | Still open |
|---|---|---|
| Upstreams | All configured workers completed a daily run. Forks are read-only sources for builds. | Review new revisions before promotion. |
| Issue intake | A real owner issue was claimed once and disappeared from the pending list. | First unattended case through review. |
| Native ink | Windows Ink received synthetic v5 and v6 strokes. Three regional engines recognised an invented character. | Quality on multilingual pages; Traditional Chinese recognition pack. |
| CJK | Verified Noto Serif CJK OTC files against official Git objects. 400 and 700 passed for five regional families. Host rendering only. | Physical screen, full books, vertical layout and variation selectors. |
| Catalogue | Local read-only OPDS, synthetic Library contract tests and KOReader feed checks. | Tablet transport and permission revocation on a real device. |
| Device | Offline recipes exercised for 3.29.0.153 and 3.29.1.0 with SHA-512 checks. Model and firmware refusals exercised. | All hardware and cloud tests, including stock boot. |
| Index | Local owner search and repeat scanning verified. No content is published by these checks. | Held pages, language review and separately authorised production integration. |

## Review-only ink

`ink.candidates.build(index, owner, limit=5)` uses installed local language packs to search for plausible readings without declaring one to be the transcript. It needs a writable private index. It excludes partial and out-of-date page readings, hides candidates once a transcript exists, records long or failed pages separately and never adds candidates to ordinary search, grants or Markdown exports. Re-run deliberately after review for held or changed engines. The language set is not automatic language identification. Search false positives are expected, especially on drawings and individual symbols.

`bridge.search` returns `possibleInk` separately. This owner-only list identifies matching pages, not raw guesses, and does not affect the count of indexed text hits. The handler must render it separately and label it unverified. A per-revision named-reader grant is not an anonymous public toggle. No public sharing endpoint ships in this build.

The Windows coordinator may run a fixed reviewed copy of the indexer, never a mutable working branch. Use a private local directory outside Git, the snapshot and WebDAV with access limited to the owning account and system. Read the Library owner from an active granted identity, use `scan(..., part=True)` on the Windows cache, and run small candidate batches in a separate non-overlapping task. Do not send logs or paths to CI. Missing files in a partial snapshot must not delete library data. Disable tasks on account changes and verify the selected owner again before resuming.
