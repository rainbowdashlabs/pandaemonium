import {describe, expect, it} from 'vitest'
import {splitSymbols, symbolUrl} from './symbols'

describe('symbols', () => {
    it('splits text into symbols and plain text', () => {
        expect(splitSymbols('{T}: Add {C}{C}.')).toEqual([
            {text: '{T}', symbol: true}, {text: ': Add ', symbol: false},
            {text: '{C}', symbol: true}, {text: '{C}', symbol: true}, {text: '.', symbol: false},
        ])
    })

    it('names hybrid and phyrexian symbols as Scryfall does', () => {
        expect(symbolUrl('{W/U}')).toBe('https://svgs.scryfall.io/card-symbols/WU.svg')
        expect(symbolUrl('{G/W/P}')).toBe('https://svgs.scryfall.io/card-symbols/GWP.svg')
    })
})
