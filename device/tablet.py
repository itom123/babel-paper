from __future__ import annotations

import textwrap

from device.facts import FOLDERS

READ_FIRMWARE = """\
version() {
  sed -n "s/^$1=//p" "$2" 2>/dev/null | tr -d "\\"'" | sed '/^$/d' | head -n 1
}
os=$(version REMARKABLE_RELEASE_VERSION @ROOT@/usr/share/remarkable/update.conf)
[ -n "$os" ] || os=$(version IMG_VERSION @ROOT@/etc/os-release)
"""

FACTS = (
    READ_FIRMWARE
    + """\
echo "machine=$(cat @ROOT@/sys/devices/soc0/machine)"
echo "arch=$(uname -m)"
echo "os=$os"
echo "free_kb=$(df -Pk @ROOT@/home/root | awk 'NR == 2 { print $4 }')"
for folder in @FOLDERS@; do
  [ ! -e "@ROOT@$folder" ] || echo "exists=$folder"
done
echo "end=1"
"""
)

START = (
    "#!/bin/sh\n"
    + READ_FIRMWARE
    + """\
machine=$(cat @ROOT@/sys/devices/soc0/machine)
if [ "$machine" != "@MACHINE@" ]; then
  echo "Stop. This bundle is for @MACHINE@, not for ${machine:-an unknown model}." >&2
  exit 1
fi
if [ "$os" != "@FIRMWARE@" ]; then
  echo "Stop. This bundle is for firmware @FIRMWARE@, not for ${os:-an unknown version}." >&2
  exit 1
fi
if [ ! -s @ROOT@/home/root/xovi/exthome/qt-resource-rebuilder/hashtab ]; then
  echo "Stop. There is no hash table. Run /home/root/xovi/rebuild_hashtable." >&2
  exit 1
fi
exec @ROOT@/home/root/xovi/start
"""
)

SEND = """\
ssh TABLET mkdir @COPY@ &&
  scp payload.tar TABLET:@COPY@/payload.tar
"""

UNPACK = """\
cd @ROOT@/home/root &&
  [ ! -e xovi ] && [ ! -e shims ] && [ ! -e babel-paper ] &&
  echo "@DIGEST@  @COPY@/payload.tar" | sha256sum -c &&
  tar -xf @COPY@/payload.tar &&
  sha256sum -c babel-paper/files.sha256 > /dev/null &&
  echo "The payload is complete."
"""

XOVI_STATE = """\
systemctl cat xochitl.service | grep xovi.so
"""

INVENTORY = """\
cd @ROOT@/home/root
sha256sum -c babel-paper/files.sha256 | grep -v ': OK$'
cut -c 67- babel-paper/files.sha256 > @ROOT@/tmp/@COPY@.txt
find @FOLDERS@ -type f | grep -vxFf @ROOT@/tmp/@COPY@.txt
"""

SAVE = """\
[ ! -e @ARCHIVE@.tar ] &&
  ssh TABLET tar -cf - @FOLDERS@ > @ARCHIVE@.tar &&
  tar -tf @ARCHIVE@.tar
"""

ARCHIVE = """\
cd @ROOT@/home/root &&
  mkdir @ARCHIVE@ &&
  mv @FOLDERS@ @ARCHIVE@/
"""

