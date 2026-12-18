from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select

from db.cards import Card
from services.builder import BuildRejected, Pick, build
from services.card_list import MatchedLine
from services.collection import MAX_QUANTITY
from services.decks import add_lines, deck_lines
from services.ids import as_uuid
from web.auth import CurrentUser, DatabaseSession
from web.cards import CardSummary
from web.decks import TARGETS, DeckDetail, deck_detail, own_or_404

router = APIRouter(tags=["builder"])

Color = Annotated[str, StringConstraints(pattern="^[WUBRG]$")]


class BuildRequest(BaseModel):
    """`exclude` keeps cards out of the proposal; `colors` picks the colours of a deck without commander."""

    exclude: list[str] = Field(default_factory=list, max_length=500)
    colors: list[Color] | None = Field(default=None, max_length=5)
    buy_list: bool = False


class PickView(BaseModel):
    card: CardSummary
    quantity: int
    reason: str
    score: float


class ProposalView(BaseModel):
    """The proposal; `mechanics` are the deck's mechanics or, without them, those the builder derived from the start cards."""

    picks: list[PickView]
    buy: list[PickView]
    lands_target: int
    mechanics: list[str]


class ApplyLine(BaseModel):
    oracle_id: str
    quantity: int = Field(ge=1, le=MAX_QUANTITY)


class ApplyRequest(BaseModel):
    lines: list[ApplyLine] = Field(max_length=200)


@router.post("/decks/{deck_id}/build")
def propose(deck_id: int, body: BuildRequest, request: Request, user: CurrentUser,
            session: DatabaseSession) -> ProposalView:
    """A proposal that fills the deck from the user's collection; the deck itself stays as it is."""
    deck = own_or_404(session, user.id, deck_id)
    exclude = {parsed for value in body.exclude if (parsed := as_uuid(value))}
    try:
        proposal = build(session, deck, deck_lines(session, deck), TARGETS, request.app.state.text_embedder.name,
                         exclude, body.colors, body.buy_list)
    except BuildRejected as rejected:
        raise HTTPException(status_code=400, detail=str(rejected))
    return ProposalView(picks=[_pick(pick) for pick in proposal.picks], buy=[_pick(pick) for pick in proposal.buy],
                        lands_target=proposal.lands_target, mechanics=proposal.mechanics)


def _pick(pick: Pick) -> PickView:
    return PickView(card=CardSummary.of(pick.card), quantity=pick.quantity, reason=pick.reason, score=pick.score)


@router.post("/decks/{deck_id}/build/apply")
def apply(deck_id: int, body: ApplyRequest, user: CurrentUser, session: DatabaseSession) -> DeckDetail:
    """Adds the chosen cards of a proposal to the main deck."""
    deck = own_or_404(session, user.id, deck_id)
    lines = [MatchedLine(oracle_id=as_uuid(line.oracle_id) or "", name="", quantity=line.quantity, printing_id=None,
                         foil=False) for line in body.lines]
    known = set(session.scalars(select(Card.oracle_id).where(Card.oracle_id.in_(
        [line.oracle_id for line in lines if line.oracle_id]))))
    if any(line.oracle_id not in known for line in lines):
        raise HTTPException(status_code=404, detail="card.notFound")
    add_lines(session, deck, lines, replace=False)
    session.flush()
    return deck_detail(session, deck)
