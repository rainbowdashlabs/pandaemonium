import csv
import io
import re
from dataclasses import dataclass, field

from sqlalchemy import select, tuple_
from sqlalchemy.orm import Session

from db.cards import Card, Printing
from services.card_import import TOKEN_LAYOUTS
from services.collection import MAX_QUANTITY
from services.ids import as_uuid

QUANTITY = ("quantity", "count", "qty", "amount", "anzahl")
NAME = ("name", "card name", "card", "kartenname")
SCRYFALL_ID = ("scryfall id", "scryfall_id", "scryfallid")
SET_CODE = ("set code", "set", "edition", "edition code", "set_code")
COLLECTOR_NUMBER = ("collector number", "collector_number", "card number", "number")
FOIL = ("foil", "finish", "printing")
LANGUAGE = ("language", "lang", "sprache")
LANGUAGE_CODES = {"english": "en", "german": "de", "deutsch": "de", "french": "fr", "italian": "it",
                  "spanish": "es", "portuguese": "pt", "japanese": "ja", "korean": "ko", "russian": "ru",
                  "chinese simplified": "zhs", "chinese traditional": "zht"}
BYTE_ORDER_MARK = "\ufeff"
FOIL_VALUES = {"foil", "etched", "true", "yes", "1", "ja"}

ARCHIDEKT_SUFFIX = re.compile(r"(\s+\[[^\]]*\]|\s+\^[^^]*\^)+\s*$")
TEXT_LINE = re.compile(
    r"^\s*(?:(?P<quantity>\d+)\s*x?\s+)?(?P<name>.+?)"
    r"(?:\s+\((?P<set>[A-Za-z0-9]{2,8})\)(?:\s+(?P<number>[^\s*]+))?)?(?P<foil>\s+\*[FE]\*)?\s*$"
)
SECTION_BOARDS = {
    "commander": "commander", "commanders": "commander", "deck": "main", "main": "main", "mainboard": "main",
    "sideboard": "side", "companion": "side", "maybeboard": "maybe", "maybe": "maybe", "considering": "maybe",
}


@dataclass
class ListLine:
    """One line of a card list before it is matched against the card data."""

    name: str
    quantity: int = 1
    scryfall_id: str | None = None
    set_code: str | None = None
    collector_number: str | None = None
    foil: bool = False
    board: str = "main"
    lang: str = "en"


@dataclass
class MatchedLine:
    """A line matched to a card, and to a printing where the line names one."""

    oracle_id: str
    name: str
    quantity: int
    printing_id: str | None
    foil: bool
    board: str = "main"


@dataclass
class ParsedList:
    """What a card list contains: matched lines and the names nothing matched."""

    matched: list[MatchedLine] = field(default_factory=list)
    unmatched: list[str] = field(default_factory=list)


def _column(header: list[str], names: tuple[str, ...]) -> int | None:
    lowered = [column.strip().lower() for column in header]
    for name in names:
        if name in lowered:
            return lowered.index(name)
    return None


def _cell(row: list[str], index: int | None) -> str:
    return row[index].strip() if index is not None and index < len(row) else ""


def _quantity(text: str) -> int:
    """The quantity of a line: an empty cell or anything but up to six ASCII digits means one copy."""
    return int(text) if re.fullmatch(r"[0-9]{1,6}", text) else 1


