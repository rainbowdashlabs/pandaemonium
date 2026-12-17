import {describe, expect, it} from 'vitest'
import type {DeckCard} from '../../api/decks'
import {fold, matchesSearch, searchWords} from './deckSearch'

const HUNGER = {
    card: {name: 'Untamed Hunger', type_line: 'Enchantment — Aura'},
    printed_names: ['Ungezähmter Hunger'],
} as unknown as DeckCard

describe('deck search', () => {
    it('folds case, umlauts and German spellings like the card search', () => {
        expect(fold('Ungezähmter HUNGER')).toBe('ungezahmter hunger')
        expect(fold('ungezaehmt')).toBe(fold('Ungezähmt'))
        expect(fold('Straße')).toBe('strasse')
        expect(fold('Éowyn')).toBe('eowyn')
    })

    it('finds a card by parts of its words in any order, in any of its names or its type line', () => {
        for (const text of ['unge hun', 'hunger unge', 'UNTAMED', 'aura', 'ungezaehmt']) {
            expect(matchesSearch(HUNGER, searchWords(text))).toBe(true)
        }
        expect(matchesSearch(HUNGER, searchWords('hunger elf'))).toBe(false)
    })
})
