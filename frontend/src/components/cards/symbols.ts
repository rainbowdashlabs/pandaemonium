/** One piece of a text: either a symbol such as `{G}` or plain text between symbols. */
export interface TextPart {
    text: string
    symbol: boolean
}

/** Splits a text into its symbols and the text between them. */
export function splitSymbols(text: string): TextPart[] {
    return text.split(/(\{[^}]+\})/)
        .filter(part => part !== '')
        .map(part => ({text: part, symbol: /^\{[^}]+\}$/.test(part)}))
}

/** The address of Scryfall's image of a symbol; `{W/U}` becomes `WU`, as Scryfall names its files. */
export function symbolUrl(symbol: string): string {
    const code = symbol.slice(1, -1).replace(/\//g, '')
    return `https://svgs.scryfall.io/card-symbols/${encodeURIComponent(code)}.svg`
}
