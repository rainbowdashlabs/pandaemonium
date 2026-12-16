import {request} from './client'

export type JobKind = 'cards' | 'tags' | 'images' | 'texts'

export interface JobRun {
    status: 'running' | 'succeeded' | 'failed'
    started_at: string
    finished_at: string | null
    counts: Record<string, number> | null
    error: string | null
}

export interface Job {
    kind: JobKind
    running: boolean
    last_run: JobRun | null
    last_success: string | null
}

/** How much card data there is and what its jobs did last. */
export interface CardDataStatus {
    cards: number
    printings: number
    tagged_cards: number
    indexed_printings: number
    jobs: Job[]
}

/** The card data status; admins only. */
export const fetchCardDataStatus = () => request<CardDataStatus>('GET', '/admin/card-data')

/** Starts a card data job; admins only. */
export const startCardDataJob = (kind: JobKind) => request<void>('POST', `/admin/card-data/${kind}`)
