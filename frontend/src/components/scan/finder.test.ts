import {describe, expect, it} from 'vitest'
import type {CardSummary, Printing} from '../../api/cards'
import {asScanned, needsPrinting} from './finder'

const RING: CardSummary = {oracle_id: 'o', name: 'Sol Ring', mana_cost: '{1}', mana_value: 1, type_line: 'Artifact',
    color_identity: [], image_normal: 'card.jpg', image_art_crop: null, price_eur: null}
const GERMAN: Printing = {scryfall_id: 'p', set_code: 'c21', set_name: 'Commander 2021', collector_number: '263',
    image_normal: 'de.jpg', lang: 'de', printed_name: 'Sol-Ring', price_eur: null,
    price_eur_foil: null, price_usd: null, price_usd_foil: null}

describe('needsPrinting', () => {
    it('asks for a printing when printings are kept or for a basic land', () => {
        expect(needsPrinting(false, 'Artifact')).toBe(false)
        expect(needsPrinting(true, 'Artifact')).toBe(true)
        expect(needsPrinting(false, 'Basic Land — Island')).toBe(true)
    })
})

describe('asScanned', () => {
    it('takes set, image and printed name from the chosen printing', () => {
        expect(asScanned(RING, GERMAN)).toMatchObject({printing_id: 'p', set_code: 'c21', image_normal: 'de.jpg',
            printed_name: 'Sol-Ring', basic_land: false})
    })

    it('keeps the card image without a printing', () => {
        expect(asScanned(RING, null)).toMatchObject({printing_id: '', image_normal: 'card.jpg', printed_name: null})
    })
})
