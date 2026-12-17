import {describe, expect, it} from 'vitest'
import {guideRect, scanUrl} from './scanSocket'

describe('scan socket helpers', () => {
    it('builds the socket address from the page', () => {
        expect(scanUrl({protocol: 'https:', host: 'cards.example'}, 3)).toBe('wss://cards.example/api/scan?location=3')
        expect(scanUrl({protocol: 'http:', host: 'localhost:5173'}, null)).toBe('ws://localhost:5173/api/scan')
        expect(scanUrl({protocol: 'http:', host: 'h'}, 2, 'setup')).toBe('ws://h/api/scan?location=2&mode=setup')
    })

    it('puts the guide in the centre in card proportions', () => {
        const rect = guideRect(1280, 720)
        expect(rect.height).toBeCloseTo(648)
        expect(rect.width / rect.height).toBeCloseTo(488 / 680)
        expect(rect.x + rect.width / 2).toBeCloseTo(640)
    })
})
