/**
 * A WebRTC message passed through the pairing's sockets to set up the live picture; `peer` names
 * the watching page, set by the server on the way to the phone and by the phone on the way back.
 */
export type RtcSignal = (
    | { type: 'rtc', kind: 'offer' | 'answer', sdp: string }
    | { type: 'rtc', kind: 'candidate', candidate: RTCIceCandidateInit }
    | { type: 'rtc', kind: 'bye' }
    ) & { peer?: string }

/** How long the page waits for the live picture before it shows that none comes. */
export const LIVE_TIMEOUT_MS = 15000
/** The highest bitrate the phone sends the live picture at, in bits per second: enough for card text at full HD. */
export const LIVE_MAX_BITRATE = 6_000_000

function candidateSignal(candidate: RTCIceCandidate): RtcSignal {
    return {type: 'rtc', kind: 'candidate', candidate: {candidate: candidate.candidate, sdpMid: candidate.sdpMid,
        sdpMLineIndex: candidate.sdpMLineIndex}}
}

/**
 * The page's side of the live picture: offers to receive one video, hands the phone's stream to
 * `shown` once it arrives, and reports `failed` when the connection breaks or no picture came
 * within LIVE_TIMEOUT_MS. Scanning does not depend on it.
 */
export class LiveViewer {
    private connection: RTCPeerConnection | null = null
    private timer: ReturnType<typeof setTimeout> | undefined
    private chain: Promise<void> = Promise.resolve()

    constructor(private readonly iceServers: RTCIceServer[], private readonly send: (signal: RtcSignal) => void,
                private readonly shown: (stream: MediaStream) => void, private readonly failed: () => void) {
    }

    /** Starts a new connection, replacing one that runs. */
    async start(): Promise<void> {
        this.close()
        const connection = new RTCPeerConnection({iceServers: this.iceServers})
        this.connection = connection
        connection.addTransceiver('video', {direction: 'recvonly'})
        connection.ontrack = event => {
            clearTimeout(this.timer)
            this.shown(event.streams[0] ?? new MediaStream([event.track]))
        }
        connection.onicecandidate = event => {
            if (event.candidate) this.send(candidateSignal(event.candidate))
        }
        connection.onconnectionstatechange = () => {
            if (connection === this.connection && connection.connectionState === 'failed') this.failed()
        }
        this.timer = setTimeout(() => {
            if (connection === this.connection && connection.connectionState !== 'connected') this.failed()
        }, LIVE_TIMEOUT_MS)
        const offer = await connection.createOffer()
        await connection.setLocalDescription(offer)
        this.send({type: 'rtc', kind: 'offer', sdp: offer.sdp ?? ''})
    }

    /**
     * Takes the phone's answer and candidates one after another, so a candidate that arrives while
     * the answer is still being applied waits for it instead of being refused.
     */
    handle(signal: RtcSignal): Promise<void> {
        this.chain = this.chain.then(() => this.step(signal)).catch(() => undefined)
        return this.chain
    }

    private async step(signal: RtcSignal): Promise<void> {
        const connection = this.connection
        if (!connection) return
        if (signal.kind === 'answer') await connection.setRemoteDescription({type: 'answer', sdp: signal.sdp})
        else if (signal.kind === 'candidate') await connection.addIceCandidate(signal.candidate)
        else if (signal.kind === 'bye') this.close()
    }

    /** Ends the connection, telling the phone. */
    stop(): void {
        if (this.connection) this.send({type: 'rtc', kind: 'bye'})
        this.close()
    }

    private close(): void {
        clearTimeout(this.timer)
        this.connection?.close()
        this.connection = null
    }
}

/**
 * The phone's side of the live picture: answers each watching page's offer with its camera's
 * video track and passes candidates, one connection per page (`peer`). A new offer of a page
 * replaces its connection; `bye` ends it. The track is sent for detail: up to LIVE_MAX_BITRATE,
 * keeping the resolution and giving up frame rate when the network is short, since the page
 * shows cards to read rather than motion.
 */
/** Sets a sender to keep the resolution at up to LIVE_MAX_BITRATE; a browser that refuses keeps its defaults. */
async function forDetail(sender: RTCRtpSender): Promise<void> {
    const parameters = sender.getParameters()
    if (!parameters.encodings?.length) parameters.encodings = [{}]
    parameters.encodings[0].maxBitrate = LIVE_MAX_BITRATE
    parameters.degradationPreference = 'maintain-resolution'
    await sender.setParameters(parameters).catch(() => undefined)
}

export class LiveSender {
    private readonly connections = new Map<string, RTCPeerConnection>()
    private chain: Promise<void> = Promise.resolve()

    constructor(private readonly iceServers: () => RTCIceServer[], private readonly stream: () => MediaStream | null,
                private readonly send: (signal: RtcSignal) => void) {
    }

    /** Takes the pages' messages one after another, so candidates wait for the offer they belong to. */
    handle(signal: RtcSignal): Promise<void> {
        this.chain = this.chain.then(() => this.step(signal)).catch(() => {
            if (signal.kind === 'offer' && signal.peer) this.end(signal.peer)
        })
        return this.chain
    }

    private async step(signal: RtcSignal): Promise<void> {
        const peer = signal.peer
        if (!peer) return
        if (signal.kind === 'offer') {
            const camera = this.stream()
            if (!camera) return
            this.end(peer)
            const connection = new RTCPeerConnection({iceServers: this.iceServers()})
            this.connections.set(peer, connection)
            const senders = camera.getVideoTracks().map(track => {
                track.contentHint = 'detail'
                return connection.addTrack(track, camera)
            })
            connection.onicecandidate = event => {
                if (event.candidate) this.send({...candidateSignal(event.candidate), peer})
            }
            await connection.setRemoteDescription({type: 'offer', sdp: signal.sdp})
            const answer = await connection.createAnswer()
            await connection.setLocalDescription(answer)
            await Promise.all(senders.map(forDetail))
            this.send({type: 'rtc', kind: 'answer', sdp: answer.sdp ?? '', peer})
        } else if (signal.kind === 'candidate') {
            await this.connections.get(peer)?.addIceCandidate(signal.candidate)
        } else if (signal.kind === 'bye') {
            this.end(peer)
        }
    }

    /** Ends every connection, such as when the camera stops. */
    close(): void {
        for (const peer of [...this.connections.keys()]) this.end(peer)
    }

    private end(peer: string): void {
        this.connections.get(peer)?.close()
        this.connections.delete(peer)
    }
}
