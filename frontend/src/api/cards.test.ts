import {describe, expect, it} from 'vitest'
import {searchParams} from './cards'

describe('searchParams', () => {
    it('leaves out empty values and encodes the rest', () => {
        expect(searchParams({q: 'sol ring', tag: '', identity: undefined, limit: 40, offset: 0}))
            .toBe('q=sol+ring&limit=40&offset=0')
    })
})
