import {describe, expect, it} from 'vitest'
import {phonePageUrl, targetMessage, watchUrl} from './pairing'

describe('pairing addresses', () => {
    it('builds the phone page and the watching socket', () => {
        expect(phonePageUrl({origin: 'https://cards.example'}, 'ab_c')).toBe('https://cards.example/handy/ab_c')
        expect(watchUrl({protocol: 'https:', host: 'cards.example'}, 'ab_c')).toBe('wss://cards.example/api/scan/watch?pairing=ab_c')
    })

    it('sets a location or a deck as target', () => {
        expect(JSON.parse(targetMessage(3, null))).toEqual({target: {location: 3, deck: null}})
        expect(JSON.parse(targetMessage(3, 7))).toEqual({target: {location: null, deck: 7}})
    })
})
