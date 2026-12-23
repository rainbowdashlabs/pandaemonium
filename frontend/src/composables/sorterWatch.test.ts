import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import {RETRY_ATTEMPTS} from './retry'

const current = vi.fn()

vi.mock('../api/sorter', () => ({
    currentSession: () => current(),
    sorterWatchUrl: () => 'wss://test/api/sorter/watch',
}))

class FakeSocket {
    static made: FakeSocket[] = []
    onopen: (() => void) | null = null
    onmessage: ((event: { data: string }) => void) | null = null
    onclose: (() => void) | null = null

    constructor(readonly url: string) {
        FakeSocket.made.push(this)
    }

    open() { this.onopen?.() }
    say(message: unknown) { this.onmessage?.({data: JSON.stringify(message)}) }
    lose() { this.onclose?.() }
    close() {}
}

const RUNNING = {type: 'session', sorter_id: 1, plan_id: null, state: 'running', phase: 'waiting', reason: null,
    counts: [0, 0, 0, 0, 0, 0], last: null}

describe('watching the sorters', () => {
    beforeEach(() => {
        vi.useFakeTimers()
        vi.stubGlobal('WebSocket', FakeSocket)
        FakeSocket.made = []
        current.mockReset()
    })

    afterEach(() => {
        vi.unstubAllGlobals()
        vi.useRealTimers()
    })

    async function watching(errored = vi.fn()) {
        const {watchSorters} = await import('./sorterWatch')
        const watch = watchSorters(errored)
        watch.open()
        FakeSocket.made[0].open()
        return watch
    }

    it('takes the sorters, the session and the errors a sorter sends', async () => {
        const errored = vi.fn()
        const watch = await watching(errored)
        FakeSocket.made[0].say({type: 'sorters', sorters: [{id: 1, name: '', online: true}, {id: 2, name: 'B', online: false}]})
        FakeSocket.made[0].say(RUNNING)
        FakeSocket.made[0].say({type: 'sorter_error', sorter_id: 1, code: 'driver'})
        expect(watch.online.value.map(sorter => sorter.id)).toEqual([1])
        expect(watch.session.value?.state).toBe('running')
        expect(errored).toHaveBeenCalledWith('driver')
        expect(current).not.toHaveBeenCalled()
    })

    it('fetches the session again after a reconnect and clears one the server no longer has', async () => {
        const watch = await watching()
        FakeSocket.made[0].say(RUNNING)
        current.mockResolvedValue(null)
        FakeSocket.made[0].lose()
        await vi.advanceTimersByTimeAsync(1000)
        FakeSocket.made[1].open()
        await vi.runAllTicks()
        await Promise.resolve()
        expect(current).toHaveBeenCalledTimes(1)
        expect(watch.session.value).toBeNull()
    })

    it('shows the view as lost once every try failed, and not on a close of its own', async () => {
        const watch = await watching()
        for (let attempt = 0; attempt < RETRY_ATTEMPTS; attempt++) {
            FakeSocket.made.at(-1)!.lose()
            await vi.advanceTimersByTimeAsync(60000)
        }
        FakeSocket.made.at(-1)!.lose()
        expect(watch.lost.value).toBe(true)
        const quiet = await watching()
        const made = FakeSocket.made.length
        quiet.close()
        FakeSocket.made.at(-1)!.lose()
        await vi.advanceTimersByTimeAsync(60000)
        expect(FakeSocket.made.length).toBe(made)
        expect(quiet.lost.value).toBe(false)
    })
})
