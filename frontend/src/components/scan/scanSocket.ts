/** A card as the scan reports it. */
export interface ScanCard {
    oracle_id: string
    name: string
    similarity: number
    printing_id: string
    set_code: string
    image_normal: string | null
    basic_land: boolean
}

/** What a slot shows: nothing, a card not decided yet, a counted card, or a card sent to review. */
export type SlotStatus = 'empty' | 'seen' | 'counted' | 'review'

/** One slot of the scan sheet in view (or the single card held up without a sheet). */
export interface ScanSlot {
    corners: [number, number][] | null
    status: SlotStatus
    best: ScanCard | null
}

/** The scan's answer to one frame: the slots in view and what this frame added or sent to review. */
export interface FrameMessage {
    type: 'frame'
    width: number
    height: number
    template: string | null
    slots: ScanSlot[]
    added: { slot: number, entry_id: number, quantity: number, set_code: string | null, card: ScanCard }[]
    reviews: { slot: number, review_id: string, candidates: ScanCard[] }[]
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
    | FrameMessage
    | { type: 'error', detail: string }

/** The address of the scan socket on this host for a location (or none), scanning (with or without keeping printings) or checking the camera setup. */
export function scanUrl(location: Pick<Location, 'protocol' | 'host'>, locationId: number | null,
                        mode: 'scan' | 'setup' = 'scan', keepPrinting = false): string {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const params = new URLSearchParams()
    if (locationId !== null) params.set('location', String(locationId))
    if (mode === 'setup') params.set('mode', 'setup')
    if (keepPrinting) params.set('printing', 'keep')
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

const KEEP_PRINTING_KEY = 'pandaemonium.scan.keepPrinting'

/** Whether this browser keeps printings when scanning; off unless switched on before. */
export function loadKeepPrinting(storage: Pick<Storage, 'getItem'> | undefined = globalThis.localStorage): boolean {
    try {
        return storage?.getItem(KEEP_PRINTING_KEY) === 'true'
    } catch {
        return false
    }
}

/** Remembers in this browser whether printings are kept when scanning. */
export function saveKeepPrinting(value: boolean, storage: Pick<Storage, 'setItem'> | undefined = globalThis.localStorage): void {
    try {
        storage?.setItem(KEEP_PRINTING_KEY, String(value))
    } catch {
        return
    }
}
