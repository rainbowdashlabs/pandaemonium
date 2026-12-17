import io
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image

CARD_WIDTH = 488
CARD_HEIGHT = 680
MIN_AREA_SHARE = 0.05
RATIO_RANGE = (0.6, 0.85)
MAX_SIDE = 4096
SURROUND = 0.2
INNER_AREA = (0.7, 0.97)
INNER_RATIO = (0.66, 0.78)
INNER_CORNER_REACH = 0.12
BORDER_DARKNESS = 70
BORDER_BAND = 0.03


@dataclass(frozen=True)
class DetectedCard:
    """A card found in a frame: its straightened image and its corners in the frame, clockwise from top left."""

    image: np.ndarray
    corners: list[tuple[float, float]]


def _order(points: np.ndarray) -> np.ndarray:
    """
    Sorts four corners clockwise (in image coordinates) by their angle around the centre, starting
    with the one nearest the top left; unlike sorting by x + y, this holds for a card turned 45°.
    """
    points = points.reshape(4, 2).astype(np.float32)
    centre = points.mean(axis=0)
    clockwise = points[np.argsort(np.arctan2(points[:, 1] - centre[1], points[:, 0] - centre[0]))]
    first = int(np.argmin(clockwise.sum(axis=1)))
    return np.roll(clockwise, -first, axis=0)


def _quadrilateral(contour: np.ndarray) -> np.ndarray | None:
    """The contour as four corners, if it is close enough to a quadrilateral; a rounded corner counts."""
    approx = cv2.approxPolyDP(contour, 0.02 * cv2.arcLength(contour, True), True)
    if len(approx) != 4:
        hull = cv2.convexHull(contour)
        approx = cv2.approxPolyDP(hull, 0.03 * cv2.arcLength(hull, True), True)
    return _order(approx) if len(approx) == 4 else None


def find_card(frame: np.ndarray) -> DetectedCard | None:
    """
    Finds the largest card-shaped quadrilateral in a camera frame (side ratio of a Magic card,
    63 × 88 mm, within tolerance for perspective) and straightens it to a portrait
    CARD_WIDTH × CARD_HEIGHT image. A card lying sideways is turned to portrait, which leaves it
    either upright or upside down; `recognise` searches both ways round. Returns None if no such
    shape covers at least MIN_AREA_SHARE of the frame.
    """
    gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 30, 120), np.ones((3, 3), np.uint8), iterations=2)
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    frame_area = frame.shape[0] * frame.shape[1]
    for contour in sorted(contours, key=cv2.contourArea, reverse=True)[:5]:
        if cv2.contourArea(contour) < frame_area * MIN_AREA_SHARE:
            return None
        corners = _quadrilateral(contour)
        if corners is None:
            continue
        width = np.linalg.norm(corners[1] - corners[0])
        height = np.linalg.norm(corners[3] - corners[0])
        if not RATIO_RANGE[0] < min(width, height) / max(width, height) < RATIO_RANGE[1]:
            continue
        if width > height:
            corners = np.float32([corners[1], corners[2], corners[3], corners[0]])
        target = np.float32([[0, 0], [CARD_WIDTH, 0], [CARD_WIDTH, CARD_HEIGHT], [0, CARD_HEIGHT]])
        image = cv2.warpPerspective(frame, cv2.getPerspectiveTransform(corners, target), (CARD_WIDTH, CARD_HEIGHT))
        return DetectedCard(image=image, corners=[(float(x), float(y)) for x, y in corners])
    return None


