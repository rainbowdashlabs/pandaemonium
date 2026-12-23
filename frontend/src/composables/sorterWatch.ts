import {computed, onBeforeUnmount, onMounted, ref} from 'vue'
import {currentSession, type Sorter, type SorterMessage, type SortSession, sorterWatchUrl} from '../api/sorter'
import {RETRY_ATTEMPTS, retryDelay} from './retry'

/**
 * Watches the user's sorters and their running session over the page's sorter socket: the list of
 * sorters with whether each is connected, the session as it changes, and errors a sorter sent of
 * its own (`errored`). A lost socket is opened again after `retryDelay`, up to RETRY_ATTEMPTS tries
 * in a row (`lost` after that). Once open again, the session is fetched anew, as the server sends
 * one only while it runs: a session that ended meanwhile, by a restart of the server say, is cleared.
 * A session that ended while watching stays shown with its end state until `show(null)` or a new start.
 */
export function watchSorters(errored: (code: string) => void = () => {}) {
    const sorters = ref<Sorter[]>([])
    const session = ref<SortSession | null>(null)
    const lost = ref(false)
    const online = computed(() => sorters.value.filter(sorter => sorter.online))
    let socket: WebSocket | null = null
    let attempts = 0
    let opened = false
    let timer: ReturnType<typeof setTimeout> | undefined
    let closing = false

    function handle(message: SorterMessage) {
        if (message.type === 'sorters') sorters.value = message.sorters
        else if (message.type === 'session') session.value = message
        else if (message.type === 'sorter_error') errored(message.code)
    }

    async function refresh() {
        try {
            session.value = await currentSession()
        } catch {
            return
        }
    }

    function open() {
        closing = false
        socket = new WebSocket(sorterWatchUrl(window.location))
        socket.onopen = () => {
            attempts = 0
            lost.value = false
            if (opened) void refresh()
            opened = true
        }
        socket.onmessage = event => handle(JSON.parse(String(event.data)) as SorterMessage)
        socket.onclose = () => {
            socket = null
            if (closing) return
            if (attempts >= RETRY_ATTEMPTS) {
                lost.value = true
                return
            }
            timer = setTimeout(open, retryDelay(attempts))
            attempts += 1
        }
    }

    function close() {
        closing = true
        clearTimeout(timer)
        socket?.close()
    }

    /** Takes a session the page got from a request, before the socket shows it; null clears an ended one. */
    function show(next: SortSession | null) {
        session.value = next
    }

    return {sorters, online, session, lost, show, open, close}
}

/** `watchSorters` for a page: watching while it is open. */
export function useSorterWatch(errored: (code: string) => void = () => {}) {
    const watch = watchSorters(errored)
    onMounted(watch.open)
    onBeforeUnmount(watch.close)
    return watch
}
