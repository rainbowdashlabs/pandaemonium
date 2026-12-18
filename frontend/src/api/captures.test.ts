import {describe, expect, it} from 'vitest'
import {captureImageUrl, formatBytes, formatShare} from './captures'

describe('capture helpers', () => {
    it('formats sizes and shares', () => {
        expect(formatBytes(512)).toBe('512 B')
        expect(formatBytes(1536)).toBe('1,5 KB')
        expect(formatBytes(5 * 1024 * 1024)).toBe('5 MB')
        expect(formatShare(0.876)).toBe('88 %')
        expect(formatShare(null)).toBe('–')
    })

    it('points at the image route', () => {
        expect(captureImageUrl('a b')).toBe('/api/captures/a%20b/image')
    })
})
