import {describe, expect, it} from 'vitest'
import {binPlace, binsBody, conditionBody, emptyBins, newCondition, sorterWatchUrl} from './sorter'
import {sorterName} from '../components/sorter/sorterName'

describe('sorter', () => {
    it('places bins back row first, column 0 farthest from the home switch', () => {
        expect([0, 2, 3, 5].map(binPlace)).toEqual([{row: 0, column: 0}, {row: 0, column: 2}, {row: 1, column: 0}, {row: 1, column: 2}])
    })

    it('sends only the fields a condition kind takes', () => {
        const changed = {...newCondition('colours'), word: 'Land', min: 3}
        expect(conditionBody(changed)).toEqual({kind: 'colours', mode: 'includes', colours: ['G'], identity: false})
        expect(conditionBody({kind: 'type', word: 'Elf', colours: ['G']})).toEqual({kind: 'type', word: 'Elf'})
    })

    it('sends the bins keyed by number with trimmed labels', () => {
        const bins = emptyBins()
        bins[1] = {bin: 1, label: ' Länder ', location_id: 4, rules: [{conditions: [{kind: 'type', word: 'Land', min: 1}]}]}
        const body = binsBody(bins)
        expect(Object.keys(body)).toEqual(['0', '1', '2', '3', '4', '5'])
        expect(body['1']).toEqual({label: 'Länder', location_id: 4, rules: [{conditions: [{kind: 'type', word: 'Land'}]}]})
    })

    it('watches over the page origin and names unnamed sorters by number', () => {
        expect(sorterWatchUrl({protocol: 'https:', host: 'cards.example'})).toBe('wss://cards.example/api/sorter/watch')
        expect(sorterName({name: ''}, 1)).toBe('Sortierer 2')
        expect(sorterName({name: 'Keller'}, 0)).toBe('Keller')
    })
})
