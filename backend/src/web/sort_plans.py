from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from db.engine import SessionFactory
from services.sort_plans import PlanRejected, own_plan, plan_bin_for, plan_bins, plan_view, save_plan, user_plans
from services.sorting import BINS, PlanBin, SortedCard
from web.auth import CurrentUser

router = APIRouter(tags=["sorter"])


class PlanInput(BaseModel):
    """A plan as the editor sends it: its name and up to BINS bins by number."""

    name: str = Field(max_length=80)
    bins: dict[int, PlanBin] = Field(default_factory=dict, max_length=BINS)

    @field_validator("name")
    @classmethod
    def not_blank(cls, name: str) -> str:
        name = name.strip()
        if not name:
            raise ValueError("plan.nameEmpty")
        return name


def _rejected(rejected: PlanRejected) -> HTTPException:
    status = 404 if str(rejected) == "plan.notFound" else 422
    return HTTPException(status_code=status, detail=str(rejected))


@router.get("/sort-plans")
def list_plans(user: CurrentUser) -> list[dict]:
    """The user's bin plans, each with all BINS bins (empty ones without rules)."""
    with SessionFactory() as session:
        return [plan_view(session, plan) for plan in user_plans(session, user.id)]


@router.post("/sort-plans", status_code=201)
def create_plan(plan: PlanInput, user: CurrentUser) -> dict:
    """
    Creates a bin plan. Bin 0 takes the cards to review and the last bin the rest; both take no
    rules, but each bin may have a location its cards are booked to.
    """
    try:
        with SessionFactory.begin() as session:
            return plan_view(session, save_plan(session, user.id, plan.name, plan.bins))
    except PlanRejected as rejected:
        raise _rejected(rejected) from rejected


@router.put("/sort-plans/{plan_id}")
def replace_plan(plan_id: int, plan: PlanInput, user: CurrentUser) -> dict:
    """Replaces the name and every bin of one of the user's plans."""
    try:
        with SessionFactory.begin() as session:
            return plan_view(session, save_plan(session, user.id, plan.name, plan.bins, plan_id))
    except PlanRejected as rejected:
        raise _rejected(rejected) from rejected


@router.delete("/sort-plans/{plan_id}", status_code=204)
def delete_plan(plan_id: int, user: CurrentUser) -> None:
    """Deletes one of the user's plans."""
    try:
        with SessionFactory.begin() as session:
            session.delete(own_plan(session, user.id, plan_id))
    except PlanRejected as rejected:
        raise _rejected(rejected) from rejected


class PickedCard(BaseModel):
    """A card picked by hand for a card the sorter sent to review."""

    oracle_id: str = Field(min_length=1, max_length=64)
    printing_id: str | None = Field(default=None, max_length=64)
    foil: bool = False


@router.post("/sort-plans/{plan_id}/placement")
def place_picked_card(plan_id: int, picked: PickedCard, user: CurrentUser) -> dict:
    """
    The bin a card picked from the review list belonged in by the plan, with its label and location,
    so the review list can show where to move it and book it there. Changes nothing.
    """
    try:
        with SessionFactory() as session:
            plan = own_plan(session, user.id, plan_id)
            card = SortedCard(review=False, card={"oracle_id": picked.oracle_id}, printing_id=picked.printing_id,
                              foil=picked.foil, booked=False)
            placement = plan_bin_for(session, user.id, plan.id, card)
            label = plan_bins(session, plan).get(placement.bin, PlanBin()).label
            return {"bin": placement.bin, "label": label, "location_id": placement.location_id}
    except PlanRejected as rejected:
        raise _rejected(rejected) from rejected