def parse_csv(content: str) -> list[ListLine]:
    """
    Reads a CSV export of ManaBox, Moxfield, Archidekt or similar: the columns are found by their
    usual names, in any order and case; only a name column is required.
    """
    try:
        dialect = csv.Sniffer().sniff(content[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = list(csv.reader(io.StringIO(content), dialect))
    except csv.Error as error:
        raise ValueError("cardList.unreadable") from error
    if not rows:
        return []
    header, body = rows[0], rows[1:]
    columns = {key: _column(header, names) for key, names in (
        ("quantity", QUANTITY), ("name", NAME), ("scryfall_id", SCRYFALL_ID), ("set", SET_CODE),
        ("number", COLLECTOR_NUMBER), ("foil", FOIL), ("lang", LANGUAGE))}
    if columns["name"] is None and columns["scryfall_id"] is None:
        raise ValueError("cardList.noNameColumn")
    lines = []
    for row in body:
        name = _cell(row, columns["name"])
        scryfall_id = _cell(row, columns["scryfall_id"]) or None
        if not name and not scryfall_id:
            continue
        lines.append(ListLine(
            name=name, quantity=_quantity(_cell(row, columns["quantity"])), scryfall_id=scryfall_id,
            set_code=_cell(row, columns["set"]).lower() or None, collector_number=_cell(row, columns["number"]) or None,
            foil=_cell(row, columns["foil"]).lower() in FOIL_VALUES, lang=_language(_cell(row, columns["lang"])),
        ))
    return lines


def _language(value: str) -> str:
    """A language column's value as Scryfall's code: names as Moxfield and Deckbox write them, or codes; English when empty."""
    value = value.strip().lower()
    return LANGUAGE_CODES.get(value, value) or "en"


def parse_text(content: str) -> list[ListLine]:
    """
    Reads a text list as Moxfield, Archidekt and Arena export it: one card per line such as
    `4 Lightning Bolt`, `1x Sol Ring (C21) 263` or `1 Sol Ring (C21) 263 *F*`. Archidekt's trailing
    categories and labels (`[Ramp] ^Have,#37d67a^`) are dropped. Empty lines and comments starting
    with `#` or `//` are skipped; section headers such as `Commander`, `Deck` or `Sideboard:` set
    the board of the lines below them, `main` until the first one.
    """
    lines = []
    board = "main"
    for raw in content.splitlines():
        text = raw.strip()
        if not text or text.startswith(("#", "//")):
            continue
        header = text.rstrip(":").strip().lower()
        if header in SECTION_BOARDS:
            board = SECTION_BOARDS[header]
            continue
        match = TEXT_LINE.match(ARCHIDEKT_SUFFIX.sub("", text))
        if not match:
            continue
        lines.append(ListLine(
            name=match["name"].strip(), quantity=_quantity(match["quantity"] or "1"),
            set_code=match["set"].lower() if match["set"] else None, collector_number=match["number"],
            foil=match["foil"] is not None, board=board,
        ))
    return lines


def looks_like_csv(content: str) -> bool:
    """Whether the first line is a CSV header with a name or Scryfall id column."""
    first = content.lstrip(BYTE_ORDER_MARK).splitlines()[0] if content.strip() else ""
    cells = [cell.strip().strip('"').lower() for cell in re.split(r"[,;\t]", first)]
    return len(cells) > 1 and any(cell in NAME or cell in SCRYFALL_ID for cell in cells)


def parse_list(content: str) -> list[ListLine]:
    """
    Reads a card list as CSV if its first line is a CSV header, else as a text list. Lines with a
    quantity of 0, such as emptied rows of an export, are left out.
    """
    content = content.lstrip(BYTE_ORDER_MARK)
    lines = parse_csv(content) if looks_like_csv(content) else parse_text(content)
    return [line for line in lines if line.quantity > 0]


class CardMatcher:
    """
    Finds the cards of list lines: by Scryfall id, else by set and collector number, else by name,
    where the front face of a double-faced card counts as its name too, unless another card has it
    as its full name, and a printed name in another language (a German name) counts last; a card
    wins over a token of the same name. Token names repeat (several Soldier tokens), so a line naming
    a token without set and number gets one of them. Names
    compare without case. Set and number pick the printing in the line's language, else the
    English one. Printings are looked up in one query per kind of key for the whole list.
    """

    def __init__(self, session: Session):
        self._session = session
        self._names: dict[str, tuple[str, str]] = {}
        self._card_names: dict[str, str] = {}
        cards = session.execute(select(Card.oracle_id, Card.name)
                                .order_by(Card.layout.in_(TOKEN_LAYOUTS), Card.oracle_id)).all()
        for oracle_id, name in cards:
            self._card_names[oracle_id] = name
            self._names.setdefault(name.lower(), (oracle_id, name))
        for oracle_id, name in cards:
            self._names.setdefault(name.split(" // ")[0].lower(), (oracle_id, name))
        for oracle_id, printed in session.execute(
                select(Printing.oracle_id, Printing.printed_name).where(Printing.printed_name.is_not(None)).distinct()):
            for variant in (printed, printed.split(" // ")[0]):
                self._names.setdefault(variant.lower(), (oracle_id, self._card_names[oracle_id]))

    def _printings(self, lines: list[ListLine]) -> tuple[dict[str, tuple[str, str]], dict[tuple[str, str, str], tuple[str, str]]]:
        """The printings the lines name, as (printing id, card id), by Scryfall id and by set, number and language."""
        ids = {parsed for line in lines if (parsed := as_uuid(line.scryfall_id))}
        numbers = {(line.set_code, line.collector_number) for line in lines if line.set_code and line.collector_number}
        by_id, by_number = {}, {}
        if ids:
            for scryfall_id, oracle_id in self._session.execute(
                    select(Printing.scryfall_id, Printing.oracle_id).where(Printing.scryfall_id.in_(ids))):
                by_id[scryfall_id] = (scryfall_id, oracle_id)
        if numbers:
            for scryfall_id, oracle_id, set_code, number, lang in self._session.execute(
                    select(Printing.scryfall_id, Printing.oracle_id, Printing.set_code, Printing.collector_number,
                           Printing.lang)
                    .where(tuple_(Printing.set_code, Printing.collector_number).in_(numbers))):
                by_number.setdefault((set_code, number, lang), (scryfall_id, oracle_id))
        return by_id, by_number

    def match(self, lines: list[ListLine]) -> ParsedList:
        """Matches every line; lines of the same card, printing, finish and board are added up, capped at MAX_QUANTITY."""
        result = ParsedList()
        by_id, by_number = self._printings(lines)
        merged: dict[tuple, MatchedLine] = {}
        for line in lines:
            printing = (by_id.get(as_uuid(line.scryfall_id) or "")
                        or by_number.get((line.set_code, line.collector_number, line.lang))
                        or by_number.get((line.set_code, line.collector_number, "en")))
            if printing is not None:
                found = (printing[1], self._card_names[printing[1]])
            else:
                found = self._names.get(line.name.lower())
            if found is None:
                result.unmatched.append(line.name or line.scryfall_id or "")
                continue
            key = (found[0], printing[0] if printing else None, line.foil, line.board)
            if key in merged:
                merged[key].quantity = min(merged[key].quantity + line.quantity, MAX_QUANTITY)
            else:
                merged[key] = MatchedLine(oracle_id=found[0], name=found[1], quantity=min(line.quantity, MAX_QUANTITY),
                                          printing_id=key[1], foil=line.foil, board=line.board)
        result.matched = list(merged.values())
        return result
