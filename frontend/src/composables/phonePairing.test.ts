import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import {RETRY_ATTEMPTS} from './retry'

const current = vi.fn()

vi.mock('../api/pairing', () => ({
    createPairing: vi.fn(),
    currentPairing: () => current(),
    endPairing: vi.fn(() => Promise.resolve()),
    watchUrl: (_location: unknown, token: string) => `wss://test/watch?pairing=${token}`,
}))

class FakeSocket {
    static made: FakeSocket[] = []
    static OPEN = 1
    readyState = 0
    onopen: (() => void) | null = null
    onmessage: ((event: { data: string }) => void) | null = null
    onclose: ((event: { code: number }) => void) | null = null
    sent: string[] = []

    constructor(readonly url: string) {
        FakeSocket.made.push(this)
    }

    open() {
        this.readyState = FakeSocket.OPEN
        this.onopen?.()
    }

    lose() {
        this.onclose?.({code: 1006})
    }

    send(text: string) { this.sent.push(text) }
    close() {}
}

const PAIRING = {token: 'abc', expires_at: '', ice_servers: [], phone_connected: false}

describe('watching a pairing', () => {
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

    async function watching(ended = vi.fn()) {
        const {usePhonePairing} = await import('./phonePairing')
        const opened = vi.fn()
        current.mockResolvedValue(PAIRING)
        const phone = usePhonePairing({opened, answered: vi.fn(), ended})
        await phone.resume()
        FakeSocket.made[0].open()
        return {phone, opened, ended}
    }

    it('watches the same pairing again after a lost connection and sends its settings anew', async () => {
        const {phone, opened} = await watching()
        FakeSocket.made[0].lose()
        expect(phone.reconnecting.value).toBe(true)
        expect(phone.pairing.value?.token).toBe('abc')
        await vi.advanceTimersByTimeAsync(1000)
        expect(FakeSocket.made).toHaveLength(2)
        FakeSocket.made[1].open()
        expect(phone.reconnecting.value).toBe(false)
        expect(opened).toHaveBeenCalledTimes(2)
    })

    it('waits longer after each failed try and keeps trying while the server is away', async () => {
        const {phone} = await watching()
        current.mockRejectedValue(new Error('offline'))
        FakeSocket.made[0].lose()
        await vi.advanceTimersByTimeAsync(1000)
        await vi.advanceTimersByTimeAsync(1999)
        expect(FakeSocket.made).toHaveLength(1)
        current.mockResolvedValue(PAIRING)
        await vi.advanceTimersByTimeAsync(1)
        expect(FakeSocket.made).toHaveLength(2)
        expect(phone.reconnecting.value).toBe(true)
    })

    it('ends when the pairing is gone or no longer to be reached', async () => {
        const gone = await watching()
        current.mockResolvedValue(null)
        FakeSocket.made[0].lose()
        await vi.advanceTimersByTimeAsync(1000)
        expect(gone.ended).toHaveBeenCalledOnce()
        expect(gone.phone.pairing.value).toBeNull()

        FakeSocket.made = []
        const away = await watching()
        current.mockRejectedValue(new Error('offline'))
        FakeSocket.made[0].lose()
        await vi.advanceTimersByTimeAsync(RETRY_ATTEMPTS * 30000)
        expect(away.ended).toHaveBeenCalledOnce()
        expect(away.phone.reconnecting.value).toBe(false)
    })
})
