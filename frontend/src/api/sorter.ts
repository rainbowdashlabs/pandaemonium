import {ApiError, request} from './client'

/** A paired card sorter: its name (empty until the user names it), whether it is connected and homed, and its firmware. */
export interface Sorter {
    id: number
    name: string
    online: boolean
    homed: boolean
    firmware: string | null
    last_seen_at: string | null
}

/** A pairing code for a new sorter's setup page, and until when it works. */
export interface SorterPairing {
    code: string
    expires_at: string
}

/** The sorter's calibration as its `status` answer holds it. */
export interface Calibration {
    feedStroke: number
    feedHandover: number
    tiltAngle: number
    tiltCentre: number
    columns: number[]
}

/** A command for a sorter from its setup page. */
export type SorterCommand =
    | {type: 'home' | 'feed' | 'stop' | 'status'}
    | {type: 'route', row: number, column: number}
    | {type: 'tilt', row: number}
    | {type: 'jog', axis: 'feed' | 'field' | 'sled', mm: number}
    | {type: 'light', on: boolean, brightness?: number}
    | {type: 'gloss', on: boolean}
    | ({type: 'calibrate'} & Partial<Calibration>)

/** The sorter's answer to a command; a `status` answer carries the calibration. */
export interface SorterAnswer {
    type: string
    calibration?: Calibration
    homed?: boolean
    drivers?: boolean
    firmware?: string
}

/**
 * One card the session sorted: its number in the session, its bin, the card, its finish and how it
 * was found, the collection entry that holds its copy now, the deck check that ticked it, and the
 * deck it went into.
 */
export interface SortedCard {
    seq: number
    bin: number
    review: boolean
    card: {oracle_id: string, name: string, printed_name?: string | null, image_normal?: string | null} | null
    foil: boolean | null
    foil_source: string | null
    problem: string | null
    entry_id: number | null
    location_id: number | null
    check_id: number | null
    deck_id: number | null
}

/** A sorting session as the page sees it. */
export interface SortSession {
    type: 'session'
    sorter_id: number
    plan_id: number | null
    state: 'starting' | 'running' | 'paused' | 'finished' | 'error' | 'stopped'
    phase: 'homing' | 'feeding' | 'waiting' | 'routing'
    reason: string | null
    counts: number[]
    last: SortedCard | null
}

/** A message of the page's sorter socket: the user's sorters, the session, or an error the sorter sent of its own. */
export type SorterMessage =
    | {type: 'sorters', sorters: Sorter[]}
    | SortSession
    | {type: 'sorter_error', sorter_id: number, code: string}

export type ConditionKind = 'deck_check' | 'deck' | 'location' | 'duplicates' | 'colours' | 'type' | 'rarity' | 'set'
    | 'mana_value' | 'price' | 'foil'

/** One condition of a bin rule; which fields it uses depends on its kind. */
export interface Condition {
    kind: ConditionKind
    check_id?: number
    deck_id?: number
    location_id?: number
    more_than?: number
    mode?: 'exact' | 'includes' | 'colourless' | 'multicoloured'
    colours?: string[]
    identity?: boolean
    word?: string
    rarities?: string[]
    sets?: string[]
    min?: number | null
    max?: number | null
}

/** A rule of a bin: all its conditions must hold. */
export interface Rule {
    conditions: Condition[]
}

/** One bin of a plan. */
export interface PlanBin {
    bin: number
    label: string
    location_id: number | null
    rules: Rule[]
}

/** A bin plan: its name and all six bins. */
export interface SortPlan {
    id: number
    name: string
    updated_at: string
    bins: PlanBin[]
}

/** Where a card picked from the review list belonged by a plan. */
export interface Placement {
    bin: number
    label: string
    location_id: number | null
}

export const BINS = 6
export const JOG_LIMIT_MM = 200
export const COLUMNS = 3
export const REVIEW_BIN = 0
export const REST_BIN = BINS - 1

