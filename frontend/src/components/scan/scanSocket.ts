import type {RtcSignal} from '../../composables/livePicture'

/** A card as the scan returns it; `by_name` marks a further candidate found by its name, whose similarity is then the name's. */
export interface ScanCard {
    oracle_id: string
    name: string
    similarity: number
    printing_id: string
    set_code: string
    image_normal: string | null
    basic_land: boolean
    printed_name: string | null
    by_name?: boolean
}

/** Where a copy scanned into a deck was taken from, to put it back on undo. */
export interface ScanSource {
    location_id: number | null
    printing_id: string | null
    foil: boolean
}

/** What a slot shows: nothing, something in motion, a card not decided yet, a counted card, or a card sent to review. */
export type SlotStatus = 'empty' | 'moving' | 'seen' | 'counted' | 'review'

/**
 * What the recognition of a slot rests on: the candidates with their similarity (0 to 1), the
 * margin between the first two, and what OCR read on the name line, how sure it was and how
 * closely that matched the card decided for (each 0 to 1, null where it read or decided nothing); what
 * it read in the collector line and whether that decided the printing.
 */
export interface SlotDetails {
    candidates: { name: string, printed_name: string | null, set_code: string, similarity: number }[]
    margin: number
    read_name: string | null
    read_confidence: number | null
    name_similarity: number | null
    read_collector: string | null
    printing_read: boolean
}

/** One slot of the scan sheet in view (or the single card held up without a sheet). */
export interface ScanSlot {
    corners: [number, number][] | null
    status: SlotStatus
    best: ScanCard | null
    details: SlotDetails
}

/** A share from 0 to 1 as a whole percentage, e.g. `0.914` → `91 %`; a dash for none. */
export function percent(value: number | null): string {
    return value === null ? '–' : `${Math.round(value * 100)} %`
}

/** The scan's answer to one frame: the slots in view and what this frame added or sent to review. */
export interface FrameMessage {
    type: 'frame'
    width: number
    height: number
    template: string | null
    slots: ScanSlot[]
    added: { slot: number, entry_id: number, quantity: number, set_code: string | null, foil: boolean, card: ScanCard, source: ScanSource | null }[]
    ticked?: { slot: number, card: ScanCard, scanned: number }[]
    reviews: { slot: number, review_id: string, capture_id: string | null, candidates: ScanCard[] }[]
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

/** Where a scan books its cards (a location or none, or a deck), and whether it scans or checks the camera setup. */
export interface ScanTarget {
    locationId: number | null
    deckId: number | null
    mode: 'scan' | 'setup'
    checkId?: number | null
}

/** The address of the scan socket on this host for a target; how cards are booked follows as a message once it is open (`scanSettings`). */
export function scanUrl(location: Pick<Location, 'protocol' | 'host'>, target: ScanTarget): string {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const params = new URLSearchParams()
    if (target.checkId) params.set('check', String(target.checkId))
    else if (target.deckId !== null) params.set('deck', String(target.deckId))
    else if (target.locationId !== null) params.set('location', String(target.locationId))
    if (target.mode === 'setup') params.set('mode', 'setup')
    const query = params.toString()
    return `${scheme}://${location.host}/api/scan${query ? `?${query}` : ''}`
}

/** The message that sets how an open scan books cards: keeping printings or not, taking deck copies from the stock or not, as foil or not. */
export function scanSettings(keepPrinting: boolean, fromStock: boolean, foil = false): string {
    return JSON.stringify({printing: keepPrinting ? 'keep' : 'none', stock: fromStock ? 'take' : 'add', foil: foil ? 'yes' : 'no'})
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

/** The name to show for a scanned card: the printed name of its printing (a German name, say), else its English name. */
export function shownName(card: Pick<ScanCard, 'name' | 'printed_name'>): string {
    return card.printed_name ?? card.name
}

/** A slot as the phone sees it: where it is, what it shows, and the name of its card. */
export interface PhoneSlot {
    corners: [number, number][] | null
    status: SlotStatus
    name: string | null
}

/** What the paired phone gets: its pairing, one answer per frame (cards added and sent to review as counts), or the end. */
export type PhoneMessage =
    | { type: 'paired', user: string, ice_servers: RTCIceServer[] }
    | RtcSignal
    | { type: 'frame', width: number, height: number, template: string | null, slots: PhoneSlot[], added: number, reviews: number }
    | { type: 'error', detail: string }
    | { type: 'closed' }

/** The address of the phone's scan socket for a pairing. */
export function phoneUrl(location: Pick<Location, 'protocol' | 'host'>, token: string): string {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    return `${scheme}://${location.host}/api/scan/phone?${new URLSearchParams({pairing: token})}`
}
