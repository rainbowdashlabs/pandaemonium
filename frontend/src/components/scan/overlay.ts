import {type ScanSlot, shownName, type SlotStatus} from './scanSocket'

/** Where a picture of the given size appears inside a box with `object-fit: contain`. */
export interface Placement {
    x: number
    y: number
    scale: number
}

/** The placement of a `width` × `height` picture shown with `object-fit: contain` in a `boxWidth` × `boxHeight` box: centred, scaled to fit. */
export function containPlacement(boxWidth: number, boxHeight: number, width: number, height: number): Placement {
    const scale = Math.min(boxWidth / width, boxHeight / height)
    return {x: (boxWidth - width * scale) / 2, y: (boxHeight - height * scale) / 2, scale}
}

/** An outline to draw over the video, in frame pixels. */
export interface Outline {
    corners: [number, number][]
    color: string
    label: string | null
}

const SLOT_COLORS: Record<SlotStatus, string> = {
    empty: 'rgba(255, 255, 255, 0.35)',
    moving: 'rgba(255, 255, 255, 0.6)',
    seen: '#ffffff',
    counted: '#22c55e',
    review: '#f59e0b',
}

/** The outlines of the slots in view, coloured by status; on a sheet each occupied slot is labelled with its best card. */
export function slotOutlines(slots: ScanSlot[], onSheet: boolean): Outline[] {
    return slots.flatMap(slot => slot.corners ? [{
        corners: slot.corners,
        color: SLOT_COLORS[slot.status],
        label: onSheet && slot.status !== 'empty' && slot.status !== 'moving' && slot.best ? shownName(slot.best) : null,
    }] : [])
}
