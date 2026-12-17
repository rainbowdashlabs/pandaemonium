import {describe, expect, it} from 'vitest'
import {containPlacement, cropFraming, phoneOutlines, settledCrop, slotOutlines, slotsCrop, WHOLE_FRAME} from './overlay'
import type {ScanCard, ScanSlot} from './scanSocket'

const NO_DETAILS = {candidates: [], margin: 0, read_name: null, read_confidence: null, name_similarity: null,
    read_collector: null, printing_read: false}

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
        {corners: CORNERS, status: 'counted', best: ELVES, details: NO_DETAILS},
        {corners: CORNERS, status: 'empty', best: null, details: NO_DETAILS},
        {corners: CORNERS, status: 'review', best: ELVES, details: NO_DETAILS},
        {corners: null, status: 'seen', best: ELVES, details: NO_DETAILS},
    ]

    it('colours slots by status and labels occupied ones on a sheet', () => {
        const outlines = slotOutlines(slots, true)
        expect(outlines.map(outline => outline.color)).toEqual(['#22c55e', 'rgba(255, 255, 255, 0.35)', '#f59e0b'])
        expect(outlines.map(outline => outline.label)).toEqual(['Llanowar Elves', null, 'Llanowar Elves'])
    })

    it('labels a German printing with its printed name', () => {
        const german = {...ELVES, printed_name: 'Elfen von Llanowar'}
        expect(slotOutlines([{corners: CORNERS, status: 'seen', best: german, details: NO_DETAILS}], true)[0].label).toBe('Elfen von Llanowar')
    })

    it('does not label the card held up without a sheet', () => {
        expect(slotOutlines(slots.slice(0, 1), false)[0].label).toBeNull()
    })
})

describe('phoneOutlines', () => {
    it('colours like the page and labels cards on a sheet only', () => {
        const slots = [{corners: CORNERS, status: 'counted' as const, name: 'Sol Ring'},
            {corners: CORNERS, status: 'moving' as const, name: 'Sol Ring'}, {corners: null, status: 'seen' as const, name: 'x'}]
        expect(phoneOutlines(slots, true).map(outline => [outline.color, outline.label])).toEqual([['#22c55e', 'Sol Ring'],
            ['rgba(255, 255, 255, 0.6)', null]])
        expect(phoneOutlines(slots, false)[0].label).toBeNull()
    })
})

describe('camera field crop', () => {
    it('crops to the slots with a margin, within the frame', () => {
        const crop = slotsCrop([[[200, 100], [600, 100], [600, 700], [200, 700]]], 1000, 1000)
        expect(crop.x).toBeCloseTo(0.168)
        expect(crop.y).toBeCloseTo(0.052)
        expect(crop.width).toBeCloseTo(0.464)
        expect(crop.height).toBeCloseTo(0.696)
        expect(slotsCrop([[[0, 0], [1000, 0], [1000, 1000], [0, 1000]]], 1000, 1000)).toEqual(WHOLE_FRAME)
        expect(slotsCrop([], 1000, 1000)).toBe(WHOLE_FRAME)
    })

    it('follows a new crop only once it has moved far enough', () => {
        const shown = {x: 0.2, y: 0.1, width: 0.5, height: 0.7}
        expect(settledCrop(shown, {...shown, x: 0.21})).toBe(shown)
        const moved = {...shown, x: 0.3}
        expect(settledCrop(shown, moved)).toBe(moved)
    })

    it('fills the width, or the height when that would be too tall, with the crop in view', () => {
        const wide = cropFraming(800, 1000, 1000, 1000, {x: 0.25, y: 0.25, width: 0.5, height: 0.5})
        expect(wide).toEqual({height: 800, frameWidth: 1600, frameHeight: 1600, left: -400, top: -400})
        const tall = cropFraming(800, 400, 1000, 1000, {x: 0.25, y: 0.25, width: 0.5, height: 0.5})
        expect(tall).toEqual({height: 400, frameWidth: 800, frameHeight: 800, left: 0, top: -200})
    })
})
