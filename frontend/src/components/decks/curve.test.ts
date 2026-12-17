import {describe, expect, it} from 'vitest'
import {curveBars} from './curve'

describe('curveBars', () => {
    it('orders the bars, scales them to the tallest and labels 7 as 7+', () => {
        const bars = curveBars({'2': 4, '0': 0, '7': 1, '1': 2})
        expect(bars.map(bar => [bar.label, bar.count, bar.height])).toEqual([['0', 0, 0], ['1', 2, 0.5], ['2', 4, 1], ['7+', 1, 0.25]])
    })

    it('keeps an empty curve flat', () => {
        expect(curveBars({'0': 0, '1': 0}).map(bar => bar.height)).toEqual([0, 0])
    })
})
