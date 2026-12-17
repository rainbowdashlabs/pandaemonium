import type {CardSummary} from './cards'
import {request} from './client'
import {searchParams} from './cards'

/** How a kept scan ended: counted, picked or turned down in the review list, still open, or replaced by a newer suggestion. */
export type CaptureOutcome = 'counted' | 'picked' | 'dismissed' | 'open' | 'superseded'

/** A kept scan decision with how sure the recognition was. */
export interface Capture {
    id: string
    captured_at: string
    outcome: CaptureOutcome
    card: CardSummary | null
    set_code: string | null
    foil: boolean
    similarity: number | null
    margin: number | null
    read_name: string | null
    read_confidence: number | null
    name_similarity: number | null
    candidates: { oracle_id: string, name: string, printing_id: string, similarity: number }[]
    entry_id: number | null
    deck_id: number | null
}

export interface CapturePage {
    total: number
    used_bytes: number | null
    captures: Capture[]
}

export interface CaptureQuery {
    oracle_id?: string
    outcome?: CaptureOutcome
    limit?: number
    offset?: number
}

/** The address of a kept scan's card image. */
export const captureImageUrl = (id: string) => `/api/captures/${encodeURIComponent(id)}/image`

export const fetchCaptures = (query: CaptureQuery = {}) => request<CapturePage>('GET', `/captures?${searchParams(query)}`)
export const deleteCapture = (id: string) => request<void>('DELETE', `/captures/${encodeURIComponent(id)}`)
export const deleteCapturesBefore = (before: string) =>
    request<{ deleted: number }>('DELETE', `/captures?${searchParams({before})}`)

/** Answers an open review of a scan with "none of these"; the capture is kept with that label. */
export const dismissCapture = (id: string) => request<void>('POST', `/captures/${encodeURIComponent(id)}/dismiss`)

/** Marks an open review as replaced by a newer suggestion for the same card. */
export const supersedeCapture = (id: string) => request<void>('POST', `/captures/${encodeURIComponent(id)}/supersede`)

/** A number of bytes the way people read sizes, such as "12,4 MB". */
export function formatBytes(bytes: number): string {
    const units = ['B', 'KB', 'MB', 'GB']
    let value = bytes
    let unit = 0
    while (value >= 1024 && unit < units.length - 1) {
        value /= 1024
        unit += 1
    }
    return `${value.toLocaleString('de-DE', {maximumFractionDigits: unit ? 1 : 0})} ${units[unit]}`
}

/** A share between 0 and 1 as a percentage, or a dash when there is none. */
export function formatShare(value: number | null): string {
    return value === null ? '–' : `${Math.round(value * 100)} %`
}