def _inner_card(card: np.ndarray) -> np.ndarray | None:
    """
    The corners of the largest card-shaped quadrilateral (INNER_RATIO) inside a straightened card
    image that takes INNER_AREA of it and whose every corner lies within INNER_CORNER_REACH of the
    image's matching corner, so it is the card itself, upright in the image, not a frame inside it.
    """
    gray = cv2.GaussianBlur(cv2.cvtColor(card, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    edges = cv2.dilate(cv2.Canny(gray, 30, 120), np.ones((3, 3), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    area = card.shape[0] * card.shape[1]
    image_corners = np.float32([[0, 0], [card.shape[1], 0], [card.shape[1], card.shape[0]], [0, card.shape[0]]])
    best, best_area = None, 0.0
    for contour in contours:
        corners = _quadrilateral(contour)
        if corners is None:
            continue
        share = cv2.contourArea(corners) / area
        if not INNER_AREA[0] <= share <= INNER_AREA[1] or share <= best_area:
            continue
        width = np.linalg.norm(corners[1] - corners[0])
        height = np.linalg.norm(corners[3] - corners[0])
        if not INNER_RATIO[0] < width / max(height, 1.0) < INNER_RATIO[1]:
            continue
        reach = np.abs(corners - image_corners) / np.float32([card.shape[1], card.shape[0]])
        if reach.max() > INNER_CORNER_REACH:
            continue
        best, best_area = corners, share
    return best


def _band_brightness(card: np.ndarray, mask: np.ndarray, outward: bool) -> float | None:
    """The median brightness of the BORDER_BAND wide band just outside (or just inside) the masked area; None for an empty band."""
    steps = max(2, int(card.shape[1] * BORDER_BAND))
    kernel = np.ones((3, 3), np.uint8)
    band = cv2.dilate(mask, kernel, iterations=steps) & ~mask if outward else mask & ~cv2.erode(mask, kernel, iterations=steps)
    values = cv2.cvtColor(card, cv2.COLOR_BGR2HSV)[band > 0]
    return float(np.median(values[:, 2])) if values.size else None


def _card_edge(card: np.ndarray, corners: np.ndarray) -> bool:
    """
    Whether the corners trace a card's own edge inside something else: a dark border runs just
    inside them and something brighter (a sleeve, the table) just outside. A frame line inside a
    card cut right already has the art or a light frame inside it, or the dark border outside.
    """
    mask = np.zeros(card.shape[:2], np.uint8)
    cv2.fillConvexPoly(mask, corners.astype(np.int32), 255)
    inside, outside = _band_brightness(card, mask, False), _band_brightness(card, mask, True)
    return inside is not None and outside is not None and inside < BORDER_DARKNESS <= outside


def tighten(card: np.ndarray) -> np.ndarray:
    """
    A straightened card image cut again at the card's own edge when sleeve or table was cut out
    with it: the largest card-shaped quadrilateral inside (see `_inner_card`) is taken when it
    traces the card's dark border with something brighter around it (`_card_edge`). Cards with a
    light border, and cards in dark sleeves, stay as they are. Returns the image unchanged otherwise.
    """
    corners = _inner_card(card)
    if corners is None or not _card_edge(card, corners):
        return card
    target = np.float32([[0, 0], [CARD_WIDTH, 0], [CARD_WIDTH, CARD_HEIGHT], [0, CARD_HEIGHT]])
    return cv2.warpPerspective(card, cv2.getPerspectiveTransform(corners, target), (CARD_WIDTH, CARD_HEIGHT))


def surrounding(frame: np.ndarray, corners: list[tuple[float, float]], share: float = SURROUND) -> np.ndarray | None:
    """
    The part of the frame around a card: the box of its corners widened by `share` of its size on
    every side, within the frame, so sleeve, table and edges stay in view. None for an empty box.
    """
    points = np.float32(corners)
    left, top = points.min(axis=0)
    right, bottom = points.max(axis=0)
    pad_x, pad_y = (right - left) * share, (bottom - top) * share
    height, width = frame.shape[:2]
    x0, y0 = max(0, int(left - pad_x)), max(0, int(top - pad_y))
    x1, y1 = min(width, int(right + pad_x) + 1), min(height, int(bottom + pad_y) + 1)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return frame[y0:y1, x0:x1]


def guide_crop(frame: np.ndarray) -> np.ndarray:
    """
    The centre of the frame in a card's proportions, scaled to CARD_WIDTH × CARD_HEIGHT: what lies
    inside the guide frame the scan page draws, for when no card edge stands out from the background.
    It fills 90 % of the frame's height, or of its width in a portrait frame.
    """
    height, width = frame.shape[:2]
    crop_height = int(min(height * 0.9, width * 0.9 * CARD_HEIGHT / CARD_WIDTH))
    crop_width = int(crop_height * CARD_WIDTH / CARD_HEIGHT)
    top, left = (height - crop_height) // 2, (width - crop_width) // 2
    return cv2.resize(frame[top:top + crop_height, left:left + crop_width], (CARD_WIDTH, CARD_HEIGHT))


def decode_image(data: bytes) -> np.ndarray | None:
    """
    A JPEG or PNG as a BGR image, None if it is empty, cannot be read or declares more than
    MAX_SIDE pixels on a side; the size is read from the header first, so a small file that claims
    a huge image is refused before its pixels take up memory.
    """
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as header:
            width, height = header.size
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    if width > MAX_SIDE or height > MAX_SIDE:
        return None
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return image if image is not None and image.size else None
