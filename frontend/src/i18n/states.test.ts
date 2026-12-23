import {describe, expect, it} from 'vitest'
import {i18n} from './index'

const STATES = {
    'scan.slotStatus': ['empty', 'moving', 'seen', 'counted', 'review'],
    'sorter.states': ['starting', 'running', 'paused', 'finished', 'error', 'stopped'],
    'sorter.phases': ['homing', 'feeding', 'waiting', 'routing'],
    'sorter.sources': ['finishes', 'collector', 'gloss', 'unsure'],
    'sorter.axes': ['feed', 'field', 'sled'],
    'plans.kinds': ['deck_check', 'deck', 'location', 'duplicates', 'colours', 'type', 'rarity', 'set', 'mana_value', 'price', 'foil'],
    'plans.modes': ['exact', 'includes', 'colourless', 'multicoloured'],
    'plans.rarities': ['common', 'uncommon', 'rare', 'mythic', 'special', 'bonus'],
    'plans.problems': ['missing', 'gone', 'range'],
}

describe('catalogue', () => {
    it('holds a text for every value the pages look up by a computed key', () => {
        const missing = Object.entries(STATES).flatMap(([prefix, values]) =>
            values.map(value => `${prefix}.${value}`).filter(key => !i18n.global.te(key)))
        expect(missing).toEqual([])
    })
})
