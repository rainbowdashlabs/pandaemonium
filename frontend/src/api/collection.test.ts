import {describe, expect, it} from 'vitest'
import {canMergePrintings, isBasicLand} from './collection'

describe('isBasicLand', () => {
    it('knows basics, snow basics and Wastes', () => {
        expect(isBasicLand('Basic Land — Forest')).toBe(true)
        expect(isBasicLand('Basic Snow Land — Island')).toBe(true)
        expect(isBasicLand('Basic Land')).toBe(true)
        expect(isBasicLand('Land — Forest Island')).toBe(false)
        expect(isBasicLand('Creature — Elf Druid')).toBe(false)
    })
})

describe('canMergePrintings', () => {
    it('needs a printing and no basic land', () => {
        const card = (type_line: string) => ({type_line}) as never
        expect(canMergePrintings({printing_id: 'p', card: card('Artifact')})).toBe(true)
        expect(canMergePrintings({printing_id: null, card: card('Artifact')})).toBe(false)
        expect(canMergePrintings({printing_id: 'p', card: card('Basic Land — Plains')})).toBe(false)
    })
})
