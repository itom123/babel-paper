import argparse
import sys

from . import audit, proof
from .sfnt import FontError


def show(rows):
    for row in rows:
        switched = "-" if row.switched is None else f"{int(row.switched * 1000) / 10}%"
        result = "; ".join(row.problems) or "ok"
        print(f"{row.region.family}  {row.weight}  {row.covered:5}/{row.required}  {switched:>6}  {result}")
    return 1 if any(row.problems for row in rows) else 0


def main(arguments=None):
    parser = argparse.ArgumentParser(prog="python -m reader.cjk")
    commands = parser.add_subparsers(dest="command", required=True)
    fonts = commands.add_parser("audit", help="check the regional fonts")
    fonts.add_argument("paths", nargs="+", metavar="FONT_OR_FOLDER")
    book = commands.add_parser("proof", help="write the proof book")
    book.add_argument("path", metavar="FILE.epub")
    options = parser.parse_args(arguments)
    try:
        if options.command == "proof":
            proof.build(options.path)
            return 0
        return show(audit.inspect(options.paths))
    except (FontError, OSError) as error:
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
