from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from recognition.detection import decode_image
from recognition.ocr import NameCheck
from recognition.search import recognise
from web.auth import CurrentUser, DatabaseSession
from web.settings import settings

router = APIRouter(tags=["recognition"])

MAX_IMAGE_BYTES = 3_000_000


class CandidateView(BaseModel):
    oracle_id: str
    name: str
    similarity: float
    printing_id: str
    set_code: str
    collector_number: str
    image_normal: str | None


class RecognitionView(BaseModel):
    """What a frame shows; `certain` is set when the best card leads by at least the configured margin."""

    corners: list[tuple[float, float]] | None
    candidates: list[CandidateView]
    margin: float
    certain: bool


def name_check(state) -> NameCheck | None:
    """A fresh name check for one scan session or one photo, sharing the app's name reader; None when OCR is off."""
    reader = getattr(state, "name_reader", None)
    if reader is None:
        return None
    return NameCheck(reader, settings.recognition_min_margin, settings.ocr_min_similarity,
                     settings.ocr_strong_similarity)


@router.post("/recognition")
async def recognise_image(request: Request, _: CurrentUser, session: DatabaseSession) -> RecognitionView:
    """Recognises the card in one camera frame, sent as a JPEG or PNG body of at most MAX_IMAGE_BYTES."""
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=413, detail="recognition.tooLarge")
    frame = await run_in_threadpool(decode_image, bytes(data))
    if frame is None:
        raise HTTPException(status_code=400, detail="recognition.unreadable")
    result = await run_in_threadpool(recognise, session, request.app.state.embedder, frame,
                                     name_check(request.app.state))
    return RecognitionView(
        corners=result.corners,
        candidates=[CandidateView(**candidate.__dict__) for candidate in result.candidates],
        margin=result.margin,
        certain=bool(result.candidates) and result.margin >= settings.recognition_min_margin,
    )
