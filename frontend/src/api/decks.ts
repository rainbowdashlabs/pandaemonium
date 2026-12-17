import type {ScanSource} from '../components/scan/scanSocket'
import type {CardSummary} from './cards'
import {request, requestText} from './client'

export type Board = 'commander' | 'main' | 'side' | 'maybe'
export type OwnershipStatus = 'owned' | 'shared' | 'partial' | 'missing'

export const FORMATS = ['commander', 'standard', 'pioneer', 'modern', 'legacy', 'vintage', 'pauper'] as const
export const BOARDS: Board[] = ['commander', 'main', 'side', 'maybe']

export interface DeckSummary {
    id: number
    name: string
    format: string
    cards: number
    commanders: CardSummary[]
    updated_at: string
}

/** How the collection covers a card of the deck. */
export interface Ownership {
    status: OwnershipStatus
    owned: number
    other_decks: [string, number][]
    locations: [string | null, number][]
}

export interface DeckCard {
    card: CardSummary
    board: Board
    quantity: number
    ownership: Ownership
    printed_names?: string[]
}

export interface Issue {
    code: string
    params: Record<string, string | number>
}

/** Another format the deck was checked against, and the rules it would break there. */
export interface FormatFit {
    format: string
    issues: Issue[]
}

export interface Deck {
    id: number
    name: string
    format: string
    description: string
    mechanics: string[]
    cards: DeckCard[]
    issues: Issue[]
    other_formats?: FormatFit[]
    updated_at: string
}

export interface DeckImportResult {
    applied: boolean
    cards: number
    unmatched: string[]
}

export const fetchDecks = () => request<DeckSummary[]>('GET', '/decks')
export const createDeck = (name: string, format: string) => request<Deck>('POST', '/decks', {name, format})
export const fetchDeck = (id: number) => request<Deck>('GET', `/decks/${id}`)
export const changeDeck = (id: number, change: Partial<Pick<Deck, 'name' | 'format' | 'description' | 'mechanics'>>) =>
    request<Deck>('PATCH', `/decks/${id}`, change)
export const deleteDeck = (id: number) => request<void>('DELETE', `/decks/${id}`)

/** Adds `delta` copies of a card to a board (negative removes them); several quick changes all count. */
export const changeDeckCard = (id: number, oracleId: string, board: Board, delta: number) =>
    request<Deck>('PUT', `/decks/${id}/cards`, {oracle_id: oracleId, board, delta})

/** Moves all copies of a card to another board in one step. */
export const moveDeckCard = (id: number, oracleId: string, source: Board, target: Board) =>
    request<Deck>('POST', `/decks/${id}/cards/move`, {oracle_id: oracleId, source, target})

export const importDeckList = (id: number, content: string, apply: boolean, replace: boolean) =>
    request<DeckImportResult>('POST', `/decks/${id}/import`, {content, apply, replace})

/** A card put into a deck by the scan: its entry at the deck's location, and where the copy came from (null if added). */
export interface DeckScanResult {
    entry_id: number
    quantity: number
    set_code: string | null
    source: ScanSource | null
}

/** Puts a card picked from the scan's review list into the deck, as a scan would. */
export const scanIntoDeck = (id: number, oracleId: string, printingId: string | null, fromStock: boolean, foil = false,
                             captureId: string | null = null) =>
    request<DeckScanResult>('POST', `/decks/${id}/scan`,
        {oracle_id: oracleId, printing_id: printingId, from_stock: fromStock, foil, capture_id: captureId})

/** Takes back one card scanned into the deck: one copy less there and the copy back where it came from. */
export const undoDeckScan = (id: number, entryId: number, source: ScanSource | null) =>
    request<void>('POST', `/decks/${id}/scan-undo`, {entry_id: entryId, source})

/** The deck as a text list with sections. */
export const exportDeck = (id: number) => requestText('GET', `/decks/${id}/export`)

/** One stop of the pull list: a location (null for cards without one) and what to take from it. */
export interface PullStop {
    location: string | null
    cards: { name: string, quantity: number }[]
}

/**
 * Where to find the cards a deck plays (maybe board left out): copies are taken from the
 * locations in the order the collection lists them until the deck has enough; what no location
 * holds lands in `missing`.
 */
export function pullList(cards: DeckCard[]): { stops: PullStop[], missing: { name: string, quantity: number }[] } {
    const needed = new Map<string, { card: DeckCard, quantity: number }>()
    for (const line of cards) {
        if (line.board === 'maybe') continue
        const entry = needed.get(line.card.oracle_id)
        if (entry) entry.quantity += line.quantity
        else needed.set(line.card.oracle_id, {card: line, quantity: line.quantity})
    }
    const stops = new Map<string | null, PullStop>()
    const missing: { name: string, quantity: number }[] = []
    for (const {card, quantity} of needed.values()) {
        let open = quantity
        for (const [location, available] of card.ownership.locations) {
            if (open === 0) break
            const take = Math.min(open, available)
            if (!stops.has(location)) stops.set(location, {location, cards: []})
            stops.get(location)!.cards.push({name: card.card.name, quantity: take})
            open -= take
        }
        if (open > 0) missing.push({name: card.card.name, quantity: open})
    }
    const ordered = [...stops.values()].sort((a, b) =>
        a.location === null ? 1 : b.location === null ? -1 : a.location.localeCompare(b.location, 'de'))
    for (const stop of ordered) stop.cards.sort((a, b) => a.name.localeCompare(b.name, 'de'))
    return {stops: ordered, missing}
}

export type CheckStatus = 'ok' | 'warn' | 'bad' | 'info'

/** One finding of the analysis, with cards from the collection that would help. */
export interface AnalysisCheck {
    code: string
    status: CheckStatus
    params: Record<string, string | number>
    suggestions: CardSummary[]
}

/** The numbers of a deck and its checks against the targets. */
export interface Analysis {
    curve: Record<string, number>
    average_mana_value: number
    lands: number
    spells: number
    roles: Record<string, number>
    sources: Record<string, number>
    pips: Record<string, number>
    synergy: number | null
    checks: AnalysisCheck[]
}

/** A card a combo uses, with the copies the collection holds. */
export interface ComboCard {
    oracle_id: string | null
    name: string
    owned: number
}

/** A combo from Commander Spellbook and the cards the deck lacks for it. */
export interface Combo {
    id: string
    cards: ComboCard[]
    results: string[]
    description: string
    link: string
    missing: ComboCard[]
}

/** The deck's combos, and those one card would complete; `available` is false when Commander Spellbook cannot be asked. */
export interface Combos {
    available: boolean
    included: Combo[]
    almost: Combo[]
}

export const fetchCombos = (id: number) => request<Combos>('GET', `/decks/${id}/combos`)

/** A card the user's other decks often play next to this deck's cards. */
export interface Together {
    card: CardSummary
    score: number
    decks: number
    owned: number
}

export const fetchTogether = (id: number) => request<Together[]>('GET', `/decks/${id}/together`)

export const fetchAnalysis = (id: number) => request<Analysis>('GET', `/decks/${id}/analysis`)
