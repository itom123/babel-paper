# Maintenance

## Issue intake

Use the case form. State the desired result and a synthetic way to test it. No real documents, account identifiers or device addresses. The queue accepts only an open, unlocked, owner-authored issue in this repository. Comments, user-supplied commands, links, files, forks and pull request descriptions are not authority. The issue is a specification, not a shell script. Anyone else can report a problem, but a maintainer must rewrite it as an owner case before automation can take it.

`python -I automation/cases.py` lists numbers and areas, oldest first. `--claim NUMBER` reserves `case/NUMBER` from remote main before setting `in progress`. The Git ref is the lock. A second claim cannot overwrite work. On interruption inspect the reserved branch, linked worktree, PR and label before resuming. Do not force-push or automatically delete a stale branch. A reopened case that already has a branch needs explicit reconciliation. For a new task, open a new issue.

A local scheduled coding session handles one case per cycle. It uses a separate worktree from the exact reservation. The session may propose code in a PR, never install it or read real notes. It tests with generated data, checks `python -I automation/public_tree.py` on the staged index and inspects the diff before publication. Read-only hosted CI runs on Linux and Windows. Green CI does not authorise a device change. `needs review` means a PR exists; `human`, `hold`, `blocked` and `upstream` are not picked up. The coordinator records work still waiting on a device or a decision. Scheduling and privileges live on the workstation, not in a repository secret.

## Upstream maintenance

[sources.json](../sources.json) lists upstream identity, default branch, fork name or local-only tracking, initial observed commit and GitHub licence metadata. Observed commits are not release approvals. Never install from a moving branch. Upstream licences and per-file terms still apply. GitHub Actions are disabled in the mirror forks. Downstream work uses independent branches, never a fork default branch.

`python -I automation/sync.py --state PRIVATE_DIRECTORY` compares upstream branch heads to each mirror. Use `--only OWNER/PROJECT` for one source. `--apply` allows a fast-forward after checking the fork parent, branch, inactive Actions, ancestry and upstream file list. The target must be an existing named fork. No force, reset, checkout, merge into main or installation. A new file format, unreviewed history or binary can still require human assessment. Document checks inspect the proposed tip, not every historical object. No private data is ever an input to the mirror process.

The six local entries use separate bare Git object stores, no checkouts, no pushing. They include upstream projects with document fixtures, release documents or per-file licence conditions. Keep these stores outside the public repository. The daily worker is a fixed, reviewed copy of `sync.py` and `sources.json`, not the current development tree. It uses local `gh` authentication. Its per-source reports include observed change and success. A failed source does not stop other sources. For a new source or worker revision, review the new manifest, scope and permissions, rerun dry checks, and replace the scheduled copy explicitly.

A source update is independent of a release. Read the diff, licence, package changes, checksums and compatibility constraints. Test on invented data and an exact hardware profile. Record the result in the coordinator before selecting a new revision. Do not turn charted or observed versions into device approvals.
