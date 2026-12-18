from dataclasses import dataclass
from functools import cache

import cv2

ARUCO_DICTIONARY = cv2.aruco.DICT_4X4_50
MARKER_CELLS = 6
CARD_WIDTH_MM = 63.0
CARD_HEIGHT_MM = 88.0


@dataclass(frozen=True)
class Rect:
    """A rectangle on the sheet in millimetres from the top left corner."""

    x: float
    y: float
    width: float
    height: float

    def corners(self) -> list[tuple[float, float]]:
        """The corners clockwise from the top left."""
        return [(self.x, self.y), (self.x + self.width, self.y), (self.x + self.width, self.y + self.height),
                (self.x, self.y + self.height)]


@dataclass(frozen=True)
class Marker:
    """An ArUco marker printed at `rect`; its id names the sheet it belongs to."""

    id: int
    rect: Rect


@dataclass(frozen=True)
class Template:
    """
    A scan sheet: its size, the markers that locate it in a camera image, the card slots, the
    white, grey and black reference patches for the colour balance (inside the markers' frame, so
    whenever the camera sees the markers it sees the patches). A printable A4 sheet also has a
    50 mm scale bar to check that the printer kept the size and the baseline of its title
    (TITLE_SIZE mm high, a hint of HINT_SIZE mm HINT_OFFSET mm below it); the card feeder's deck
    carries its markers and patches printed in, so it has neither.
    """

    name: str
    width: float
    height: float
    markers: tuple[Marker, ...]
    slots: tuple[Rect, ...]
    white: Rect
    grey: Rect
    black: Rect
    scale_bar: Rect | None = None
    title_at: tuple[float, float] | None = None


def _square(x: float, y: float, size: float = 20.0) -> Rect:
    return Rect(x, y, size, size)


SINGLE = Template(
    name="single", width=210.0, height=297.0,
    markers=(Marker(0, _square(40, 46)), Marker(1, _square(150, 46)), Marker(2, _square(150, 182)),
             Marker(3, _square(40, 182))),
    slots=(Rect(73.5, 80.0, CARD_WIDTH_MM, CARD_HEIGHT_MM),),
    white=_square(75, 50, 12), grey=_square(90, 50, 12), black=_square(105, 50, 12),
    scale_bar=Rect(80, 250, 50, 3), title_at=(105, 28),
)

GRID = Template(
    name="grid", width=297.0, height=210.0,
    markers=(Marker(10, _square(10, 14)), Marker(11, _square(267, 14)), Marker(12, _square(267, 176)),
             Marker(13, _square(10, 176)), Marker(14, _square(10, 95)), Marker(15, _square(267, 95))),
    slots=tuple(Rect(48 + column * (CARD_WIDTH_MM + 6), 14 + row * (CARD_HEIGHT_MM + 6), CARD_WIDTH_MM, CARD_HEIGHT_MM)
                for row in range(2) for column in range(3)),
    white=_square(269.5, 42, 15), grey=_square(269.5, 62, 15), black=_square(269.5, 135, 15),
    scale_bar=Rect(123.5, 199, 50, 3), title_at=(148.5, 9.8),
)

FEEDER = Template(
    name="feeder", width=214.0, height=212.0,
    markers=(Marker(20, _square(78, 44)), Marker(21, _square(150, 44)), Marker(22, _square(150, 184)),
             Marker(23, _square(78, 184))),
    slots=(Rect(73.5, 80.0, CARD_WIDTH_MM, CARD_HEIGHT_MM),),
    white=_square(106, 51, 10), grey=_square(119, 51, 10), black=_square(132, 51, 10),
)

PRINTABLE = (SINGLE, GRID)
TEMPLATES = {template.name: template for template in (SINGLE, GRID, FEEDER)}
MARKER_TEMPLATES = {marker.id: template for template in TEMPLATES.values() for marker in template.markers}


TITLE_SIZE = 4.0
HINT_SIZE = 2.5
HINT_OFFSET = 3.0
CAP_HEIGHT = 0.75


@cache
def marker_cells(marker_id: int) -> list[list[int]]:
    """The marker as MARKER_CELLS × MARKER_CELLS cells, 1 for black, row by row; ArUco's own border is the outer ring."""
    dictionary = cv2.aruco.getPredefinedDictionary(ARUCO_DICTIONARY)
    cells = cv2.aruco.generateImageMarker(dictionary, marker_id, MARKER_CELLS)
    return [[1 if value < 128 else 0 for value in row] for row in cells]


def sheet_geometry(template: Template) -> dict:
    """
    A one-slot sheet's markers with their cells, slot and patches in millimetres, as the card
    feeder's build script reads them from hardware/card-feeder/sheet.json.
    """
    def rect(part: Rect) -> dict[str, float]:
        return {"x": part.x, "y": part.y, "width": part.width, "height": part.height}

    return {"name": template.name, "width": template.width, "height": template.height,
            "markers": [{"id": marker.id, "rect": rect(marker.rect), "cells": marker_cells(marker.id)}
                        for marker in template.markers],
            "slot": rect(template.slots[0]), "white": rect(template.white), "grey": rect(template.grey),
            "black": rect(template.black)}
