import {describe, expect, it} from 'vitest'
import {cardsPrice, deckPrice, formatEuro} from './prices'

describe('prices', () => {
    it('formats euros the German way', () => {
        expect(formatEuro(1234.5).replace(/\s/g, ' ')).toBe('1.234,50 €')
    })

    it('prices the commander and main deck and the copies still missing', () => {
        const lines = [
            {card: {oracle_id: 'ring', price_eur: 1.5}, board: 'main', quantity: 2, ownership: {owned: 1}},
            {card: {oracle_id: 'ring', price_eur: 1.5}, board: 'side', quantity: 4, ownership: {owned: 1}},
            {card: {oracle_id: 'boss', price_eur: 10}, board: 'commander', quantity: 1, ownership: {owned: 1}},
            {card: {oracle_id: 'odd', price_eur: null}, board: 'main', quantity: 1, ownership: {owned: 0}},
        ]
        expect(deckPrice(lines)).toEqual({total: 13, missing: 1.5})
    })

    it('sums single copies', () => {
        expect(cardsPrice([{price_eur: 2}, {price_eur: null}, {price_eur: 0.5}])).toBe(2.5)
    })
})
