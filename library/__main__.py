import argparse
import getpass
import logging
import sqlite3
import sys
import warnings
from pathlib import Path

from library import feeds, settings
from library.server import HOST, Off, Server
from library.vault import Refused, Vault


def typed_password() -> str:
    if not sys.stdin.isatty():
        raise settings.Wrong("Run setup in a terminal window, so that you can type the password.")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        password = getpass.getpass("New password for this catalogue: ")
        if getpass.getpass("The same password again: ") != password:
            raise settings.Wrong("The two passwords are different.")
    return password


def setup(asked: argparse.Namespace) -> None:
    database = asked.database.absolute()
    vault, room = (asked.vault or database.parent / "vault").absolute(), asked.reading_room and asked.reading_room.absolute()
    for folder in filter(None, (vault, room)):
        if not folder.is_dir():
            raise settings.Wrong(f"There is no folder {folder}.")
    made = settings.Settings(asked.enable, asked.owner.strip().lower(), "", database, vault, room, asked.port)
    print(f"Books in the catalogue of {made.owner}: {len(Vault(made).books())}")
    settings.write(asked.config, made._replace(verifier=settings.new_verifier(typed_password())))
    if not made.enabled:
        print(f'The catalogue is off. To use it, set "enabled" to true in {asked.config}.')


def serve(asked: argparse.Namespace) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with Server(settings.read(asked.config)) as server:
        print(f"http://{HOST}:{server.server_port}{feeds.HOME}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def arguments() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="library", description="A read-only OPDS catalogue of one vault in the Library of Babel.")
    commands = parser.add_subparsers(required=True)
    making = commands.add_parser("setup", help="write the settings, with a password that you type")
    making.add_argument("--owner", required=True, help="the account whose vault is shown")
    making.add_argument("--database", type=Path, required=True, help="user-library.sqlite3 of the Library of Babel")
    making.add_argument("--vault", type=Path, help="the folder vault next to the database, if it is elsewhere")
    making.add_argument("--reading-room", type=Path, help="the folder of the Reading Room")
    making.add_argument("--port", type=int, default=settings.PORT)
    making.add_argument("--enable", action="store_true", help="switch the catalogue on")
    making.set_defaults(run=setup)
    commands.add_parser("serve", help="start the catalogue on this computer").set_defaults(run=serve)
    for command in commands.choices.values():
        command.add_argument("--config", type=Path, default=settings.DEFAULT)
    return parser


def main() -> None:
    asked = arguments().parse_args()
    try:
        asked.run(asked)
    except settings.Wrong as error:
        raise SystemExit(str(error)) from None
    except Off:
        raise SystemExit(f'The catalogue is off. To use it, set "enabled" to true in {asked.config}.') from None
    except Refused:
        raise SystemExit("This account has no access to the library.") from None
    except getpass.GetPassWarning:
        raise SystemExit("This terminal cannot hide the password.") from None
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("Stopped. Nothing was changed.") from None
    except (sqlite3.Error, OSError) as error:
        raise SystemExit(f"{type(error).__name__}: {error}") from None


if __name__ == "__main__":
    main()
