import type {CardSummary} from './cards'
import {searchParams} from './cards'
import {request} from './client'

export interface Location {
    id: number
    name: string
    cards: number
}

/** Copies of a card in the collection. */
export interface Entry {
    id: number
    card: CardSummary
    quantity: number
    foil: boolean
    location_id: number | null
    location: string | null
    printing_id: string | null
    set_code: string | null
    lang: string | null
    printed_name: string | null
    price_eur: number | null
    capture_id: string | null
    updated_at: string
}

export interface EntryPage {
    total_value_eur: number
    total_entries: number
    total_cards: number
    entries: Entry[]
}

/** What the collection list filters by; `location` is an id or `none`. */
export interface CollectionQuery {
    q?: string
    tag?: string
    identity?: string
    location?: string
    limit?: number
    offset?: number
}

export interface ImportLine {
    oracle_id: string
    name: string
    quantity: number
    foil: boolean
    printing_id: string | null
}

/** What a card list contains; with `applied` it is in the collection now. */
export interface ImportResult {
    applied: boolean
    cards: number
    lines: ImportLine[]
    unmatched: string[]
}

export const fetchLocations = () => request<Location[]>('GET', '/locations')
export const createLocation = (name: string) => request<Location>('POST', '/locations', {name})
export const renameLocation = (id: number, name: string) => request<Location>('PATCH', `/locations/${id}`, {name})
export const deleteLocation = (id: number) => request<void>('DELETE', `/locations/${id}`)

export const fetchCollection = (query: CollectionQuery) =>
    request<EntryPage>('GET', `/collection?${searchParams(query)}`)

export const addToCollection = (entry: {
    oracle_id: string, quantity: number, location_id: number | null, foil: boolean, printing_id?: string, capture_id?: string,
}) => request<Entry>('POST', '/collection', entry)

/** Changes quantity or location; quantity 0 removes the entry and returns null. */
export const changeEntry = (id: number, change: { quantity?: number, location_id?: number | null }) =>
    request<Entry | null>('PATCH', `/collection/${id}`, change)

/** Turns one copy of the entry into foil or not; the entry holding that copy afterwards. */
export const refinishCopy = (id: number, foil: boolean) => request<Entry>('POST', `/collection/${id}/finish`, {foil})
/** Takes one copy out of an entry as it is now; null once its last copy is gone. */
export const takeOneCopy = (id: number) => request<Entry | null>('POST', `/collection/${id}/take-one`)

export const removeEntry = (id: number) => request<void>('DELETE', `/collection/${id}`)

/** Merges a card's entries at a location into one entry without a printing per finish. */
export const mergePrintings = (oracleId: string, locationId: number | null) =>
    request<Entry[]>('POST', '/collection/merge-printings', {oracle_id: oracleId, location_id: locationId})

/** Whether a type line is that of a basic land, snow basics and Wastes included, as the backend judges it. */
export function isBasicLand(typeLine: string): boolean {
    return typeLine.split('—')[0].includes('Basic') && typeLine.includes('Land')
}

/** Whether an entry's printing may be dropped by merging: it has one, and basic lands keep theirs to show their artworks. */
export function canMergePrintings(entry: Pick<Entry, 'printing_id' | 'card'>): boolean {
    return entry.printing_id !== null && !isBasicLand(entry.card.type_line)
}

/** Reads a card list; with `apply` its cards are added to the collection. */
export const importList = (content: string, locationId: number | null, apply: boolean) =>
    request<ImportResult>('POST', '/collection/import', {content, location_id: locationId, apply})
