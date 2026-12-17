import type {DeckCard} from '../../api/decks'

const DIGRAPHS: [string, string][] = [['ae', 'a'], ['oe', 'o'], ['ue', 'u']]

/** A text folded as the card search folds names: lower case, umlauts and accents as their base letter, ß as ss, ae/oe/ue as a/o/u. */
export function fold(text: string): string {
    let folded = text.toLowerCase().replaceAll('ß', 'ss').normalize('NFKD').replace(/\p{M}/gu, '')
    for (const [digraph, letter] of DIGRAPHS) folded = folded.replaceAll(digraph, letter)
    return folded
}

/** The folded words of a search text. */
export function searchWords(text: string): string[] {
    return fold(text).split(/\s+/).filter(Boolean)
}

/** Whether every word is found, in any order, in the card's name, one of its printed names or its type line. */
export function matchesSearch(line: DeckCard, words: string[]): boolean {
    const fields = [line.card.name, line.card.type_line, ...(line.printed_names ?? [])].map(fold)
    return words.every(word => fields.some(field => field.includes(word)))
}
