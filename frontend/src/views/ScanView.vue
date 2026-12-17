<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref, watch} from 'vue'
import {ApiError} from '../api/client'
import {addToCollection, changeEntry, fetchLocations, type Location} from '../api/collection'
import LocationSelect from '../components/collection/LocationSelect.vue'
import {beep, guideRect, type ScanCard, type ScanMessage, scanUrl} from '../components/scan/scanSocket'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const MAX_WIDTH = 960
const FRAME_INTERVAL_MS = 333
const toast = useToast()

interface Added {
    entryId: number
    quantity: number
    card: ScanCard
    undone: boolean
}

interface Review {
    id: string
    candidates: ScanCard[]
    locationId: number | null
}

const video = ref<HTMLVideoElement | null>(null)
const overlay = ref<HTMLCanvasElement | null>(null)
const locations = ref<Location[]>([])
const location = ref<number | null>(null)
const running = ref(false)
const status = ref<'idle' | 'starting' | 'scanning' | 'unavailable' | 'denied' | 'closed'>('idle')
const best = ref<ScanCard | null>(null)
const added = ref<Added[]>([])
const reviews = ref<Review[]>([])
const sound = ref(true)

let stream: MediaStream | null = null
let socket: WebSocket | null = null
let waiting = false
let lastSent = 0
let nextFrame: ReturnType<typeof setTimeout> | undefined
let disposed = false
let audio: AudioContext | null = null
const capture = document.createElement('canvas')

const addedCount = computed(() => added.value.filter(entry => !entry.undone).length)

/** Opens the camera, then the socket, and starts sending frames; the camera needs HTTPS or localhost. */
async function start() {
    if (!navigator.mediaDevices?.getUserMedia) {
        status.value = 'unavailable'
        return
    }
    status.value = 'starting'
    releaseCamera()
    let opened: MediaStream
    try {
        opened = await navigator.mediaDevices.getUserMedia({
            video: {facingMode: 'environment', width: {ideal: 1280}, height: {ideal: 720}}, audio: false,
        })
    } catch {
        status.value = 'denied'
        return
    }
    if (disposed) {
        opened.getTracks().forEach(track => track.stop())
        return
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
        return
    }
    if (disposed) {
        releaseCamera()
        return
    }
    audio ??= new AudioContext()
    running.value = true
    connect()
}

/**
 * Opens a socket for the current location; the handlers of a socket replaced by a newer one do
 * nothing, so switching the location keeps the scan running.
 */
