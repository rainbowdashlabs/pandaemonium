import {describe, expect, it} from 'vitest'
import {containPlacement, slotOutlines} from './overlay'
import type {ScanCard, ScanSlot} from './scanSocket'

describe('containPlacement', () => {
    it('fills a box of the same shape', () => {
        expect(containPlacement(960, 540, 1600, 900)).toEqual({x: 0, y: 0, scale: 0.6})
    })

    it('centres a 4:3 picture in a 16:9 box', () => {
        expect(containPlacement(1600, 900, 1200, 900)).toEqual({x: 200, y: 0, scale: 1})
    })

    it('centres a wide picture in a tall box', () => {
        expect(containPlacement(1000, 1000, 1000, 500)).toEqual({x: 0, y: 250, scale: 1})
    })
})

const CORNERS: [number, number][] = [[0, 0], [10, 0], [10, 14], [0, 14]]
const ELVES: ScanCard = {oracle_id: 'o', name: 'Llanowar Elves', similarity: 0.9, printing_id: 'p', set_code: 'm19', image_normal: null, basic_land: false, printed_name: null}

describe('slotOutlines', () => {
    const slots: ScanSlot[] = [
        {corners: CORNERS, status: 'counted', best: ELVES},
        {corners: CORNERS, status: 'empty', best: null},
        {corners: CORNERS, status: 'review', best: ELVES},
        {corners: null, status: 'seen', best: ELVES},
    ]

    it('colours slots by status and labels occupied ones on a sheet', () => {
        const outlines = slotOutlines(slots, true)
        expect(outlines.map(outline => outline.color)).toEqual(['#22c55e', 'rgba(255, 255, 255, 0.35)', '#f59e0b'])
        expect(outlines.map(outline => outline.label)).toEqual(['Llanowar Elves', null, 'Llanowar Elves'])
    })

    it('labels a German printing with its printed name', () => {
        const german = {...ELVES, printed_name: 'Elfen von Llanowar'}
        expect(slotOutlines([{corners: CORNERS, status: 'seen', best: german}], true)[0].label).toBe('Elfen von Llanowar')
    })

    it('does not label the card held up without a sheet', () => {
        expect(slotOutlines(slots.slice(0, 1), false)[0].label).toBeNull()
    })
})
