import type {ScanCard, SlotStatus} from './scanSocket'

/** Where a card to review lies: held up without a sheet, on the single sheet, or in a numbered grid slot. */
export type Place = 'free' | 'sheet' | number

/** A card the scan could not decide, waiting for a pick. */
export interface Review {
    id: string
    captureId: string | null
    candidates: ScanCard[]
    locationId: number | null
    deckId: number | null
    place: Place
}

/** The place of a slot: 'free' without a sheet, 'sheet' on the single sheet, else the slot's number from 1. */
export function placeOf(onSheet: boolean, slotCount: number, slot: number): Place {
    if (!onSheet) return 'free'
    return slotCount > 1 ? slot + 1 : 'sheet'
}

/**
 * Tracks which places still show the card of their open review. A new review for such a place
 * replaces the open one instead of piling up; once the place was empty (or a hand moved through
 * it), the next review is for another card and is added.
 */
export class ReviewBoard {
    private readonly current = new Set<Place>()

    /** Notes the slots of a frame: a place shown empty or in motion (a hand taking the card) no longer holds the card of its review. */
    see(places: { place: Place, status: SlotStatus }[]): void {
        for (const {place, status} of places) if (status === 'empty' || status === 'moving') this.current.delete(place)
    }

    /**
     * The open reviews with the new one: in place of the open review of its place if that card
     * still lies there (that review is returned as `replaced`), else first.
     */
    add(open: Review[], review: Review): { reviews: Review[], replaced: Review | null } {
        const index = this.current.has(review.place) ? open.findIndex(other => other.place === review.place) : -1
        this.current.add(review.place)
        if (index < 0) return {reviews: [review, ...open], replaced: null}
        return {reviews: open.map((other, position) => position === index ? review : other), replaced: open[index]}
    }
}
