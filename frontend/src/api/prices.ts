import type {CardSummary} from './cards'

const EURO = new Intl.NumberFormat('de-DE', {style: 'currency', currency: 'EUR'})

/** A price as euros in German notation, such as "1,50 €". */
export function formatEuro(value: number): string {
    return EURO.format(value)
}

/** One line of a deck as far as its price needs: the card, how many, on which board, and how many copies the collection holds. */
export interface PricedLine {
    card: Pick<CardSummary, 'oracle_id' | 'price_eur'>
    board: string
    quantity: number
    ownership: { owned: number }
}

/**
 * What a deck costs (commander and main deck, at each card's cheapest price) and what the copies
 * cost that the collection does not hold at all (copies planned in other decks count as held);
 * cards without a price count nothing.
 */
export function deckPrice(lines: PricedLine[]): { total: number, missing: number } {
    const counted = lines.filter(line => line.board === 'main' || line.board === 'commander')
    const needed = new Map<string, { price: number, quantity: number, owned: number }>()
    for (const line of counted) {
        const known = needed.get(line.card.oracle_id)
        if (known) known.quantity += line.quantity
        else needed.set(line.card.oracle_id, {price: line.card.price_eur ?? 0, quantity: line.quantity, owned: line.ownership.owned})
    }
    let total = 0
    let missing = 0
    for (const {price, quantity, owned} of needed.values()) {
        total += price * quantity
        missing += price * Math.max(0, quantity - owned)
    }
    return {total, missing}
}

/** The summed price of cards, one copy each; cards without a price count nothing. */
export function cardsPrice(cards: Pick<CardSummary, 'price_eur'>[]): number {
    return cards.reduce((sum, card) => sum + (card.price_eur ?? 0), 0)
}
