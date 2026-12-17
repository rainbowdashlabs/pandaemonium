import {describe, expect, it} from 'vitest'
import {containPlacement} from './overlay'

describe('containPlacement', () => {
    it('fills a box of the same shape', () => {
        expect(containPlacement(960, 540, 1600, 900)).toEqual({x: 0, y: 0, scale: 0.6})
    })

    it('centres a 4:3 picture in a 16:9 box', () => {
        expect(containPlacement(1600, 900, 1200, 900)).toEqual({x: 200, y: 0, scale: 1})
    })

    it('centres a wide picture in a tall box', () => {
        expect(containPlacement(1000, 1000, 1000, 500)).toEqual({x: 0, y: 250, scale: 1})
    })
})
