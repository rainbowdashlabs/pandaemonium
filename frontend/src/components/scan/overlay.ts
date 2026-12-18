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

/** A part of the frame, as shares of its width and height (0 to 1). */
export interface Crop {
    x: number
    y: number
    width: number
    height: number
}

export const WHOLE_FRAME: Crop = {x: 0, y: 0, width: 1, height: 1}
/** How much room the crop leaves around the slots, as a share of their extent on each side. */
export const CROP_MARGIN = 0.08
/** How far an edge of a new crop must move, as a share of the frame, before the shown crop follows. */
export const CROP_SETTLE = 0.04

/**
 * The part of a `width` × `height` frame the slots lie in, widened by CROP_MARGIN of their extent
 * on every side and kept within the frame; the whole frame without slots.
 */
export function slotsCrop(corners: [number, number][][], width: number, height: number): Crop {
    const points = corners.flat()
    if (!points.length || width <= 0 || height <= 0) return WHOLE_FRAME
    const xs = points.map(([x]) => x / width)
    const ys = points.map(([, y]) => y / height)
    const [left, right, top, bottom] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)]
    const padX = (right - left) * CROP_MARGIN
    const padY = (bottom - top) * CROP_MARGIN
    const x = Math.max(0, left - padX)
    const y = Math.max(0, top - padY)
    return {x, y, width: Math.min(1, right + padX) - x, height: Math.min(1, bottom + padY) - y}
}

/** The crop to show: the new one once one of its edges has moved by CROP_SETTLE or more, else the one shown, so the picture does not jitter. */
export function settledCrop(shown: Crop, next: Crop): Crop {
    const edges = (crop: Crop) => [crop.x, crop.y, crop.x + crop.width, crop.y + crop.height]
    const current = edges(shown)
    return edges(next).some((edge, index) => Math.abs(edge - current[index]) >= CROP_SETTLE) ? next : shown
}

/** Where the whole frame lies when its crop is shown: the box's height and the frame's size and offset within it, in CSS pixels. */
export interface Framing {
    height: number
    frameWidth: number
    frameHeight: number
    left: number
    top: number
}

/**
 * How to show the `crop` of a `width` × `height` frame in a box `boxWidth` wide and at most
 * `maxHeight` high: the crop fills the box's width, or its height when that would be too tall,
 * centred across; the whole frame is scaled and shifted so the crop lands in the box.
 */
export function cropFraming(boxWidth: number, maxHeight: number, width: number, height: number, crop: Crop): Framing {
    let frameWidth = boxWidth / crop.width
    let frameHeight = frameWidth * height / width
    let shown = crop.height * frameHeight
    if (shown > maxHeight) {
        const factor = maxHeight / shown
        frameWidth *= factor
        frameHeight *= factor
        shown = maxHeight
    }
    const across = (boxWidth - crop.width * frameWidth) / 2
    return {height: shown, frameWidth, frameHeight, left: across - crop.x * frameWidth, top: -crop.y * frameHeight}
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
