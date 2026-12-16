/** One bar of the mana curve: the mana value (7 stands for 7 and more), how many spells, and its height relative to the tallest bar. */
export interface CurveBar {
    value: number
    label: string
    count: number
    height: number
}

/** The bars of a mana curve from the analysis' counts per mana value. */
export function curveBars(curve: Record<string, number>): CurveBar[] {
    const values = Object.entries(curve).map(([value, count]) => ({value: Number(value), count}))
        .sort((a, b) => a.value - b.value)
    const highest = Math.max(1, ...values.map(entry => entry.count))
    return values.map(entry => ({
        ...entry, height: entry.count / highest, label: entry.value >= 7 ? '7+' : String(entry.value),
    }))
}