RUNBOOK = """\
BABEL PAPER BUNDLE
@TITLE@, firmware @FIRMWARE@

STATUS: UNTESTED RECIPE
No one has approved this bundle on a tablet.
A person does each step. No step runs by itself.
No command in this runbook deletes a folder or your files. Step 3 replaces only
the hash table.

TABLET is the name of the tablet in the SSH configuration of the computer. Its
user must be root: a session then starts in /home/root.


STOP IF ONE OF THESE IS TRUE

- Developer mode is off. To turn it on erases the tablet and turns off most of
  secure boot. Make that decision separately.
- The tablet does not have firmware @FIRMWARE@.
- Connect has not completed its sync.
- You do not have a copy of your documents outside the tablet.
- One of these folders is on the tablet. This bundle does not replace them:
  @EXISTING@


1. COPY THE PAYLOAD

   On the computer:

@SEND@
   If the new folder is already on the tablet, the command stops and copies
   nothing. Then find out what is in that folder.


2. CHECK AND UNPACK

   Open a session on the tablet: ssh TABLET
   Do this step and the subsequent steps in that session.

@UNPACK@
   The last line must be: The payload is complete.
   If it is not there, stop. The commands do not unpack a damaged payload, and
   they do not write into folders that are already there.


3. MAKE THE HASH TABLE

   /home/root/xovi/rebuild_hashtable

   Do this step for each new bundle.
   The interface stops. Enter the passcode on the tablet when it asks.
   After this step the tablet has no interface until you do step @START@ or
   restart the tablet.

@PALETTE@
@START@. START XOVI

   /home/root/babel-paper/start

   The script stops if the model or the firmware is different, or if there is no
   hash table. It cannot tell if the hash table is old or damaged. If you are not
   sure, do step 3 again.
   XOVI is off again after each restart of the tablet.


@STOCK@. GO BACK TO THE STOCK INTERFACE

   systemctl reset-failed xochitl
   /home/root/xovi/stock

   A restart of the tablet has the same result.
   The tablet can restart by itself if the interface restarts four times in
   ten minutes. The first command sets that count to zero.


@RECORD@. RECORD THE RESULTS

   Do each check in approval.json with made-up documents. Write pass or fail
   for each check, and write who did the test and the date.


@LAST@. ARCHIVE THE BUNDLE

   Do all four parts in this sequence. If one part is not correct, stop.

   A. Restart the tablet. The stock interface must open. Then open a new session
      and make sure that XOVI is off. This command must show no line:

@XOVI_STATE@
   B. Make an inventory. The output shows the files of the bundle that changed,
      and then the files that did not come from the bundle. The list of sums and
      the hash table are always there. Keep the output.

@INVENTORY@
@KOREADER@   C. On the computer, make a copy of the folders. The output shows the files in
      the copy. Each file of the inventory must be there.

@SAVE@
   D. On the tablet, move the folders into an archive folder:

@MOVE@
   XOVI cannot start from the archive folder. The archive stays on the tablet.
   Before a person deletes it, that person compares it with the inventory and
   with the copy on the computer.
@PRESETS@

AFTER A FIRMWARE UPDATE

   Do not start XOVI. Do step @LAST@. Then read the facts again and make a new
   bundle.
@NOTES@"""

PALETTE_STEP = """
4. ADD THE PALETTE PRESETS

   cd /home/root
   for name in @FILES@; do
     [ -e "$name" ] || cp "babel-paper/palette/$name" "$name"
   done

   Presets that are already on the tablet stay the same.
   Preset 1 is for reading, 2 is for annotation, 3 is for writing.

"""

KOREADER_STEP = """\
      The settings of KOReader are in xovi/exthome/appload/koreader.

"""

PRESETS_STEP = """\
   The palette presets stay in /home/root: @FILES@
"""


def fill(text: str, values: dict[str, str]) -> str:
    for name, value in values.items():
        text = text.replace(f"@{name}@", value)
    return text


def facts_script(root: str = "") -> str:
    return fill(FACTS, {"FOLDERS": " ".join(FOLDERS), "ROOT": root})


def start_script(machine: str, firmware: str, root: str = "") -> str:
    return fill(START, {"MACHINE": machine, "FIRMWARE": firmware, "ROOT": root})


def commands(text: str, digest: str, folders: list[str], root: str = "") -> str:
    return fill(
        text,
        {
            "COPY": f"babel-paper-copy-{digest[:12]}",
            "ARCHIVE": f"babel-paper-archive-{digest[:12]}",
            "DIGEST": digest,
            "FOLDERS": " ".join(folders),
            "ROOT": root,
        },
    )


def runbook(
    title: str, firmware: str, digest: str, folders: list[str], presets: list[str], koreader: bool, notes: list[str]
) -> str:
    first = 5 if presets else 4
    steps = {name: str(first + offset) for offset, name in enumerate(("START", "STOCK", "RECORD", "LAST"))}
    blocks = {"SEND": (SEND, 3), "UNPACK": (UNPACK, 3), "XOVI_STATE": (XOVI_STATE, 6), "INVENTORY": (INVENTORY, 6)}
    blocks |= {"SAVE": (SAVE, 6), "MOVE": (ARCHIVE, 6)}
    files = {"FILES": " ".join(presets)}
    listed = "".join(f"\n- {note}" for note in notes)
    return fill(
        RUNBOOK,
        {
            **{
                name: textwrap.indent(commands(text, digest, folders), " " * width)
                for name, (text, width) in blocks.items()
            },
            "PALETTE": fill(PALETTE_STEP, files) if presets else "",
            "PRESETS": fill(PRESETS_STEP, files) if presets else "",
            "KOREADER": KOREADER_STEP if koreader else "",
            "NOTES": f"\n\nNOTES\n{listed}\n" if notes else "",
            "EXISTING": ", ".join(FOLDERS),
            "TITLE": title,
            "FIRMWARE": firmware,
            **steps,
        },
    )
