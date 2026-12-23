import {describe, expect, it, vi} from 'vitest'
import type {SortedCard} from '../../api/sorter'
import {canUndo, pickedPlace, undoSorted} from './sorted'
import {conditionProblem, planValid} from './planCheck'
import {emptyBins, newCondition} from '../../api/sorter'

const ELVES = {oracle_id: 'elves', name: 'Llanowar Elves'}

function sorted(fields: Partial<SortedCard>): SortedCard {
    return {seq: 1, bin: 5, review: false, card: ELVES, foil: false, foil_source: null, problem: null, entry_id: null,
        location_id: null, check_id: null, deck_id: null, ...fields}
}

describe('undoing a sorted card', () => {
    it('takes the copy out and the tick off, and offers nothing for a deck or a review card', async () => {
        const calls = {takeOne: vi.fn(() => Promise.resolve()), untick: vi.fn(() => Promise.resolve())}
        await undoSorted(sorted({entry_id: 7, check_id: 3}), calls)
        expect(calls.takeOne).toHaveBeenCalledWith(7)
        expect(calls.untick).toHaveBeenCalledWith(3, 'elves')
        expect(canUndo(sorted({entry_id: 7}))).toBe(true)
        expect(canUndo(sorted({check_id: 3}))).toBe(true)
        expect(canUndo(sorted({deck_id: 2}))).toBe(false)
        expect(canUndo(sorted({review: true, card: null}))).toBe(false)
    })
})

describe('a partly failed undo', () => {
    it('counts as done once the tick is off, so no second copy is taken, and as not done when nothing went through', async () => {
        const takeOne = vi.fn(() => Promise.reject(new Error('collection.notFound')))
        const half = await undoSorted(sorted({entry_id: 7, check_id: 3}), {takeOne, untick: vi.fn(() => Promise.resolve())})
        expect(half.done).toBe(true)
        expect(half.failure).toBeInstanceOf(Error)
        const none = await undoSorted(sorted({entry_id: 7, check_id: 3}),
            {takeOne: vi.fn(() => Promise.resolve()), untick: vi.fn(() => Promise.reject(new Error('deckCheck.finished')))})
        expect(none.done).toBe(false)
        const whole = await undoSorted(sorted({entry_id: 7}), {takeOne: vi.fn(() => Promise.resolve()), untick: vi.fn()})
        expect(whole).toEqual({done: true, failure: null})
    })
})

describe('placing a picked card', () => {
    it('books to the bin location by the plan, and to the review location without one or when it fails', async () => {
        const place = vi.fn(() => Promise.resolve({bin: 2, label: 'Elfen', location_id: 9}))
        expect(await pickedPlace(4, 'elves', null, false, 1, undefined, place)).toEqual({locationId: 9,
            placement: {bin: 2, label: 'Elfen', location_id: 9}})
        expect(await pickedPlace(null, 'elves', null, false, 1, undefined, place)).toEqual({locationId: 1, placement: null})
        const failed = vi.fn()
        expect(await pickedPlace(4, 'elves', null, false, 1, failed, () => Promise.reject(new Error('plan.notFound'))))
            .toEqual({locationId: 1, placement: null})
        expect(failed).toHaveBeenCalled()
    })
})

describe('checking a plan', () => {
    const known = {locations: new Set([1]), decks: new Set([2]), checks: new Set([3])}

    it('marks empty fields, wrong ranges and ids that are gone', () => {
        expect(conditionProblem(newCondition('set'), known)).toBe('missing')
        expect(conditionProblem(newCondition('deck'), known)).toBe('missing')
        expect(conditionProblem({kind: 'deck_check', check_id: 8}, known)).toBe('gone')
        expect(conditionProblem({kind: 'location', location_id: 1}, known)).toBeNull()
        expect(conditionProblem({kind: 'price', min: 5, max: 1}, known)).toBe('range')
        expect(conditionProblem({kind: 'colours', mode: 'exact', colours: []}, known)).toBe('missing')
        expect(conditionProblem({kind: 'colours', mode: 'colourless', colours: []}, known)).toBeNull()
        expect(conditionProblem({kind: 'type', word: '  '}, known)).toBe('missing')
    })

    it('saves only a named plan without problems', () => {
        const bins = emptyBins()
        expect(planValid('Mein Plan', bins, known)).toBe(true)
        expect(planValid(' ', bins, known)).toBe(false)
        bins[1].rules.push({conditions: [newCondition('set')]})
        expect(planValid('Mein Plan', bins, known)).toBe(false)
        bins[1].rules = []
        bins[4].location_id = 99
        expect(planValid('Mein Plan', bins, known)).toBe(false)
    })
})
