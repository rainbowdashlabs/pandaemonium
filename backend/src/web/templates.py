from fastapi import APIRouter
from pydantic import BaseModel

from recognition.templates import HINT_OFFSET, HINT_SIZE, TEMPLATES, TITLE_SIZE, Rect, marker_cells
from web.auth import CurrentUser

router = APIRouter(tags=["templates"])


class RectView(BaseModel):
    x: float
    y: float
    width: float
    height: float

    @classmethod
    def of(cls, rect: Rect) -> "RectView":
        return cls(x=rect.x, y=rect.y, width=rect.width, height=rect.height)


class MarkerView(BaseModel):
    id: int
    rect: RectView
    cells: list[list[int]]


class TemplateView(BaseModel):
    """A printable scan sheet in millimetres, with the cells of each marker, for the print page to draw."""

    name: str
    width: float
    height: float
    markers: list[MarkerView]
    slots: list[RectView]
    white: RectView
    grey: RectView
    black: RectView
    scale_bar: RectView
    title_at: tuple[float, float]
    title_size: float
    hint_size: float
    hint_offset: float


@router.get("/templates")
def list_templates(_: CurrentUser) -> list[TemplateView]:
    """Both scan sheets: the single card sheet and the grid."""
    return [TemplateView(
        name=template.name, width=template.width, height=template.height,
        markers=[MarkerView(id=marker.id, rect=RectView.of(marker.rect), cells=marker_cells(marker.id))
                 for marker in template.markers],
        slots=[RectView.of(slot) for slot in template.slots],
        white=RectView.of(template.white), grey=RectView.of(template.grey), black=RectView.of(template.black),
        scale_bar=RectView.of(template.scale_bar), title_at=template.title_at, title_size=TITLE_SIZE,
        hint_size=HINT_SIZE, hint_offset=HINT_OFFSET,
    ) for template in TEMPLATES.values()]
