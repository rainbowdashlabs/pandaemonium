from dataclasses import dataclass, field

import cv2
import numpy as np

from recognition.sheet import FoundSheet, find_sheet, project, rectify

SLOT_PIXELS_OK = 140
SLOT_PIXELS_WARN = 100
TILT_OK = 25.0
TILT_WARN = 40.0
FOCAL_SHARE = 0.9
SHARPNESS_OK = 600
SHARPNESS_WARN = 300
WHITE_DARK = 110
WHITE_DIM = 150
WHITE_BRIGHT = 245
GLARE_WARN = 0.02
GLARE_BAD = 0.08
CAST_NOTICE = 0.15


@dataclass(frozen=True)
class SetupCheck:
    """One check of the camera setup: `code` is a key of the frontend's catalogue, `status` ok, warn, bad or info."""

    code: str
    status: str
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Setup:
    """The checks for one frame and the outline of the found sheet's slots, if any."""

    checks: list[SetupCheck]
    slots: list[list[tuple[float, float]]]

    @property
    def ready(self) -> bool:
        return all(check.status in ("ok", "info") for check in self.checks)


def _rate(value: float, ok: float, warn: float) -> str:
    return "ok" if value >= ok else ("warn" if value >= warn else "bad")


def _side(a: tuple[float, float], b: tuple[float, float]) -> float:
    return float(np.hypot(b[0] - a[0], b[1] - a[1]))


def tilt_degrees(sheet: FoundSheet, frame_size: tuple[int, int]) -> float:
    """
    How far the camera looks at the sheet from the side, in degrees, 0 for straight from above:
    the sheet's pose from its corners, for a typical webcam whose focal length is FOCAL_SHARE of
    the frame width (about 60° field of view). An estimate, but it does not depend on the distance.
    """
    width, height = frame_size
    focal = FOCAL_SHARE * width
    camera = np.array([[focal, 0, width / 2], [0, focal, height / 2], [0, 0, 1]], np.float64)
    corners = [(0.0, 0.0), (sheet.template.width, 0.0), (sheet.template.width, sheet.template.height),
               (0.0, sheet.template.height)]
    image = np.array(project(sheet.homography, corners), np.float64)
    world = np.array([[x, y, 0.0] for x, y in corners], np.float64)
    found, rotation, _ = cv2.solvePnP(world, image, camera, None, flags=cv2.SOLVEPNP_IPPE)
    if not found:
        return 90.0
    matrix, _ = cv2.Rodrigues(rotation)
    return float(np.degrees(np.arccos(min(1.0, abs(matrix[2, 2])))))


def assess(frame: np.ndarray) -> Setup:
    """
    Checks how well the camera sees an empty scan sheet: whether the sheet is found and all its
    markers show, the slot size in pixels (distance), the viewing angle estimated from the sheet's
    pose (tilt), the sharpness at the markers, glare in the slots, and, from the reference patches,
    the brightness of the paper white and a colour cast, which the colour balance removes and is
    therefore only noted. When the patches are covered or out of the frame, a warning about them
    takes the place of those two. Distance is measured on the bare slot, without the margin the
    scan adds.
    """
    sheet = find_sheet(frame)
    if sheet is None:
        return Setup(checks=[SetupCheck("setup.sheet", "bad")], slots=[])
    total = len(sheet.template.markers)
    checks = [SetupCheck("setup.sheet", "ok" if sheet.markers == total else "warn",
                         {"found": sheet.markers, "total": total})]
    corners = project(sheet.homography, sheet.template.slots[0].corners())
    width = min(_side(corners[0], corners[1]), _side(corners[3], corners[2]))
    checks.append(SetupCheck("setup.distance", _rate(width, SLOT_PIXELS_OK, SLOT_PIXELS_WARN), {"pixels": round(width)}))
    tilt = tilt_degrees(sheet, (frame.shape[1], frame.shape[0]))
    checks.append(SetupCheck("setup.tilt", "ok" if tilt <= TILT_OK else ("warn" if tilt <= TILT_WARN else "bad"),
                             {"degrees": round(tilt)}))
    checks.append(SetupCheck("setup.sharpness", _rate(_sharpness(frame, sheet), SHARPNESS_OK, SHARPNESS_WARN)))
    checks.extend(_light_checks(sheet))
    glare = _glare(frame, sheet)
    checks.append(SetupCheck("setup.glare", "ok" if glare < GLARE_WARN else ("warn" if glare < GLARE_BAD else "bad"),
                             {"percent": round(glare * 100, 1)}))
    return Setup(checks=checks, slots=[slot.corners for slot in sheet.slots])


def _light_checks(sheet: FoundSheet) -> list[SetupCheck]:
    """Brightness and colour cast from the reference patches, or a warning when the patches cannot be read."""
    if not sheet.balance.plausible:
        return [SetupCheck("setup.patches", "warn")]
    white = float(sheet.balance.white.mean())
    if white < WHITE_DARK:
        brightness = SetupCheck("setup.dark", "bad")
    elif white < WHITE_DIM:
        brightness = SetupCheck("setup.dark", "warn")
    elif white > WHITE_BRIGHT:
        brightness = SetupCheck("setup.bright", "warn")
    else:
        brightness = SetupCheck("setup.brightness", "ok")
    return [brightness] + ([SetupCheck("setup.cast", "info")] if sheet.balance.cast >= CAST_NOTICE else [])


def _sharpness(frame: np.ndarray, sheet: FoundSheet) -> float:
    """
    The median variance of the Laplacian over the markers, straightened to 60 pixels each and
    stretched to full contrast first, so dim light or a flat webcam picture does not read as blur:
    high for crisp edges.
    """
    values = []
    for marker in sheet.template.markers:
        crop = cv2.cvtColor(rectify(frame, sheet.homography, marker.rect, (60, 60)), cv2.COLOR_BGR2GRAY)
        low, high = np.percentile(crop, (5, 95))
        stretched = np.clip((crop.astype(np.float32) - low) * (255.0 / max(high - low, 1.0)), 0, 255)
        values.append(cv2.Laplacian(stretched, cv2.CV_64F).var())
    return float(np.median(values))


def _glare(frame: np.ndarray, sheet: FoundSheet) -> float:
    """The share of slot pixels where all channels are blown out, before the colour balance."""
    shares = []
    for rect in sheet.template.slots:
        crop = rectify(frame, sheet.homography, rect, (63, 88))
        shares.append(float(np.all(crop >= 252, axis=2).mean()))
    return max(shares)
