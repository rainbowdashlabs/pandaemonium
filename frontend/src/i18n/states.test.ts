import {describe, expect, it} from 'vitest'
import {i18n} from './index'

const STATES = {
    'scan.slotStatus': ['empty', 'moving', 'seen', 'counted', 'review'],
}

describe('catalogue', () => {
    it('holds a text for every value the pages look up by a computed key', () => {
        const missing = Object.entries(STATES).flatMap(([prefix, values]) =>
            values.map(value => `${prefix}.${value}`).filter(key => !i18n.global.te(key)))
        expect(missing).toEqual([])
    })
})
