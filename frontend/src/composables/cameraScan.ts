import {onBeforeUnmount, type Ref, ref} from 'vue'

const MAX_WIDTH = 1600
const FRAME_INTERVAL_MS = 333

/** Where a camera scan stands: not started, opening the camera, sending frames, or why it cannot. */
export type CameraStatus = 'idle' | 'starting' | 'scanning' | 'unavailable' | 'denied' | 'closed'

/** What a camera scan does with its socket: where it connects, and what happens when it opens and answers. */
export interface CameraScanHandlers {
    url: () => string
    opened?: (send: (text: string) => void) => void
    answered: (message: unknown) => void
}

interface TorchCapabilities extends MediaTrackCapabilities {
    torch?: boolean
}

/**
 * The camera and frame loop of a scan page: opens the rear camera into `video`, connects the
 * socket and sends one frame (scaled to MAX_WIDTH, JPEG) about every FRAME_INTERVAL_MS, always
 * waiting for the answer to the last one. `reconnect` swaps the socket while the camera keeps
 * running; the handlers of a replaced socket do nothing. The torch can be switched where the
 * camera offers one. While the camera runs the screen is kept on where the browser allows it.
 * Everything stops when the page goes away.
 */
export function useCameraScan(video: Ref<HTMLVideoElement | null>, handlers: CameraScanHandlers) {
    const running = ref(false)
    const status = ref<CameraStatus>('idle')
    const torchAvailable = ref(false)
    const torch = ref(false)
    let stream: MediaStream | null = null
    let socket: WebSocket | null = null
    let waiting = false
    let lastSent = 0
    let nextFrame: ReturnType<typeof setTimeout> | undefined
    let disposed = false
    let wakeLock: WakeLockSentinel | null = null
    const capture = document.createElement('canvas')

    /** Keeps the screen on while the camera runs, where the browser allows it, so a phone lying over the cards does not lock. */
    async function keepAwake() {
        if (!running.value || document.visibilityState !== 'visible' || wakeLock) return
        try {
            wakeLock = await navigator.wakeLock?.request('screen') ?? null
            wakeLock?.addEventListener('release', () => {
                wakeLock = null
            })
        } catch {
            wakeLock = null
        }
    }

    function onVisibility() {
        void keepAwake()
    }

    /** Opens the camera, then the socket, and starts sending frames; the camera needs HTTPS or localhost. Returns whether it started. */
    async function start(): Promise<boolean> {
        if (!navigator.mediaDevices?.getUserMedia) {
            status.value = 'unavailable'
            return false
        }
        status.value = 'starting'
        releaseCamera()
        let opened: MediaStream
        try {
            opened = await navigator.mediaDevices.getUserMedia({
                video: {facingMode: 'environment', width: {ideal: 1920}, height: {ideal: 1080}}, audio: false,
            })
        } catch {
            status.value = 'denied'
            return false
        }
        if (disposed) {
            opened.getTracks().forEach(track => track.stop())
            return false
        }
        stream = opened
        try {
            if (video.value) {
                video.value.srcObject = stream
                await video.value.play()
            }
        } catch {
            releaseCamera()
            status.value = 'unavailable'
            return false
        }
        if (disposed) {
            releaseCamera()
            return false
        }
        const track = stream.getVideoTracks()[0]
        torchAvailable.value = Boolean((track?.getCapabilities?.() as TorchCapabilities | undefined)?.torch)
        torch.value = false
        running.value = true
        void keepAwake()
        reconnect()
        return true
    }

    /** Opens a new socket in place of the current one, keeping the camera running. */
    function reconnect() {
        closeSocket()
        waiting = false
        const current = new WebSocket(handlers.url())
        current.binaryType = 'arraybuffer'
        socket = current
        current.onopen = () => {
            if (socket !== current) return
            handlers.opened?.(text => send(text))
            status.value = 'scanning'
            scheduleFrame()
        }
        current.onmessage = event => {
            if (socket !== current) return
            waiting = false
            handlers.answered(JSON.parse(event.data as string))
            scheduleFrame()
        }
        current.onclose = () => {
            if (socket !== current) return
            socket = null
            if (running.value) status.value = 'closed'
            running.value = false
            releaseCamera()
        }
    }

    /** Sends a text message on the open socket, if there is one. */
    function send(text: string) {
        if (socket?.readyState === WebSocket.OPEN) socket.send(text)
    }

    function closeSocket() {
        const previous = socket
        socket = null
        previous?.close()
    }

    function scheduleFrame() {
        clearTimeout(nextFrame)
        nextFrame = setTimeout(() => void sendFrame(), Math.max(0, lastSent + FRAME_INTERVAL_MS - performance.now()))
    }

    function releaseCamera() {
        void wakeLock?.release().catch(() => undefined)
        wakeLock = null
        stream?.getTracks().forEach(track => track.stop())
        stream = null
        torchAvailable.value = false
        torch.value = false
        if (video.value) video.value.srcObject = null
    }

    async function sendFrame() {
        const element = video.value
        if (!running.value || waiting || !socket || socket.readyState !== WebSocket.OPEN) return
        if (!element?.videoWidth) {
            scheduleFrame()
            return
        }
        const scale = Math.min(1, MAX_WIDTH / element.videoWidth)
        capture.width = Math.round(element.videoWidth * scale)
        capture.height = Math.round(element.videoHeight * scale)
        capture.getContext('2d')?.drawImage(element, 0, 0, capture.width, capture.height)
        const blob = await new Promise<Blob | null>(resolve => capture.toBlob(resolve, 'image/jpeg', 0.8))
        if (!socket || socket.readyState !== WebSocket.OPEN) return
        if (!blob) {
            scheduleFrame()
            return
        }
        waiting = true
        lastSent = performance.now()
        socket.send(await blob.arrayBuffer())
    }

    /** Switches the torch on or off where the camera offers one. */
    async function setTorch(on: boolean) {
        const track = stream?.getVideoTracks()[0]
        if (!track || !torchAvailable.value) return
        try {
            await track.applyConstraints({advanced: [{torch: on} as MediaTrackConstraintSet]})
            torch.value = on
        } catch {
            torchAvailable.value = false
        }
    }

    /** Stops the frames, the socket and the camera. */
    function stop() {
        running.value = false
        clearTimeout(nextFrame)
        closeSocket()
        releaseCamera()
        status.value = 'idle'
    }

    document.addEventListener('visibilitychange', onVisibility)
    onBeforeUnmount(() => {
        disposed = true
        document.removeEventListener('visibilitychange', onVisibility)
        stop()
    })

    /** The camera's stream while it runs, for the live picture of a paired phone. */
    function currentStream(): MediaStream | null {
        return stream
    }

    return {running, status, torchAvailable, torch, start, stop, reconnect, send, setTorch, currentStream}
}
