/** A card as the scan reports it. */
export interface ScanCard {
    oracle_id: string
    name: string
    similarity: number
    printing_id: string
    set_code: string
    image_normal: string | null
}

interface FrameFields {
    corners: [number, number][] | null
    width: number
    height: number
    best: ScanCard | null
}

/** One check of the camera setup on an empty scan sheet. */
export interface SetupCheck {
    code: string
    status: 'ok' | 'warn' | 'bad' | 'info'
    params: Record<string, string | number>
}

/** The setup checks for one frame, with the outlines of the sheet's slots. */
export interface SetupMessage {
    type: 'setup'
    ready: boolean
    width: number
    height: number
    slots: [number, number][][]
    checks: SetupCheck[]
}

/** One answer of the scan socket per frame sent. */
export type ScanMessage =
    | SetupMessage
    | ({ type: 'frame' } & FrameFields)
    | ({ type: 'added', entry_id: number, quantity: number, card: ScanCard } & FrameFields)
    | ({ type: 'review', review_id: string, candidates: ScanCard[] } & FrameFields)
    | { type: 'error', detail: string }

/** The address of the scan socket on this host for a location (or none), scanning or checking the camera setup. */
export function scanUrl(location: Pick<Location, 'protocol' | 'host'>, locationId: number | null,
                        mode: 'scan' | 'setup' = 'scan'): string {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const params = new URLSearchParams()
    if (locationId !== null) params.set('location', String(locationId))
    if (mode === 'setup') params.set('mode', 'setup')
    const query = params.toString()
    return `${scheme}://${location.host}/api/scan${query ? `?${query}` : ''}`
}

/** The centre of a frame in a card's proportions, where the scan page draws its guide; the same area the backend searches when it finds no card edge. */
export function guideRect(width: number, height: number): { x: number, y: number, width: number, height: number } {
    const guideHeight = height * 0.9
    const guideWidth = guideHeight * 488 / 680
    return {x: (width - guideWidth) / 2, y: (height - guideHeight) / 2, width: guideWidth, height: guideHeight}
}

/** A short beep through the Web Audio API, for a card added without looking at the screen. */
export function beep(context: AudioContext, frequency = 880, seconds = 0.12): void {
    const oscillator = context.createOscillator()
    const gain = context.createGain()
    oscillator.frequency.value = frequency
    gain.gain.setValueAtTime(0.15, context.currentTime)
    gain.gain.exponentialRampToValueAtTime(0.001, context.currentTime + seconds)
    oscillator.connect(gain).connect(context.destination)
    oscillator.start()
    oscillator.stop(context.currentTime + seconds)
}
