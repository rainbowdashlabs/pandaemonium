import {describe, expect, it} from 'vitest'
import {type DeckCard, pullList} from './decks'

function line(name: string, board: DeckCard['board'], quantity: number, locations: [string | null, number][]): DeckCard {
    return {
        card: {oracle_id: name, name, mana_cost: '', mana_value: 0, type_line: '', color_identity: [], image_normal: null,
            image_art_crop: null, price_eur: null},
        board, quantity,
        ownership: {status: 'owned', owned: 0, other_decks: [], locations},
    }
}

describe('pullList', () => {
    it('takes copies location by location and lists what is missing', () => {
        const result = pullList([
            line('Sol Ring', 'main', 2, [['Box', 1], [null, 3]]),
            line('Forest', 'main', 3, [['Binder', 1]]),
            line('Bolt', 'maybe', 1, [['Box', 1]]),
            line('Forest', 'side', 1, [['Binder', 1]]),
        ])
        expect(result.stops).toEqual([
            {location: 'Binder', cards: [{name: 'Forest', quantity: 1}]},
            {location: 'Box', cards: [{name: 'Sol Ring', quantity: 1}]},
            {location: null, cards: [{name: 'Sol Ring', quantity: 1}]},
        ])
        expect(result.missing).toEqual([{name: 'Forest', quantity: 3}])
    })
})
