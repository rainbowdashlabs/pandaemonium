import {describe, expect, it} from 'vitest'
import {placeOf, type Review, ReviewBoard} from './reviews'

function review(id: string, place: Review['place']): Review {
    return {id, candidates: [], locationId: null, deckId: null, place}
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
        let open = board.add([], review('a', 1))
        open = board.add(open, review('b', 2))
        open = board.add(open, review('c', 1))
        expect(open.map(other => other.id)).toEqual(['b', 'c'])
    })

    it('adds a new review once the place was empty', () => {
        const board = new ReviewBoard()
        let open = board.add([], review('a', 'sheet'))
        board.see([{place: 'sheet', status: 'empty'}])
        open = board.add(open, review('b', 'sheet'))
        expect(open.map(other => other.id)).toEqual(['b', 'a'])
    })

    it('adds a review again after the open one was answered', () => {
        const board = new ReviewBoard()
        board.add([], review('a', 'free'))
        expect(board.add([], review('b', 'free')).map(other => other.id)).toEqual(['b'])
    })
})
