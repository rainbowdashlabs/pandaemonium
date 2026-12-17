import {request} from './client'

/** A card in a list. */
export interface CardSummary {
    oracle_id: string
    name: string
    mana_cost: string
    mana_value: number
    type_line: string
    color_identity: string[]
    image_normal: string | null
    image_art_crop: string | null
    price_eur: number | null
    printed_name?: string | null
}

export interface Printing {
    scryfall_id: string
    set_code: string
    set_name: string
    collector_number: string
    image_normal: string | null
    lang: string
    printed_name: string | null
    price_eur: number | null
    price_eur_foil: number | null
    price_usd: number | null
    price_usd_foil: number | null
}

/** A card with everything the detail view shows. */
export interface CardDetail extends CardSummary {
    oracle_text: string
    keywords: string[]
    legalities: Record<string, string>
    edhrec_rank: number | null
    tags: string[]
    printings: Printing[]
}

export interface CardPage {
    total: number
    cards: CardSummary[]
}

export type TagKind = 'role' | 'mechanic'

export interface Tag {
    name: string
    kind: TagKind
    cards: number
}

/** What a card search filters by; empty values filter nothing. */
export interface CardQuery {
    q?: string
    tag?: string
    identity?: string
    limit?: number
    offset?: number
    playable?: boolean
}

/** Builds the query string of a search, leaving out empty values. */
export function searchParams(query: object): string {
    const params = new URLSearchParams()
    for (const [key, value] of Object.entries(query)) {
        if (value !== undefined && value !== '') params.set(key, String(value))
    }
    return params.toString()
}

/** Searches the cards by name, tag and colour identity. */
export const searchCards = (query: CardQuery) => request<CardPage>('GET', `/cards?${searchParams(query)}`)

/** One card with tags and printings. */
export const fetchCard = (oracleId: string) => request<CardDetail>('GET', `/cards/${encodeURIComponent(oracleId)}`)

/** The tag catalogue with card counts. */
export const fetchTags = () => request<Tag[]>('GET', '/tags')
