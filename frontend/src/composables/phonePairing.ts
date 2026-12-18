import {onBeforeUnmount, ref} from 'vue'
import {createPairing, currentPairing, endPairing, type Pairing, watchUrl} from '../api/pairing'
import type {RtcSignal} from './livePicture'
import {RETRY_ATTEMPTS, retryDelay} from './retry'

/** What the page does with its watching socket: what to send once it is open, and what to do with each message. */
export interface PairingHandlers {
    opened: (send: (text: string) => void) => void
    answered: (message: unknown) => void
    signalled?: (signal: RtcSignal) => void
    ended?: () => void
}

/**
 * Pairs a phone with the scan page: starts a pairing, watches it over a socket (the phone's
 * answers arrive as they would from the page's own camera), sends where and how cards are booked,
 * and ends it again. Leaving the page only stops watching: the pairing goes on while the phone
 * stays, and `resume` watches it again when the page opens. A watching socket that is lost
 * without the pairing ending (a restart of the server, a network gap) is opened again after
 * `retryDelay`, as long as the pairing is still the user's current one, up to RETRY_ATTEMPTS tries
 * in a row (`reconnecting` meanwhile). `ended` is called when the pairing ends other than by
 * `unpair` (the phone gone, expired, refused, or not to be reached again).
 */
export function usePhonePairing(handlers: PairingHandlers) {
    const pairing = ref<Pairing | null>(null)
    const phoneConnected = ref(false)
    const reconnecting = ref(false)
    let socket: WebSocket | null = null
    let attempts = 0
    let retryTimer: ReturnType<typeof setTimeout> | undefined

    /** Starts a pairing and watches it; throws when the pairing cannot be created. */
    async function pair() {
        unpair()
        follow(await createPairing())
    }

    /** Watches the user's pairing that is still going, if there is one; returns whether there was. */
    async function resume(): Promise<boolean> {
        const found = await currentPairing()
        if (!found) return false
        follow(found)
        return true
    }

    function follow(found: Pairing) {
        const [keepTrying, stillReconnecting] = [attempts, reconnecting.value]
        finish()
        attempts = keepTrying
        reconnecting.value = stillReconnecting
        pairing.value = found
        phoneConnected.value = false
        const current = new WebSocket(watchUrl(window.location, found.token))
        socket = current
        current.onopen = () => {
            if (socket !== current) return
            attempts = 0
            reconnecting.value = false
            handlers.opened(text => send(text))
        }
        current.onmessage = event => {
            if (socket !== current) return
            const message = JSON.parse(event.data as string) as { type: string, connected?: boolean }
            if (message.type === 'phone') phoneConnected.value = Boolean(message.connected)
            else if (message.type === 'closed') endedByItself()
            else if (message.type === 'rtc') handlers.signalled?.(message as RtcSignal)
            else handlers.answered(message)
        }
        current.onclose = () => {
            if (socket === current) rejoin(found.token)
        }
    }

    /** Waits, then watches the pairing again if it is still the user's current one; ends it once that is out of reach. */
    function rejoin(token: string) {
        socket = null
        phoneConnected.value = false
        if (attempts >= RETRY_ATTEMPTS) {
            endedByItself()
            return
        }
        reconnecting.value = true
        retryTimer = setTimeout(async () => {
            if (pairing.value?.token !== token) return
            try {
                const found = await currentPairing()
                if (pairing.value?.token !== token) return
                if (found?.token === token) follow(found)
                else endedByItself()
            } catch {
                rejoin(token)
            }
        }, retryDelay(attempts++))
    }

    /** Sends a text message on the watching socket, if it is open. */
    function send(text: string) {
        if (socket?.readyState === WebSocket.OPEN) socket.send(text)
    }

    function endedByItself() {
        finish()
        handlers.ended?.()
    }

    function finish() {
        clearTimeout(retryTimer)
        attempts = 0
        reconnecting.value = false
        const previous = socket
        socket = null
        pairing.value = null
        phoneConnected.value = false
        previous?.close()
    }

    /** Ends the pairing; the phone stops scanning. */
    function unpair() {
        const token = pairing.value?.token
        finish()
        if (token) void endPairing(token).catch(() => undefined)
    }

    onBeforeUnmount(finish)

    return {pairing, phoneConnected, reconnecting, pair, resume, unpair, send}
}