export const fetchSorters = () => request<Sorter[]>('GET', '/sorters')
export const pairSorter = () => request<SorterPairing>('POST', '/sorters/pairings')
export const renameSorter = (id: number, name: string) => request<Sorter>('PATCH', `/sorters/${id}`, {name})
export const removeSorter = (id: number) => request<void>('DELETE', `/sorters/${id}`)
export const commandSorter = (id: number, command: SorterCommand) => request<SorterAnswer>('POST', `/sorters/${id}/commands`, command)

export const startSorting = (sorterId: number, planId: number | null) =>
    request<SortSession>('POST', '/sorter/session', {sorter_id: sorterId, plan_id: planId})
/** The user's running session, or null. */
export const currentSession = () => request<SortSession>('GET', '/sorter/session').catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
})
export const pauseSorting = () => request<SortSession>('POST', '/sorter/session/pause')
export const resumeSorting = () => request<SortSession>('POST', '/sorter/session/resume')
export const stopSorting = () => request<SortSession>('POST', '/sorter/session/stop')

export const fetchPlans = () => request<SortPlan[]>('GET', '/sort-plans')
export const createPlan = (name: string, bins: PlanBin[]) => request<SortPlan>('POST', '/sort-plans', {name, bins: binsBody(bins)})
export const savePlan = (id: number, name: string, bins: PlanBin[]) =>
    request<SortPlan>('PUT', `/sort-plans/${id}`, {name, bins: binsBody(bins)})
export const deletePlan = (id: number) => request<void>('DELETE', `/sort-plans/${id}`)
export const placePicked = (planId: number, oracleId: string, printingId: string | null, foil: boolean) =>
    request<Placement>('POST', `/sort-plans/${planId}/placement`, {oracle_id: oracleId, printing_id: printingId, foil})

/** The bins as the API takes them: by number, with only the fields each condition's kind uses. */
export function binsBody(bins: PlanBin[]): Record<string, {label: string, location_id: number | null, rules: Rule[]}> {
    return Object.fromEntries(bins.map(bin => [String(bin.bin), {
        label: bin.label.trim(), location_id: bin.location_id,
        rules: bin.rules.map(rule => ({conditions: rule.conditions.map(conditionBody)})),
    }]))
}

const FIELDS: Record<ConditionKind, (keyof Condition)[]> = {
    deck_check: ['check_id'],
    deck: ['deck_id'],
    location: ['location_id'],
    duplicates: ['more_than'],
    colours: ['mode', 'colours', 'identity'],
    type: ['word'],
    rarity: ['rarities'],
    set: ['sets'],
    mana_value: ['min', 'max'],
    price: ['min', 'max'],
    foil: [],
}

/** A condition with only the fields its kind takes. */
export function conditionBody(condition: Condition): Condition {
    const body: Condition = {kind: condition.kind}
    for (const key of FIELDS[condition.kind]) {
        if (condition[key] !== undefined) (body as unknown as Record<string, unknown>)[key] = condition[key]
    }
    return body
}

/** A new condition of a kind with sensible starting values. */
export function newCondition(kind: ConditionKind): Condition {
    switch (kind) {
    case 'duplicates': return {kind, more_than: 1}
    case 'colours': return {kind, mode: 'includes', colours: ['G'], identity: false}
    case 'type': return {kind, word: 'Land'}
    case 'rarity': return {kind, rarities: ['rare', 'mythic']}
    case 'set': return {kind, sets: []}
    case 'mana_value': return {kind, min: null, max: null}
    case 'price': return {kind, min: 1, max: null}
    default: return {kind}
    }
}

/** An empty plan's six bins. */
export function emptyBins(): PlanBin[] {
    return Array.from({length: BINS}, (_, bin) => ({bin, label: '', location_id: null, rules: []}))
}

/** Where a bin sits in the sorter: row 0 at the back, column 0 the farthest from the home switch. */
export function binPlace(bin: number): {row: number, column: number} {
    return {row: Math.floor(bin / COLUMNS), column: bin % COLUMNS}
}

/** The address of the page's sorter socket. */
export function sorterWatchUrl(location: Pick<Location, 'protocol' | 'host'>): string {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    return `${scheme}://${location.host}/api/sorter/watch`
}
