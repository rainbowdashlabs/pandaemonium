import {describe, expect, it} from 'vitest'
import {i18n} from './index'

const SOURCES = import.meta.glob(['../**/*.vue', '../**/*.ts', '!../**/*.test.ts'], {query: '?raw', import: 'default', eager: true}) as Record<string, string>
const KEY = /\bt\(\s*'([A-Za-z0-9_.-]+)'/g

describe('catalogue', () => {
    it('holds every fixed key the code asks for', () => {
        const missing: string[] = []
        let checked = 0
        for (const [file, source] of Object.entries(SOURCES)) {
            for (const match of source.matchAll(KEY)) {
                checked += 1
                if (!i18n.global.te(match[1])) missing.push(`${file}: ${match[1]}`)
            }
        }
        expect(missing).toEqual([])
        expect(checked).toBeGreaterThan(200)
    })
})
