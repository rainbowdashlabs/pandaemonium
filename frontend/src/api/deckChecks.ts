import type {CardSummary} from './cards'
import {request} from './client'

/** One card of a check: copies on the list (in the checked boards), scanned, and how the two differ. */
export interface CheckLine {
    card: CardSummary
    boards: string[]
    expected: number
    scanned: number
    missing: number
    extra: number
    accepted: boolean
}

/** A deck check with its progress and every card it covers. */
export interface DeckCheck {
    id: number
    deck_id: number
    started_at: string
    finished_at: string | null
    include_side: boolean
    expected: number
    ticked: number
    missing: number
    extra: number
    lines: CheckLine[]
}

/** A check in a deck's history; `missing` and `extra` once it is finished. */
export interface CheckSummary {
    id: number
    started_at: string
    finished_at: string | null
    missing: number | null
    extra: number | null
}

export const startCheck = (deckId: number, includeSide: boolean) =>
    request<DeckCheck>('POST', `/decks/${deckId}/checks`, {include_side: includeSide})
export const fetchDeckChecks = (deckId: number) => request<CheckSummary[]>('GET', `/decks/${deckId}/checks`)
export const fetchCheck = (id: number) => request<DeckCheck>('GET', `/checks/${id}`)
export const tickCard = (id: number, oracleId: string, printingId: string | null = null, captureId: string | null = null) =>
    request<DeckCheck>('POST', `/checks/${id}/ticks`, {oracle_id: oracleId, printing_id: printingId, capture_id: captureId})
export const untickCard = (id: number, oracleId: string) =>
    request<DeckCheck>('DELETE', `/checks/${id}/ticks/${encodeURIComponent(oracleId)}`)
export const acceptLine = (id: number, oracleId: string, accepted: boolean) =>
    request<DeckCheck>('PUT', `/checks/${id}/lines/${encodeURIComponent(oracleId)}/accepted`, {accepted})
export const takeIn = (id: number, oracleId: string) =>
    request<DeckCheck>('POST', `/checks/${id}/lines/${encodeURIComponent(oracleId)}/take-in`)
export const takeOut = (id: number, oracleId: string) =>
    request<DeckCheck>('POST', `/checks/${id}/lines/${encodeURIComponent(oracleId)}/take-out`)
export const finishCheck = (id: number) => request<DeckCheck>('POST', `/checks/${id}/finish`)
export const discardCheck = (id: number) => request<void>('DELETE', `/checks/${id}`)

/** The lines of a check sorted into what is missing, what is too many, and what was ticked, leaving out accepted differences from the first two. */
export function checkGroups(check: DeckCheck): { missing: CheckLine[], extra: CheckLine[], ticked: CheckLine[] } {
    return {
        missing: check.lines.filter(line => line.missing > 0),
        extra: check.lines.filter(line => line.extra > 0),
        ticked: check.lines.filter(line => Math.min(line.expected, line.scanned) > 0),
    }
}
