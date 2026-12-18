import {describe, expect, it} from 'vitest'
import {guideRect, loadKeepPrinting, percent, phoneUrl, saveKeepPrinting, scanSettings, scanUrl} from './scanSocket'

describe('scan socket helpers', () => {
    it('builds the socket address from the page', () => {
        const target = {locationId: null, deckId: null, mode: 'scan'} as const
        expect(scanUrl({protocol: 'https:', host: 'cards.example'}, {...target, locationId: 3})).toBe('wss://cards.example/api/scan?location=3')
        expect(scanUrl({protocol: 'http:', host: 'localhost:5173'}, target)).toBe('ws://localhost:5173/api/scan')
        expect(scanUrl({protocol: 'http:', host: 'h'}, {...target, locationId: 2, mode: 'setup'})).toBe('ws://h/api/scan?location=2&mode=setup')
        expect(scanUrl({protocol: 'http:', host: 'h'}, {...target, mode: 'setup'})).toBe('ws://h/api/scan?mode=setup')
        expect(scanUrl({protocol: 'http:', host: 'h'}, {...target, locationId: 2, deckId: 7})).toBe('ws://h/api/scan?deck=7')
    })

    it('sets the booking by message', () => {
        expect(JSON.parse(scanSettings(true, false))).toEqual({printing: 'keep', stock: 'add', foil: 'no'})
        expect(JSON.parse(scanSettings(false, true, true))).toEqual({printing: 'none', stock: 'take', foil: 'yes'})
    })

    it('puts the guide in the centre in card proportions', () => {
        const rect = guideRect(1280, 720)
        expect(rect.height).toBeCloseTo(648)
        expect(rect.width / rect.height).toBeCloseTo(488 / 680)
        expect(rect.x + rect.width / 2).toBeCloseTo(640)
    })
})

describe('keepPrinting', () => {
    it('is off by default, remembered, and off when storage fails', () => {
        const store = new Map<string, string>()
        const storage = {getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => void store.set(key, value)}
        expect(loadKeepPrinting(storage)).toBe(false)
        saveKeepPrinting(true, storage)
        expect(loadKeepPrinting(storage)).toBe(true)
        const broken = {getItem: () => { throw new Error('blocked') }, setItem: () => { throw new Error('blocked') }}
        expect(loadKeepPrinting(broken)).toBe(false)
        expect(() => saveKeepPrinting(true, broken)).not.toThrow()
    })
})

describe('phoneUrl', () => {
    it('carries the pairing token', () => {
        expect(phoneUrl({protocol: 'https:', host: 'cards.example'}, 'a b')).toBe('wss://cards.example/api/scan/phone?pairing=a+b')
    })
})

describe('percent', () => {
    it('shows a share as a whole percentage, a dash for none', () => {
        expect(percent(0.914)).toBe('91 %')
        expect(percent(null)).toBe('–')
    })
})
