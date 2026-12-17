import {guideRect, type PhoneSlot, type ScanSlot, shownName, type SlotStatus} from './scanSocket'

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

/**
 * Draws outlines (in frame pixels of a `width` × `height` frame) with their labels over a video
 * shown with `object-fit: contain`, and the guide frame when scanning without a sheet.
 */
export function drawOverlay(canvas: HTMLCanvasElement, video: HTMLVideoElement, outlines: Outline[], width: number,
                            height: number, guideFrame: boolean): void {
    canvas.width = video.clientWidth
    canvas.height = video.clientHeight
    const context = canvas.getContext('2d')
    if (!context) return
    context.clearRect(0, 0, canvas.width, canvas.height)
    const {x: left, y: top, scale} = containPlacement(canvas.width, canvas.height, width, height)
    const at = (x: number, y: number): [number, number] => [left + x * scale, top + y * scale]
    if (guideFrame) {
        const guide = guideRect(width, height)
        context.setLineDash([8, 8])
        context.strokeStyle = 'rgba(255, 255, 255, 0.6)'
        context.lineWidth = 2
        context.strokeRect(...at(guide.x, guide.y), guide.width * scale, guide.height * scale)
    }
    context.setLineDash([])
    context.lineWidth = 4
    context.font = '600 13px sans-serif'
    for (const {corners, color, label} of outlines) {
        context.strokeStyle = color
        context.beginPath()
        corners.forEach(([x, y], index) => index === 0 ? context.moveTo(...at(x, y)) : context.lineTo(...at(x, y)))
        context.closePath()
        context.stroke()
        if (label) drawLabel(context, label, color, at(...corners[0]))
    }
}

/** A card name on a dark tag at the top left corner of its slot. */
function drawLabel(context: CanvasRenderingContext2D, label: string, color: string, [x, y]: [number, number]) {
    const width = context.measureText(label).width + 10
    context.fillStyle = 'rgba(0, 0, 0, 0.7)'
    context.fillRect(x, y, width, 20)
    context.fillStyle = color
    context.fillText(label, x + 5, y + 14)
}

/** The outlines of the slots the phone sees, coloured like `slotOutlines`, labelled with the card name on a sheet. */
export function phoneOutlines(slots: PhoneSlot[], onSheet: boolean): Outline[] {
    return slots.flatMap(slot => slot.corners ? [{
        corners: slot.corners,
        color: SLOT_COLORS[slot.status],
        label: onSheet && slot.status !== 'empty' && slot.status !== 'moving' ? slot.name : null,
    }] : [])
}
