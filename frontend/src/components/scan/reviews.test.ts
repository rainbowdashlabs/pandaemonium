import {describe, expect, it} from 'vitest'
import {placeOf, type Review, ReviewBoard} from './reviews'

function review(id: string, place: Review['place']): Review {
    return {id, captureId: null, candidates: [], locationId: null, deckId: null, place}
}

describe('placeOf', () => {
    it('names free scans, the single sheet and grid slots', () => {
        expect(placeOf(false, 1, 0)).toBe('free')
        expect(placeOf(true, 1, 0)).toBe('sheet')
        expect(placeOf(true, 6, 2)).toBe(3)
    })
})

describe('ReviewBoard', () => {
    it('updates the review of a card that still lies there', () => {
        const board = new ReviewBoard()
        let open = board.add([], review('a', 1)).reviews
        open = board.add(open, review('b', 2)).reviews
        const added = board.add(open, review('c', 1))
        expect(added.reviews.map(other => other.id)).toEqual(['b', 'c'])
        expect(added.replaced?.id).toBe('a')
    })

    it('adds a new review once the place was empty', () => {
        const board = new ReviewBoard()
        let open = board.add([], review('a', 'sheet')).reviews
        board.see([{place: 'sheet', status: 'empty'}])
        const added = board.add(open, review('b', 'sheet'))
        expect(added.reviews.map(other => other.id)).toEqual(['b', 'a'])
        expect(added.replaced).toBeNull()
    })

    it('adds a review again after the open one was answered', () => {
        const board = new ReviewBoard()
        board.add([], review('a', 'free'))
        expect(board.add([], review('b', 'free')).reviews.map(other => other.id)).toEqual(['b'])
    })
})
