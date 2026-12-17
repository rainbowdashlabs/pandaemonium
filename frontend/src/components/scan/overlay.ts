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
