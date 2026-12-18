import {describe, expect, it} from 'vitest'
import {groupPicks, type Pick} from './builder'

function pick(name: string, reason: string): Pick {
    return {card: {oracle_id: name, name, mana_cost: '', mana_value: 0, type_line: '', color_identity: [], image_normal: null,
        image_art_crop: null, price_eur: null}, quantity: 1, reason, score: 0}
}

describe('groupPicks', () => {
    it('puts roles first and basic lands last, keeping the order within a group', () => {
        const groups = groupPicks([pick('Forest', 'basic'), pick('Elf', 'mechanic'), pick('Growth', 'role:ramp'),
            pick('Bear', 'synergy'), pick('Bolt', 'role:removal'), pick('Elf 2', 'mechanic')])
        expect(groups.map(group => [group.reason, group.picks.map(item => item.card.name)])).toEqual([
            ['role:ramp', ['Growth']], ['role:removal', ['Bolt']], ['mechanic', ['Elf', 'Elf 2']], ['synergy', ['Bear']],
            ['basic', ['Forest']],
        ])
    })
})
