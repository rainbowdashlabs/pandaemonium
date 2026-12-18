import {describe, expect, it} from 'vitest'
import {RETRY_MAX_MS, retryDelay} from './retry'

describe('retry delay', () => {
    it('doubles from one second up to the longest wait', () => {
        expect([0, 1, 2, 3].map(retryDelay)).toEqual([1000, 2000, 4000, 8000])
        expect(retryDelay(5)).toBe(RETRY_MAX_MS)
        expect(retryDelay(40)).toBe(RETRY_MAX_MS)
    })
})
