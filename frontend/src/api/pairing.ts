import {ApiError, request} from './client'

/** A started pairing: the token the phone needs, and until when a phone can still join. */
export interface Pairing {
    token: string
    expires_at: string
    ice_servers: RTCIceServer[]
}

export const createPairing = () => request<Pairing>('POST', '/scan/pairings')
/** The user's pairing that is still going, or null. */
export const currentPairing = () => request<Pairing>('GET', '/scan/pairings/current').catch((error: unknown) => {
    if (error instanceof ApiError && error.status === 404) return null
    throw error
})
export const endPairing = (token: string) => request<void>('DELETE', `/scan/pairings/${encodeURIComponent(token)}`)

/** The page the phone opens for a pairing, on this host. */
export function phonePageUrl(location: Pick<Location, 'origin'>, token: string): string {
    return `${location.origin}/handy/${encodeURIComponent(token)}`
}

/** The address of the page's watching socket for a pairing. */
export function watchUrl(location: Pick<Location, 'protocol' | 'host'>, token: string): string {
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    return `${scheme}://${location.host}/api/scan/watch?${new URLSearchParams({pairing: token})}`
}

/** The message that sets where the paired phone's cards are booked: a location (or none), or a deck; or the running deck check its cards count for. */
export function targetMessage(locationId: number | null, deckId: number | null, checkId: number | null = null): string {
    if (checkId) return JSON.stringify({target: {location: null, deck: null, check: checkId}})
    return JSON.stringify({target: {location: deckId === null ? locationId : null, deck: deckId}})
}
