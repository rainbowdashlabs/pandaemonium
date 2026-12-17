import {describe, expect, it} from 'vitest'
import {markerCells, printDocument} from './templates'

describe('templates', () => {
    it('turns black marker cells into millimetre rectangles', () => {
        const cells = markerCells({id: 0, rect: {x: 10, y: 20, width: 6, height: 6}, cells: [[1, 0], [0, 1]]})
        expect(cells.map(cell => [cell.x, cell.y])).toEqual([[10, 20], [13, 23]])
    })

    it('prints on A4 without margins in the sheet orientation', () => {
        expect(printDocument('<svg/>', true)).toContain('size: A4 landscape; margin: 0')
        expect(printDocument('<svg/>', false)).toContain('size: A4 portrait')
        expect(printDocument('<svg/>', true)).toContain('width: 297mm; height: 210mm; overflow: hidden')
    })
})
