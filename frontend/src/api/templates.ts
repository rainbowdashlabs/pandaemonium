import {request} from './client'

/** A rectangle on the sheet in millimetres from the top left corner. */
export interface SheetRect {
    x: number
    y: number
    width: number
    height: number
}

export interface SheetMarker {
    id: number
    rect: SheetRect
    cells: number[][]
}

/** A printable scan sheet: size, markers with their cells, card slots, reference patches, scale bar and title position. */
export interface Sheet {
    name: 'single' | 'grid'
    width: number
    height: number
    markers: SheetMarker[]
    slots: SheetRect[]
    white: SheetRect
    grey: SheetRect
    black: SheetRect
    scale_bar: SheetRect
    title_at: [number, number]
    title_size: number
    hint_size: number
    hint_offset: number
}

export const fetchSheets = () => request<Sheet[]>('GET', '/templates')

/** The black cells of a marker as rectangles in millimetres; a hair larger, so neighbouring cells print without seams. */
export function markerCells(marker: SheetMarker): SheetRect[] {
    const size = marker.rect.width / marker.cells.length
    const cells: SheetRect[] = []
    marker.cells.forEach((row, rowIndex) => row.forEach((black, column) => {
        if (black) cells.push({x: marker.rect.x + column * size, y: marker.rect.y + rowIndex * size, width: size + 0.02, height: size + 0.02})
    }))
    return cells
}

/**
 * A document holding only the sheet, sized for A4 without page margins, for printing at 100 %.
 * The page body is clipped to the sheet, so rounding to device pixels cannot spill a blank
 * second page.
 */
export function printDocument(svg: string, landscape: boolean): string {
    const [width, height] = landscape ? [297, 210] : [210, 297]
    const page = landscape ? 'A4 landscape' : 'A4 portrait'
    return `<!doctype html><html><head><meta charset="utf-8"><style>@page { size: ${page}; margin: 0 }`
        + `html, body { margin: 0; padding: 0; width: ${width}mm; height: ${height}mm; overflow: hidden }`
        + ' svg { display: block }</style></head>'
        + `<body>${svg}</body></html>`
}
