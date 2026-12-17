import argparse
import getpass
import json
import sys
from pathlib import Path

from db.cards import EMBEDDING_DIMENSIONS
from db.engine import SessionFactory
from db.migrate import upgrade
from db.users import Role
from recognition.embedding import FastEmbedder
from recognition.ocr import NameCheck, NameReader
from recognition.capture_evaluation import evaluate_captures, report_captures
from recognition.evaluation import evaluate, report
from recognition.templates import FEEDER, sheet_geometry
from services.passwords import PasswordRejected
from services.users import UserRejected, create_user
from web.settings import settings


def create_admin(username: str) -> int:
    """Creates an admin, asking for the password twice on the terminal."""
    password = getpass.getpass("Password: ")
    if password != getpass.getpass("Repeat password: "):
        print("The passwords differ.", file=sys.stderr)
        return 1
    upgrade(settings.database_url)
    with SessionFactory() as session:
        try:
            create_user(session, username, password, Role.ADMIN)
        except (UserRejected, PasswordRejected) as rejected:
            print(f"Refused: {rejected}", file=sys.stderr)
            return 1
        session.commit()
    print(f"Created admin {username}.")
    return 0


def evaluate_recognition(folder: str, ocr: bool, long_side: int | None = None) -> int:
    """
    Recognises the photos in a folder, named after the cards they show, and prints how well it
    went; with `ocr` the name line is read where the image alone is not enough, as in the app.
    """
    path = Path(folder)
    if not path.is_dir():
        print(f"{folder} is no folder.", file=sys.stderr)
        return 1
    upgrade(settings.database_url)
    with SessionFactory() as session:
        embedder = FastEmbedder(settings.embedding_model, settings.model_dir, EMBEDDING_DIMENSIONS)
        names = None
        if ocr:
            reader = NameReader(settings.model_dir / "rapidocr")
            if not reader.load():
                print("The OCR model could not be loaded.", file=sys.stderr)
                return 1
            names = NameCheck(reader, settings.recognition_min_margin, settings.ocr_min_similarity,
                              settings.ocr_strong_similarity)
        print(report(evaluate(session, embedder, path, names, long_side)))
    return 0


def evaluate_kept_captures(ocr: bool, user_id: int | None, limit: int | None, surround: bool) -> int:
    """
    Recognises the kept images of labelled scans again and prints how often the image, the name
    line and both together lead to the card they were labelled with.
    """
    upgrade(settings.database_url)
    reader = None
    if ocr:
        reader = NameReader(settings.model_dir / "rapidocr")
        if not reader.load():
            print("The OCR model could not be loaded.", file=sys.stderr)
            return 1
    with SessionFactory() as session:
        embedder = FastEmbedder(settings.embedding_model, settings.model_dir, EMBEDDING_DIMENSIONS)
        print(report_captures(evaluate_captures(
            session, settings.captures_dir, embedder, reader, settings.recognition_min_margin,
            settings.ocr_min_similarity, settings.ocr_strong_similarity, user_id, limit, surround)))
    return 0


def main() -> int:
    """Command line entry point: `python -m cli <command>`."""
    parser = argparse.ArgumentParser(prog="python -m cli")
    commands = parser.add_subparsers(dest="command", required=True)
    admin = commands.add_parser("create-admin", help="Create an admin account")
    admin.add_argument("username")
    evaluation = commands.add_parser(
        "evaluate-recognition", help="Measure card recognition on photos named after the cards they show")
    evaluation.add_argument("folder")
    evaluation.add_argument("--ocr", action="store_true", help="Read the name line where the image is not enough")
    evaluation.add_argument("--long-side", type=int, help="Scale each photo down to this many pixels first, as the camera sends them (e.g. 1920)")
    kept = commands.add_parser(
        "evaluate-captures", help="Measure card recognition on the kept images of labelled scans")
    kept.add_argument("--ocr", action="store_true", help="Also read the name line and measure it")
    kept.add_argument("--user", type=int, help="Only this user's scans")
    kept.add_argument("--limit", type=int, help="At most this many scans, oldest first")
    kept.add_argument("--surround", action="store_true",
                      help="Cut the card out again from the camera picture kept around it (newer scans only)")
    commands.add_parser("feeder-sheet",
                        help="Print the card feeder's sheet geometry, as hardware/card-feeder/sheet.json holds it")
    arguments = parser.parse_args()
    if arguments.command == "create-admin":
        return create_admin(arguments.username)
    if arguments.command == "evaluate-recognition":
        return evaluate_recognition(arguments.folder, arguments.ocr, arguments.long_side)
    if arguments.command == "evaluate-captures":
        return evaluate_kept_captures(arguments.ocr, arguments.user, arguments.limit, arguments.surround)
    if arguments.command == "feeder-sheet":
        print(json.dumps(sheet_geometry(FEEDER), indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