function connect() {
    closeSocket()
    waiting = false
    const current = new WebSocket(scanUrl(window.location, location.value))
    current.binaryType = 'arraybuffer'
    socket = current
    current.onopen = () => {
        if (socket !== current) return
        status.value = 'scanning'
        scheduleFrame()
    }
    current.onmessage = event => {
        if (socket !== current) return
        waiting = false
        handle(JSON.parse(event.data as string) as ScanMessage)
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

function closeSocket() {
    const previous = socket
    socket = null
    previous?.close()
}

/** Sends the next frame once FRAME_INTERVAL_MS have passed since the last one, so about three frames a second go out. */
function scheduleFrame() {
    clearTimeout(nextFrame)
    nextFrame = setTimeout(() => void sendFrame(), Math.max(0, lastSent + FRAME_INTERVAL_MS - performance.now()))
}

function releaseCamera() {
    stream?.getTracks().forEach(track => track.stop())
    stream = null
    if (video.value) video.value.srcObject = null
}

/** Sends the current camera picture, scaled down to MAX_WIDTH, unless the answer to the last one is still out. */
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

function handle(message: ScanMessage) {
    if (message.type === 'error') {
        toast.add({title: errorMessage(new ApiError(400, message.detail)), color: 'error'})
        return
    }
    best.value = message.best
    draw(message.corners, message.width, message.height)
    if (message.type === 'added') {
        added.value.unshift({entryId: message.entry_id, quantity: message.quantity, card: message.card, undone: false})
        for (const entry of added.value) if (entry.entryId === message.entry_id) entry.quantity = message.quantity
        if (sound.value && audio) beep(audio)
    } else if (message.type === 'review') {
        reviews.value.unshift({id: message.review_id, candidates: message.candidates, locationId: location.value})
        if (sound.value && audio) beep(audio, 440, 0.2)
    }
}

/** Draws the guide frame and, when found, the card's outline over the video. */
function draw(corners: [number, number][] | null, width: number, height: number) {
    const canvas = overlay.value
    const element = video.value
    if (!canvas || !element) return
    canvas.width = element.clientWidth
    canvas.height = element.clientHeight
    const context = canvas.getContext('2d')
    if (!context) return
    context.clearRect(0, 0, canvas.width, canvas.height)
    const scaleX = canvas.width / width
    const scaleY = canvas.height / height
    const guide = guideRect(width, height)
    context.setLineDash([8, 8])
    context.strokeStyle = 'rgba(255, 255, 255, 0.6)'
    context.lineWidth = 2
    context.strokeRect(guide.x * scaleX, guide.y * scaleY, guide.width * scaleX, guide.height * scaleY)
    if (!corners) return
    context.setLineDash([])
    context.strokeStyle = '#22c55e'
    context.lineWidth = 4
    context.beginPath()
    corners.forEach(([x, y], index) => index === 0 ? context.moveTo(x * scaleX, y * scaleY) : context.lineTo(x * scaleX, y * scaleY))
    context.closePath()
    context.stroke()
}

function stop() {
    running.value = false
    clearTimeout(nextFrame)
    closeSocket()
    releaseCamera()
    status.value = 'idle'
    best.value = null
}

async function undo(entry: Added) {
    try {
        await changeEntry(entry.entryId, {quantity: entry.quantity - 1})
        entry.undone = true
        for (const other of added.value) if (other.entryId === entry.entryId) other.quantity -= 1
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function choose(review: Review, card: ScanCard) {
    try {
        const entry = await addToCollection({oracle_id: card.oracle_id, quantity: 1, location_id: review.locationId,
            foil: false, printing_id: card.printing_id})
        added.value.unshift({entryId: entry.id, quantity: entry.quantity, card, undone: false})
        reviews.value = reviews.value.filter(other => other.id !== review.id)
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

function dismiss(review: Review) {
    reviews.value = reviews.value.filter(other => other.id !== review.id)
}

watch(location, () => {
    if (running.value) connect()
})

onMounted(async () => {
    try {
        locations.value = await fetchLocations()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
})
onBeforeUnmount(() => {
    disposed = true
    stop()
    void audio?.close()
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div class="flex flex-col">
        <h1 class="headline m-0 text-3xl">{{ t('scan.title') }}</h1>
        <p class="m-0 max-w-2xl text-sm text-muted">{{ t('scan.intro') }}</p>
      </div>
      <div class="flex flex-wrap items-end gap-2">
        <UFormField :label="t('scan.location')" class="w-52">
          <LocationSelect v-model="location" :locations="locations"/>
        </UFormField>
        <UButton v-if="!running" icon="i-lucide-camera" :loading="status === 'starting'" :label="t('scan.start')" @click="start"/>
        <UButton v-else icon="i-lucide-square" color="neutral" variant="outline" :label="t('scan.stop')" @click="stop"/>
        <UButton to="/scannen/vorlage" icon="i-lucide-printer" color="neutral" variant="outline" :label="t('templates.link')"/>
        <UButton :icon="sound ? 'i-lucide-volume-2' : 'i-lucide-volume-x'" color="neutral" variant="ghost"
                 :aria-label="t('scan.sound')" :aria-pressed="sound" @click="sound = !sound"/>
      </div>
    </div>

    <UAlert v-if="status === 'unavailable'" color="warning" variant="subtle" :title="t('scan.unavailable')"/>
    <UAlert v-if="status === 'denied'" color="warning" variant="subtle" :title="t('scan.denied')"/>
    <UAlert v-if="status === 'closed'" color="warning" variant="subtle" :title="t('scan.closed')"/>

    <div class="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <div class="relative overflow-hidden rounded-md bg-black">
        <video ref="video" class="block aspect-video w-full object-contain" muted playsinline/>
        <canvas ref="overlay" class="pointer-events-none absolute inset-0 h-full w-full"/>
        <div v-if="running && best" class="absolute bottom-2 left-2 rounded bg-black/70 px-2 py-1 text-sm text-white">
          {{ best.name }}
        </div>
        <div v-if="!running" class="absolute inset-0 flex items-center justify-center p-6 text-center text-white/80">
          {{ t('scan.idle') }}
        </div>
      </div>

      <div class="flex flex-col gap-4">
        <section v-if="reviews.length" class="flex flex-col gap-2">
          <h2 class="eyebrow m-0">{{ t('scan.reviewTitle', {count: reviews.length}) }}</h2>
          <UCard v-for="review in reviews" :key="review.id">
            <p class="m-0 mb-2 text-sm text-muted">{{ t('scan.reviewHint') }}</p>
            <div class="flex flex-wrap gap-2">
              <UButton v-for="card in review.candidates" :key="card.oracle_id" size="sm" color="neutral" variant="outline"
                       :label="card.name" @click="choose(review, card)"/>
              <UButton size="sm" color="neutral" variant="ghost" :label="t('scan.none')" @click="dismiss(review)"/>
            </div>
          </UCard>
        </section>

        <section class="flex flex-col gap-2">
          <h2 class="eyebrow m-0">{{ t('scan.addedTitle', {count: addedCount}) }}</h2>
          <p v-if="!added.length" class="m-0 text-sm text-muted">{{ t('scan.nothingYet') }}</p>
          <ul class="m-0 flex max-h-[60vh] list-none flex-col divide-y divide-default overflow-y-auto p-0">
            <li v-for="(entry, index) in added" :key="index" class="flex items-center gap-3 py-1.5"
                :class="{'opacity-50 line-through': entry.undone}">
              <img v-if="entry.card.image_normal" :src="entry.card.image_normal" alt="" class="h-12 rounded-sm"/>
              <span class="flex min-w-0 grow flex-col">
                <span class="truncate font-medium">{{ entry.card.name }}</span>
                <span class="text-xs text-muted">{{ entry.card.set_code.toUpperCase() }}</span>
              </span>
              <UButton v-if="!entry.undone" size="sm" color="neutral" variant="ghost" icon="i-lucide-undo-2"
                       :aria-label="t('scan.undo')" @click="undo(entry)"/>
            </li>
          </ul>
        </section>
      </div>
    </div>
  </div>
</template>
