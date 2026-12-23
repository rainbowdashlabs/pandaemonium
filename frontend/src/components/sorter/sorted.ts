import {takeOneCopy} from '../../api/collection'
import {untickCard} from '../../api/deckChecks'
import {placePicked, type Placement, type SortedCard} from '../../api/sorter'

/**
 * Whether a sorted card can be taken back: it was booked into the collection or ticked for a deck
 * check. A card booked into a deck is not, as the deck page handles its cards.
 */
export function canUndo(card: SortedCard): boolean {
    return card.card !== null && (card.entry_id !== null || card.check_id !== null)
}

/** What undoing a sorted card calls; the API by default, replaceable in tests. */
export interface UndoCalls {
    takeOne: (entryId: number) => Promise<unknown>
    untick: (checkId: number, oracleId: string) => Promise<unknown>
}

const API: UndoCalls = {takeOne: takeOneCopy, untick: untickCard}

/** How undoing a sorted card went: whether any part of it was done, and what failed, if anything. */
export interface UndoResult {
    done: boolean
    failure: unknown
}

/**
 * Takes a sorted card back: its tick off the deck check that counted it, then its copy out of the
 * entry it lies in now. The card itself stays in its bin, to be taken out by hand. `done` once a
 * part has gone through, so the page never offers a second undo that would take another copy.
 */
export async function undoSorted(card: SortedCard, calls: UndoCalls = API): Promise<UndoResult> {
    let done = false
    try {
        if (card.check_id !== null && card.card) {
            await calls.untick(card.check_id, card.card.oracle_id)
            done = true
        }
        if (card.entry_id !== null) {
            await calls.takeOne(card.entry_id)
            done = true
        }
        return {done, failure: null}
    } catch (failure) {
        return {done, failure}
    }
}

/** Where a card picked from the review list goes by a plan: the location to book it to, and its bin when the plan placed it. */
export interface PickedPlace {
    locationId: number | null
    placement: Placement | null
}

/**
 * The place of a card picked from the review list while the sorter sorts by a plan: the plan's
 * bin for it, booked to that bin's location if it has one. Without a plan, or when the plan cannot
 * place it, the review's own location, and the failure goes to `failed`.
 */
export async function pickedPlace(planId: number | null | undefined, oracleId: string, printingId: string | null, foil: boolean,
                                  fallback: number | null, failed: (failure: unknown) => void = () => {},
                                  place = placePicked): Promise<PickedPlace> {
    if (!planId) return {locationId: fallback, placement: null}
    try {
        const placement = await place(planId, oracleId, printingId, foil)
        return {locationId: placement.location_id ?? fallback, placement}
    } catch (failure) {
        failed(failure)
        return {locationId: fallback, placement: null}
    }
}
