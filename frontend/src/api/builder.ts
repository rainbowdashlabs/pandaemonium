import type {CardSummary} from './cards'
import {request} from './client'
import type {Deck} from './decks'

/** A card the builder proposes, how many copies, and why. */
export interface Pick {
    card: CardSummary
    quantity: number
    reason: string
    score: number
}

/** A proposal; `mechanics` are the deck's or, without them, those derived from its start cards. */
export interface Proposal {
    picks: Pick[]
    buy: Pick[]
    lands_target: number
    mechanics: string[]
}

export interface BuildOptions {
    exclude: string[]
    colors?: string[]
    buy_list: boolean
}

/** A proposal that fills the deck from the collection; the deck stays as it is. */
export const proposeCards = (deckId: number, options: BuildOptions) =>
    request<Proposal>('POST', `/decks/${deckId}/build`, options)

/** Adds the chosen cards to the main deck. */
export const applyProposal = (deckId: number, lines: { oracle_id: string, quantity: number }[]) =>
    request<Deck>('POST', `/decks/${deckId}/build/apply`, {lines})

/** Picks grouped by reason, groups in a fixed order: roles first, basic lands last. */
export function groupPicks(picks: Pick[]): { reason: string, picks: Pick[] }[] {
    const order = (reason: string) => reason.startsWith('role:') ? 0 : ({mechanic: 1, synergy: 2, land: 3, basic: 4}[reason] ?? 5)
    const groups = new Map<string, Pick[]>()
    for (const pick of picks) {
        if (!groups.has(pick.reason)) groups.set(pick.reason, [])
        groups.get(pick.reason)!.push(pick)
    }
    return [...groups.entries()].map(([reason, items]) => ({reason, picks: items}))
        .sort((a, b) => order(a.reason) - order(b.reason) || a.reason.localeCompare(b.reason))
}
