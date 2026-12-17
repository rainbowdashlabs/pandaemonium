import cv2
import numpy as np

from recognition.templates import Rect, Template, marker_cells

PAPER = (235, 235, 235)


def _box(rect: Rect, scale: float) -> tuple[tuple[int, int], tuple[int, int]]:
    return ((round(rect.x * scale), round(rect.y * scale)),
            (round((rect.x + rect.width) * scale) - 1, round((rect.y + rect.height) * scale) - 1))


def render_sheet(template: Template, cards: dict[int, np.ndarray], scale: float = 4.0) -> np.ndarray:
    """The sheet as printed, at `scale` pixels per millimetre, with card images laid into the slots given by index."""
    image = np.full((round(template.height * scale), round(template.width * scale), 3), PAPER, np.uint8)
    for marker in template.markers:
        cells = np.array(marker_cells(marker.id), np.uint8)
        size = round(marker.rect.width * scale)
        top, left = round(marker.rect.y * scale), round(marker.rect.x * scale)
        image[top:top + size, left:left + size] = cv2.resize((1 - cells) * 255, (size, size),
                                                             interpolation=cv2.INTER_NEAREST)[..., None]
    cv2.rectangle(image, *_box(template.grey, scale), (128, 128, 128), -1)
    cv2.rectangle(image, *_box(template.black, scale), (12, 12, 12), -1)
    if template.scale_bar is not None:
        cv2.rectangle(image, *_box(template.scale_bar, scale), (0, 0, 0), -1)
    for index, card in cards.items():
        (left, top), (right, bottom) = _box(template.slots[index], scale)
        image[top:bottom + 1, left:right + 1] = cv2.resize(card, (right - left + 1, bottom - top + 1))
    return image


def photograph(sheet: np.ndarray, size: tuple[int, int] = (1280, 720), tilt: float = 0.08,
               tint: tuple[float, float, float] = (1.0, 1.0, 1.0), brightness: float = 1.0, blur: int = 0,
               background: int = 60, falloff: float = 0.0) -> np.ndarray:
    """
    The sheet as a camera sees it: in perspective on a dark table, filling most of the frame, with
    a colour cast (`tint` multiplies B, G, R), dimmer or brighter light, light falling off by
    `falloff` from right to left (a lamp on the right) and optional blur.
    """
    width, height = size
    sheet_height, sheet_width = sheet.shape[:2]
    scale = min(width / sheet_width, height / sheet_height) * 0.88
    w, h = sheet_width * scale, sheet_height * scale
    cx, cy = width / 2, height / 2
    target = np.float32([[cx - w / 2 + w * tilt, cy - h / 2], [cx + w / 2 - w * tilt, cy - h / 2],
                         [cx + w / 2, cy + h / 2], [cx - w / 2, cy + h / 2]])
    source = np.float32([[0, 0], [sheet_width, 0], [sheet_width, sheet_height], [0, sheet_height]])
    matrix = cv2.getPerspectiveTransform(source, target)
    frame = cv2.warpPerspective(sheet, matrix, size, borderValue=(background,) * 3)
    light = 1 - falloff * (1 - np.linspace(0, 1, width, dtype=np.float32))[None, :, None]
    frame = np.clip(frame.astype(np.float32) * np.float32(tint) * brightness * light, 0, 255).astype(np.uint8)
    if blur:
        frame = cv2.GaussianBlur(frame, (blur, blur), 0)
    return frame


def photograph_at_angle(sheet: np.ndarray, degrees: float, size: tuple[int, int] = (1600, 900),
                        focal_share: float = 0.9, fill: float = 0.8) -> np.ndarray:
    """
    The sheet seen by a pinhole camera (focal length `focal_share` of the frame width) tilted by
    `degrees` about the sheet's horizontal axis, at the distance where the sheet fills `fill` of
    the frame height when seen straight on.
    """
    width, height = size
    sheet_height, sheet_width = sheet.shape[:2]
    focal = focal_share * width
    camera = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]], np.float64)
    half_w, half_h = sheet_width / 2, sheet_height / 2
    world = np.array([[-half_w, -half_h, 0], [half_w, -half_h, 0], [half_w, half_h, 0], [-half_w, half_h, 0]], np.float64)
    distance = focal * sheet_height / (fill * height)
    rotation = cv2.Rodrigues(np.array([np.radians(degrees), 0, 0], np.float64))[0]
    image, _ = cv2.projectPoints(world, cv2.Rodrigues(rotation)[0], np.array([0, 0, distance], np.float64), camera, None)
    source = np.float32([[0, 0], [sheet_width, 0], [sheet_width, sheet_height], [0, sheet_height]])
    matrix = cv2.getPerspectiveTransform(source, image.reshape(4, 2).astype(np.float32))
    return cv2.warpPerspective(sheet, matrix, size, borderValue=(60, 60, 60))
