import {afterEach, describe, expect, it, vi} from 'vitest'
import {LIVE_MAX_BITRATE, LiveSender, LiveViewer, type RtcSignal} from './livePicture'

class FakeSender {
    parameters: Record<string, unknown> = {encodings: []}
    getParameters() { return this.parameters }
    async setParameters(parameters: Record<string, unknown>) { this.parameters = parameters }
}

class FakeConnection {
    static made: FakeConnection[] = []
    ontrack: ((event: { streams: unknown[], track: unknown }) => void) | null = null
    onicecandidate: ((event: { candidate: unknown }) => void) | null = null
    onconnectionstatechange: (() => void) | null = null
    connectionState = 'new'
    remote: unknown = null
    tracks: unknown[] = []
    closed = false

    constructor(readonly config: unknown) {
        FakeConnection.made.push(this)
    }

    addTransceiver() {}
    senders: FakeSender[] = []
    addTrack(track: unknown) {
        this.tracks.push(track)
        const sender = new FakeSender()
        this.senders.push(sender)
        return sender
    }
    async createOffer() { return {type: 'offer', sdp: 'offer-sdp'} }
    async createAnswer() { return {type: 'answer', sdp: 'answer-sdp'} }
    async setLocalDescription() {}
    async setRemoteDescription(description: unknown) { this.remote = description }
    async addIceCandidate() {}
    close() { this.closed = true }
}

describe('live picture', () => {
    afterEach(() => {
        vi.unstubAllGlobals()
        vi.useRealTimers()
        FakeConnection.made = []
    })

    it('offers to receive, shows the stream and reports a missing picture', async () => {
        vi.useFakeTimers()
        vi.stubGlobal('RTCPeerConnection', FakeConnection)
        const sent: RtcSignal[] = []
        const failed = vi.fn()
        const shown = vi.fn()
        const viewer = new LiveViewer([{urls: 'stun:x'}], signal => sent.push(signal), shown, failed)
        await viewer.start()
        expect(sent).toEqual([{type: 'rtc', kind: 'offer', sdp: 'offer-sdp'}])
        await viewer.handle({type: 'rtc', kind: 'answer', sdp: 'answer-sdp'})
        expect(FakeConnection.made[0].remote).toEqual({type: 'answer', sdp: 'answer-sdp'})
        vi.advanceTimersByTime(16000)
        expect(failed).toHaveBeenCalledTimes(1)
        FakeConnection.made[0].ontrack?.({streams: ['stream'], track: 'track'})
        expect(shown).toHaveBeenCalledWith('stream')
        viewer.stop()
        expect(sent.at(-1)).toEqual({type: 'rtc', kind: 'bye'})
        expect(FakeConnection.made[0].closed).toBe(true)
    })

    it('answers an offer with the camera track and stops on bye', async () => {
        vi.stubGlobal('RTCPeerConnection', FakeConnection)
        const sent: RtcSignal[] = []
        const track = {contentHint: ''}
        const camera = {getVideoTracks: () => [track]} as unknown as MediaStream
        const sender = new LiveSender(() => [], () => camera, signal => sent.push(signal))
        await sender.handle({type: 'rtc', kind: 'offer', sdp: 'offer-sdp', peer: 'a'})
        await sender.handle({type: 'rtc', kind: 'offer', sdp: 'offer-sdp', peer: 'b'})
        expect(FakeConnection.made[0].tracks).toEqual([track])
        expect(track.contentHint).toBe('detail')
        expect(FakeConnection.made[0].senders[0].parameters).toEqual(
            {encodings: [{maxBitrate: LIVE_MAX_BITRATE}], degradationPreference: 'maintain-resolution'})
        expect(sent).toEqual([{type: 'rtc', kind: 'answer', sdp: 'answer-sdp', peer: 'a'},
            {type: 'rtc', kind: 'answer', sdp: 'answer-sdp', peer: 'b'}])
        await sender.handle({type: 'rtc', kind: 'bye', peer: 'a'})
        expect([FakeConnection.made[0].closed, FakeConnection.made[1].closed]).toEqual([true, false])
        await sender.handle({type: 'rtc', kind: 'offer', sdp: 'ignored'})
        expect(FakeConnection.made).toHaveLength(2)
    })

    it('applies a candidate only after the offer it belongs to', async () => {
        const order: string[] = []
        class SlowConnection extends FakeConnection {
            async setRemoteDescription(description: unknown) {
                await new Promise(resolve => setTimeout(resolve, 20))
                order.push('remote')
                this.remote = description
            }

            async addIceCandidate() {
                if (!this.remote) throw new Error('InvalidStateError')
                order.push('candidate')
            }
        }
        vi.stubGlobal('RTCPeerConnection', SlowConnection)
        const track = {contentHint: ''}
        const camera = {getVideoTracks: () => [track]} as unknown as MediaStream
        const sender = new LiveSender(() => [], () => camera, () => undefined)
        void sender.handle({type: 'rtc', kind: 'offer', sdp: 'offer-sdp', peer: 'a'})
        await sender.handle({type: 'rtc', kind: 'candidate', candidate: {candidate: 'c'}, peer: 'a'})
        expect(order).toEqual(['remote', 'candidate'])
    })

    it('sends nothing without a camera', async () => {
        vi.stubGlobal('RTCPeerConnection', FakeConnection)
        const sent: RtcSignal[] = []
        await new LiveSender(() => [], () => null, signal => sent.push(signal)).handle({type: 'rtc', kind: 'offer', sdp: 'x', peer: 'a'})
        expect(sent).toEqual([])
    })
})
