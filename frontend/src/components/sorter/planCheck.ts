import type {Condition, PlanBin} from '../../api/sorter'

/** The ids a plan's conditions may name: the user's locations, decks and running deck checks. */
export interface KnownIds {
    locations: Set<number>
    decks: Set<number>
    checks: Set<number>
}

function named(id: number | undefined, known: Set<number>): string | null {
    if (id === undefined || id === null) return 'missing'
    return known.has(id) ? null : 'gone'
}

/**
 * What is wrong with a condition, as a key under `plans.problems`, or null: a field its kind needs
 * left empty, a range the wrong way round, or a location, deck or check that is gone or ended.
 */
export function conditionProblem(condition: Condition, known: KnownIds): string | null {
    switch (condition.kind) {
    case 'location': return named(condition.location_id, known.locations)
    case 'deck': return named(condition.deck_id, known.decks)
    case 'deck_check': return named(condition.check_id, known.checks)
    case 'duplicates': return condition.more_than === undefined || condition.more_than === null ? 'missing' : null
    case 'type': return condition.word?.trim() ? null : 'missing'
    case 'rarity': return condition.rarities?.length ? null : 'missing'
    case 'set': return condition.sets?.length ? null : 'missing'
    case 'colours':
        return (condition.mode === 'exact' || condition.mode === 'includes') && !condition.colours?.length ? 'missing' : null
    case 'mana_value':
    case 'price':
        return condition.min != null && condition.max != null && condition.min > condition.max ? 'range' : null
    default: return null
    }
}

/** Whether a plan can be saved: it has a name, every bin's location still exists, and no condition has a problem. */
export function planValid(name: string, bins: PlanBin[], known: KnownIds): boolean {
    return name.trim() !== '' && bins.every(bin => (bin.location_id === null || known.locations.has(bin.location_id))
        && bin.rules.every(rule => rule.conditions.every(condition => conditionProblem(condition, known) === null)))
}
