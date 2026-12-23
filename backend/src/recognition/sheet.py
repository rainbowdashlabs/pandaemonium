from dataclasses import dataclass

import cv2
import numpy as np

from recognition.detection import CARD_HEIGHT, CARD_WIDTH
from recognition.templates import ARUCO_DICTIONARY, MARKER_TEMPLATES, TEMPLATES, Rect, Template

MIN_MARKERS = 3
MIN_SPAN_SHARE = 0.2
SLOT_MARGIN_MM = 2.0
PATCH_INSET_MM = 3.0
EMPTY_INSET_MM = 4.0
EMPTY_STD = 25.0
EMPTY_EDGE_SHARE = 0.015
MIN_BALANCE_SPAN = 40.0
GREY_RANGE = (0.2, 0.8)

_detector = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(ARUCO_DICTIONARY),
                                    cv2.aruco.DetectorParameters())


@dataclass(frozen=True)
class Balance:
    """
    Per colour channel, the level of the sheet's black patch and of its white paper, as the camera
    sees them, and whether they are plausible: all patches lie inside the frame, every channel
    spans at least MIN_BALANCE_SPAN, and the grey patch lies within GREY_RANGE of that span. A
    hand or shadow over the patches fails this, and then `apply` leaves images as they are.
    """

    black: np.ndarray
    white: np.ndarray
    grey: np.ndarray
    in_frame: bool = True

    @property
    def plausible(self) -> bool:
        if not self.in_frame:
            return False
        span = self.white - self.black
        if np.any(span < MIN_BALANCE_SPAN):
            return False
        position = (self.grey - self.black) / span
        return bool(np.all((position >= GREY_RANGE[0]) & (position <= GREY_RANGE[1])))

    def apply(self, image: np.ndarray) -> np.ndarray:
        """
        Stretches each channel so the sheet's black turns 0 and its paper white 255, removing colour
        cast and dim light; an implausible balance leaves the image unchanged.
        """
        if not self.plausible:
            return image
        span = np.maximum(self.white - self.black, 1.0)
        corrected = (image.astype(np.float32) - self.black) * (255.0 / span)
        return np.clip(corrected, 0, 255).astype(np.uint8)

    @property
    def cast(self) -> float:
        """How far the paper white's channels lie apart, relative to their mean: 0 for a neutral white."""
        return float((self.white.max() - self.white.min()) / max(self.white.mean(), 1.0))


@dataclass(frozen=True)
class Slot:
    """
    One card slot of a found sheet: its corners in the frame, whether a card lies in it, and, for
    an occupied slot, its straightened, balanced image.
    """

    corners: list[tuple[float, float]]
    occupied: bool
    image: np.ndarray | None


@dataclass(frozen=True)
class FoundSheet:
    """
    A scan sheet found in a frame: which one, how its millimetres map to frame pixels, how many of
    its markers showed, the colour balance and its slots.
    """

    template: Template
    homography: np.ndarray
    markers: int
    balance: Balance
    slots: list[Slot]


def rectify(frame: np.ndarray, homography: np.ndarray, rect: Rect, size: tuple[int, int]) -> np.ndarray:
    """The part of the sheet inside `rect`, straightened to `size` pixels."""
    width, height = size
    to_sheet = np.array([[rect.width / width, 0, rect.x], [0, rect.height / height, rect.y], [0, 0, 1]], np.float64)
    return cv2.warpPerspective(frame, homography @ to_sheet, size, flags=cv2.INTER_LINEAR | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)


def _patch_mean(frame: np.ndarray, homography: np.ndarray, rect: Rect) -> np.ndarray:
    inner = Rect(rect.x + PATCH_INSET_MM, rect.y + PATCH_INSET_MM, rect.width - 2 * PATCH_INSET_MM,
                 rect.height - 2 * PATCH_INSET_MM)
    return rectify(frame, homography, inner, (24, 24)).reshape(-1, 3).astype(np.float32).mean(axis=0)


