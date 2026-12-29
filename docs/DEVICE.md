# Paper Pro bundles

`device/` plans and builds a bundle of interface features for the full-size
reMarkable Paper Pro. It works only on the computer. No command connects to a
tablet, and no command runs a program. A person does each step on the tablet.

**Status: untested recipe.** The names, versions and hashes agree with upstream.
No one has tried a bundle on a tablet.

## Before you start

- The tablet must be in developer mode for SSH. reMarkable says that developer
  mode [does a factory reset and disables most parts of secure boot](https://developer.remarkable.com/documentation/developer-mode).
  This tool does not make that change. Decide about it separately.
- The model must be `reMarkable Ferrari`. The Move and the Paper Pure are refused.
- The firmware must be 3.29.0.153, 3.29.1.0 or 3.30.0.121. All other versions are
  refused. [3.30.0.121 is for staging only](#firmware-3300121).
- XOVI, Vellum and an earlier bundle must not be on the tablet. The plan is blocked
  if one of them is there.
- Keep a copy of your documents outside the tablet.
- `TABLET` is the name of the tablet in your SSH configuration. Add it there, with
  the user root. This repository has no addresses and no accounts.

## Make a bundle

Use Git Bash and Python 3.11 or later, in the root of the repository. Git ignores
the files that these commands make.

1. Read the facts. This is the only step that needs the tablet. The script only
   reads. Look at it first.

   ```sh
   python -m device facts-script
   python -m device facts-script | ssh TABLET sh > device/facts.txt
   ```

   The facts have the SHA-256 of the interface program and of the Qt library.
   Facts without these two values are sufficient only for 3.29.

2. Make the plan. A blocked plan gives the reasons and the exit code 1.

   ```sh
   python -m device plan --facts device/facts.txt
   ```

3. Get the source files.

   ```sh
   mkdir -p device/build
   python -m device sources --facts device/facts.txt > device/build/sources.curl
   curl --config device/build/sources.curl --output-dir device/artifacts
   ```

4. Build. Each source must have its pinned SHA-512.

   ```sh
   python -m device build --facts device/facts.txt --artifacts device/artifacts --output device/build/core
   ```

5. Do the steps in `RUNBOOK.txt` in the bundle.

Use the same feature options in steps 2, 3 and 4.

| Option | Result |
| --- | --- |
| `--set full` | Start with all features. The default is `core`. |
| `--feature NAME` | Add a feature. |
| `--without NAME` | Remove a feature. |
| `--accept-writer NAME` | Accept the risks of one feature. |

## Features

| Feature | Upstream package | Set |
| --- | --- | --- |
| `xovi` | `xovi`, `xovi-extensions` | always |
| `resource-rebuilder` | `qt-resource-rebuilder` | always |
| `appload` | `appload` | core |
| `koreader` | `koreader` | core |
| `palette` | `floating-toolbar` by FouzR | core |
| `font-size` | `ebook-font-size-picker` | core |
| `bounded-pages` | `disable-infinite-scroll` | core |
| `default-template` | `default-template` | core |
| `ghostbuster` | `ghostbuster` | core |
| `zoom` | `hide-zoom-indicator` | core |
| `battery` | `battery-percentage`, `fix-battery-indicator` | core |
| `selection-scroll` | `disable-selection-autoscroll` | full |
| `page-size` | `createpages-paperpro` | full |
| `annotated-filter` | `filter-annotated-pages` | full, writer |
| `duplicate-annotated` | `duplicate-annotated-pages` | full, writer |
| `extract-pages` | `create-document-from-pages` | full, writer |
| `bettertoc` | `bettertoc` | full, writer |
| `toc` | `toc-from-selection` | full, writer |

`python -m device features` shows the risks, the notes and the refused packages.

- **Writers.** A feature is a writer if one of its packages can change documents or
  run shell commands. The plan finds this from the dependencies. The page filter
  only reads, but it brings `librarian` and `qt-command-executor`.
- **Bounded pages and selection scroll.** Upstream does not let these two packages
  be together. `disable-infinite-scroll` replaces the same timer, so
  `bounded-pages` does both. The plan then leaves out the second package.
- **Page size.** The package sets new pages to 1620 x 2160 in place of the paper
  size of the device. That is the size of this model, so expect no change.
  `default-template` changes two of the same functions: test the two together.
- **Palette.** Preset 1 is for reading, 2 is for annotation, 3 is for writing. The
  presets have no eraser and no selection tool, because upstream does not publish
  one value that they need. Add them on the tablet.

## Recovery tool and hash table: results of 29 December 2026

- `rm_recover` 1.14.1 has no option to select an image. `restore` ignores files that
  are already in its data folder. It downloaded 3.28.0.172, wrote it to the two system
  slots and sent `oem lock-reset`. Developer mode was off after that.
- Get a later stable version with the software update on the tablet. 3.29.1.0 was the
  newest stable image for this model. The two 3.30 images were only in the beta folder.
- After a restore from 3.30, the tablet did not accept its passcode. The owner then did a
  factory reset. Have a verified copy of all documents before a restore.
- `rebuild_hashtable` stops the interface and then waits for Enter. Without a terminal
  that prompt is not visible, and the tablet has no interface or sync until someone
  stops the script. Use `ssh -t`, with a person at the tablet.

## Firmware 3.30.0.121

**Staging only.** The bundle has the XOVI base and no other feature. Use it to test
XOVI with made-up documents. No record can approve it.

- **One exact build.** The SHA-256 values of `/usr/bin/xochitl` and
  `/usr/lib/libQt6Core.so.6` (Qt 6.10.3) must be the values in `profile.json`. They
  come from a tablet with this firmware, because the public firmware list does not
  have it. The plan compares them with the facts. The unpack commands and the start
  script compare them again on the tablet.
- **Features that are left out.** The limits of the upstream packages stay in force.
  A feature of a set that does not permit this firmware is left out, and the plan and
  the runbook give the reason. If you name that feature with `--feature`, the plan is
  blocked.

| Package | Upstream limit | On 3.30.0.121 |
| --- | --- | --- |
| `xovi` | none | in the bundle |
| `xovi-extensions`, `qt-resource-rebuilder` | 3.20 or later | in the bundle |
| `librarian` | before 3.31 | not used: all features that need it stop before 3.30 |
| `appload` | before 3.30 | left out, and KOReader with it |
| All other features | before 3.30 | left out |

What we know about the base, on 28 December 2026:

- Upstream sets no upper limit for it. That is not a statement that it operates on
  this firmware.
- The two programs of the base need four names from the Qt library and replace one
  function. The official Qt 6.10.3 build for aarch64 has all five in its public
  interface. This was a comparison of names on the computer, not a test on a tablet.

Do not make the limits of the other packages wider. Their interface files find each
part of the interface by a hash, and a hash can change with the firmware. A Vellum
maintainer reports that [two files for 3.29 do not parse on the pre-release
3.30.0.117](https://github.com/vellum-dev/vellum/pull/437). No upstream repository has
a set of interface files for 3.30 at this time.

A rehearsal on the computer can show that a file for 3.29 applies to the interface of
3.30. That makes the file a candidate. It does not show that the feature operates, and
it does not change the limit or the staging state.

When upstream permits 3.30, move the catalogue to the new commit and do the audit. The
features then come into the bundle.

To end staging, a person removes `staging` from the build in `profile.json`. Do this
only after the checks of the base pass on a tablet and upstream permits all features of
the set. Without `staging`, a feature that does not permit the firmware blocks the plan.

## What stays the same

- The tablet always starts with the stock interface. XOVI is on only after a
  person runs `/home/root/babel-paper/start`. That script stops if the model or the
  firmware is different, or if there is no hash table. For 3.30.0.121 it also compares
  the interface program and the Qt library. It cannot tell if a hash table is old or
  damaged. A restart turns XOVI off.
- The payload has files only in `/home/root/xovi`, `/home/root/shims` and
  `/home/root/babel-paper`. The build stops for all other paths.
- The payload does not change the Connect settings, `/etc`, services or the boot
  sequence. Packages that do this are refused. When a person starts XOVI, the
  upstream script adds a temporary setting to the interface service. It is only in
  memory, and a restart removes it.
- KOReader cannot update itself, as in the upstream recipe.
- The runbook has no command that deletes a folder or your files, and it does not
  write into folders that are already on the tablet.

While XOVI is on, its interface files can read and write files as root. This is
true for each feature.

## Archive a bundle

KOReader keeps its settings in the folder where the bundle puts it. If you delete
that folder, you lose them. The runbook does these steps in this sequence:

1. Restart the tablet to the stock interface and make sure that XOVI is off.
2. Make an inventory of the changed files and of the files that did not come from
   the bundle.
3. Copy the folders to the computer and compare the copy with the inventory.
4. Move the folders into a new archive folder on the tablet.

Do this before you install a new bundle. If a different XOVI installation is on the
tablet, make the inventory and the copy by hand first. If Vellum manages the tablet,
do not use a bundle.

## Recipe and approval

These are two different things.

- **Recipe: pinned.** The catalogue has the names, versions, addresses and SHA-512
  values of one upstream commit.
- **Tablet: untested, failed or approved.** `approval.json` in the bundle has one
  check for each feature that the bundle installs. A person does the checks with
  made-up documents and writes `pass` or `fail`, a name and a date. No command
  writes a result.

```sh
python -m device status --bundle device/build/core
```

The exit code is 0 only for an approved bundle. An approval is for one payload,
one model and one firmware. A new build with different content needs a new test. A
staging bundle stays `passed on the tablet, staging only` after all checks pass.

## Upstream

The catalogue comes from [vellum-dev/vellum](https://github.com/vellum-dev/vellum)
at `e84555b26a4721d2e3b3d9e3ffc44c31cdbc463a`. That was the newest commit on
28 December 2026. To compare the catalogue with a copy of that commit:

```sh
python -m device audit --vellum PATH
```

The audit compares versions, dependencies, licences, addresses, hashes, file paths
and file modes. The bundle leaves out one upstream file, `KOReader.oxide`, which is
only for the Oxide launcher.

The firmware list comes from the public list of
[codexctl](https://github.com/Jayy001/codexctl/blob/223a3236c7a0d7cdaf6c30400a39c9eb77f61e8b/data/version-ids.json).
It has no entry for 3.30.

The repository has only names, addresses and hashes. Do not publish a bundle or the
source files: they are the work of other people, with their own licences.

## Tests

```sh
python -m unittest discover -s tests -p "test_device*.py"
```

The tests use made-up files. They do not need a network or a tablet.

## Known gaps

- On 3.29.1.0 one tablet starts the bundle and makes the hash table. KOReader, the
  palette and the features that write documents are not tested there.
- For 3.29.0.153 the plan trusts the version number that the tablet gives. The catalogue
  has no hash of the interface program for this build. For 3.29.1.0 it has.
- If the interface program crashes while it closes, the firmware restarts the tablet. This
  occurred one time in nine stops. The tablet came back with the stock interface and all
  documents. Do not stop the interface while a person writes or while a book arrives.
- The start script knows only that a hash table is there. A person makes it again
  for each new bundle.
- The upstream conflict list is for packages. Two features can still change the
  same part of the interface.
- The bundle is not an apk package. Vellum does not know about its files.