def project(homography: np.ndarray, points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    """Sheet millimetres to frame pixels."""
    projected = cv2.perspectiveTransform(np.array([points], np.float32), homography)[0]
    return [(float(x), float(y)) for x, y in projected]


def is_empty(image: np.ndarray) -> bool:
    """
    Whether a slot image shows bare paper: almost no structure (low spread of grey values and few
    edges). Judged by evenness rather than brightness, so a slot far from the lamp still counts as
    empty, and a light card with a white border still counts as a card. A 5 × 5 blur first takes
    out a webcam's sensor noise, which on dim paper otherwise reads as edges.
    """
    grey = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(cv2.GaussianBlur(grey, (5, 5), 0), 40, 120)
    return float(grey.std()) < EMPTY_STD and float((edges > 0).mean()) < EMPTY_EDGE_SHARE


def _hull_area(template: Template, marker_ids: set[int]) -> float:
    """The area in mm² of the convex hull around the centres of the given markers of the sheet."""
    rects = [marker.rect for marker in template.markers if marker.id in marker_ids]
    centres = np.array([[rect.x + rect.width / 2, rect.y + rect.height / 2] for rect in rects], np.float32)
    return float(cv2.contourArea(cv2.convexHull(centres))) if len(centres) >= 3 else 0.0


def _spans_sheet(template: Template, marker_ids: list[int]) -> bool:
    """
    Whether the found markers' centres span at least MIN_SPAN_SHARE of the area all the sheet's
    markers span, so no strip along one edge has to carry the whole sheet.
    """
    every = {marker.id for marker in template.markers}
    return _hull_area(template, set(marker_ids)) >= MIN_SPAN_SHARE * _hull_area(template, every)


def _padded(rect: Rect) -> Rect:
    """A slot with SLOT_MARGIN_MM to spare on every side, for cards in sleeves or lying slightly off."""
    return Rect(rect.x - SLOT_MARGIN_MM, rect.y - SLOT_MARGIN_MM, rect.width + 2 * SLOT_MARGIN_MM,
                rect.height + 2 * SLOT_MARGIN_MM)


def slot_image(frame: np.ndarray, sheet: FoundSheet, index: int, balanced: bool = True) -> np.ndarray:
    """
    The slot `index` of a sheet found in one frame, cut out of `frame` with that sheet's mapping and,
    if `balanced`, balanced with its patches: for comparing two frames of a sheet that did not move,
    such as the same card with and without an extra light, straightened alike. Unbalanced cuts keep
    what the camera saw, so a bright spot is not stretched into white.
    """
    image = rectify(frame, sheet.homography, _padded(sheet.template.slots[index]), (CARD_WIDTH, CARD_HEIGHT))
    return sheet.balance.apply(image) if balanced else image


def find_sheet(frame: np.ndarray) -> FoundSheet | None:
    """
    Finds a scan sheet by its ArUco markers: at least MIN_MARKERS of one sheet must show and span
    enough of it. The corners of all of them give the mapping from sheet millimetres to frame
    pixels; the white, grey and black patches give the colour balance. Each slot is first checked
    for a card on a small, inset, balanced image; an occupied slot, with SLOT_MARGIN_MM to spare for cards in
    sleeves or slightly off, is straightened to CARD_WIDTH × CARD_HEIGHT and balanced. Returns
    None when no sheet shows.
    """
    grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    corners, ids, _ = _detector.detectMarkers(grey)
    if ids is None:
        return None
    found: dict[str, list[tuple[int, np.ndarray]]] = {}
    for marker_id, marker_corners in zip(ids.ravel().tolist(), corners):
        template = MARKER_TEMPLATES.get(marker_id)
        if template is not None:
            found.setdefault(template.name, []).append((marker_id, marker_corners.reshape(4, 2)))
    if not found:
        return None
    name, markers = max(found.items(), key=lambda item: len(item[1]))
    template = TEMPLATES[name]
    if len(markers) < MIN_MARKERS or not _spans_sheet(template, [marker_id for marker_id, _ in markers]):
        return None
    rects = {marker.id: marker.rect for marker in template.markers}
    sheet_points = np.array([point for marker_id, _ in markers for point in rects[marker_id].corners()], np.float32)
    frame_points = np.concatenate([marker_corners for _, marker_corners in markers]).astype(np.float32)
    homography, _ = cv2.findHomography(sheet_points, frame_points, cv2.RANSAC, 4.0)
    if homography is None:
        return None
    height, width = frame.shape[:2]
    patch_corners = [point for patch in (template.white, template.grey, template.black)
                     for point in project(homography, patch.corners())]
    in_frame = all(0 <= x < width and 0 <= y < height for x, y in patch_corners)
    balance = Balance(black=_patch_mean(frame, homography, template.black),
                      white=_patch_mean(frame, homography, template.white),
                      grey=_patch_mean(frame, homography, template.grey), in_frame=in_frame)
    slots = []
    for rect in template.slots:
        inner = Rect(rect.x + EMPTY_INSET_MM, rect.y + EMPTY_INSET_MM, rect.width - 2 * EMPTY_INSET_MM,
                     rect.height - 2 * EMPTY_INSET_MM)
        occupied = not is_empty(balance.apply(rectify(frame, homography, inner, (55, 80))))
        padded = _padded(rect)
        image = balance.apply(rectify(frame, homography, padded, (CARD_WIDTH, CARD_HEIGHT))) if occupied else None
        slots.append(Slot(corners=project(homography, padded.corners()), occupied=occupied, image=image))
    return FoundSheet(template=template, homography=homography, markers=len(markers), balance=balance, slots=slots)
