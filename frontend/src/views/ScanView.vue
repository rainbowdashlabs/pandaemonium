<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref, watch} from 'vue'
import {ApiError} from '../api/client'
import {addToCollection, changeEntry, fetchLocations, type Location} from '../api/collection'
import LocationSelect from '../components/collection/LocationSelect.vue'
import CheckStatus from '../components/checks/CheckStatus.vue'
import CardFinder from '../components/scan/CardFinder.vue'
import {containPlacement, type Outline, slotOutlines} from '../components/scan/overlay'
import {placeOf, type Review, ReviewBoard} from '../components/scan/reviews'
import {
    beep, guideRect, loadKeepPrinting, shownName, saveKeepPrinting, type ScanCard, type ScanMessage, scanSettings, type ScanSource, scanUrl,
    type SetupMessage,
} from '../components/scan/scanSocket'
import {type DeckSummary, fetchDecks, scanIntoDeck, undoDeckScan} from '../api/decks'
import {i18n, t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const MAX_WIDTH = 1600
const FRAME_INTERVAL_MS = 333
const toast = useToast()

interface Added {
    entryId: number
    quantity: number
    card: ScanCard
    setCode: string | null
    deckId: number | null
    source: ScanSource | null
    undone: boolean
}

const video = ref<HTMLVideoElement | null>(null)
const overlay = ref<HTMLCanvasElement | null>(null)
const locations = ref<Location[]>([])
const location = ref<number | null>(null)
const deck = ref<number | null>(null)
const decks = ref<DeckSummary[]>([])
const fromStock = ref(true)
const targetItems = computed(() => [
    {label: t('scan.toCollection'), value: 'collection'},
    ...decks.value.map(entry => ({label: t('scan.toDeck', {name: entry.name}), value: String(entry.id)})),
])
const target = computed({
    get: () => deck.value === null ? 'collection' : String(deck.value),
    set: (value: string) => {
        deck.value = value === 'collection' ? null : Number(value)
    },
})
const running = ref(false)
const status = ref<'idle' | 'starting' | 'scanning' | 'unavailable' | 'denied' | 'closed'>('idle')
const best = ref<ScanCard | null>(null)
const added = ref<Added[]>([])
const reviews = ref<Review[]>([])
let board = new ReviewBoard()
const sound = ref(true)
const keepPrinting = ref(loadKeepPrinting())
const mode = ref<'scan' | 'setup'>('scan')
const setup = ref<SetupMessage | null>(null)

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
            video: {facingMode: 'environment', width: {ideal: 1920}, height: {ideal: 1080}}, audio: false,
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
 * Opens a socket for the current location and mode; the handlers of a socket replaced by a newer
 * one do nothing, so switching the location or the mode keeps the camera running.
 */
function connect() {
    closeSocket()
    waiting = false
    setup.value = null
    board = new ReviewBoard()
    const current = new WebSocket(scanUrl(window.location, {locationId: location.value, deckId: deck.value, mode: mode.value}))
    current.binaryType = 'arraybuffer'
    socket = current
    current.onopen = () => {
        if (socket !== current) return
        sendSettings()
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

/** Sends the current camera picture, scaled down to MAX_WIDTH, unless the answer to the last one is still out; larger frames give the slots of a scan sheet enough pixels. */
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
    if (message.type === 'setup') {
        setup.value = message
        const color = message.ready ? '#22c55e' : '#f59e0b'
        draw(message.slots.map(corners => ({corners, color, label: null})), message.width, message.height, false)
        return
    }
    const onSheet = message.template !== null
    best.value = onSheet ? null : message.slots[0]?.best ?? null
    draw(slotOutlines(message.slots, onSheet), message.width, message.height, !onSheet)
    for (const card of message.added) {
        added.value.unshift({entryId: card.entry_id, quantity: card.quantity, card: card.card, setCode: card.set_code,
            deckId: deck.value, source: card.source, undone: false})
        for (const entry of added.value) if (entry.entryId === card.entry_id) entry.quantity = card.quantity
    }
    board.see(message.slots.map((slot, index) => ({place: placeOf(onSheet, message.slots.length, index), status: slot.status})))
    for (const review of message.reviews) {
        reviews.value = board.add(reviews.value, {id: review.review_id, candidates: review.candidates,
            locationId: location.value, deckId: deck.value, place: placeOf(onSheet, message.slots.length, review.slot)})
    }
    if (sound.value && audio && message.added.length) beep(audio)
    else if (sound.value && audio && message.reviews.length) beep(audio, 440, 0.2)
}

/** Draws the outlines over the video (the card, or a sheet's slots) with their labels, and the guide frame when scanning without a sheet. */
function draw(outlines: Outline[], width: number, height: number, guideFrame: boolean) {
    const canvas = overlay.value
    const element = video.value
    if (!canvas || !element) return
    canvas.width = element.clientWidth
    canvas.height = element.clientHeight
    const context = canvas.getContext('2d')
    if (!context) return
    context.clearRect(0, 0, canvas.width, canvas.height)
    const {x: left, y: top, scale} = containPlacement(canvas.width, canvas.height, width, height)
    const at = (x: number, y: number): [number, number] => [left + x * scale, top + y * scale]
    if (guideFrame) {
        const guide = guideRect(width, height)
        context.setLineDash([8, 8])
        context.strokeStyle = 'rgba(255, 255, 255, 0.6)'
        context.lineWidth = 2
        context.strokeRect(...at(guide.x, guide.y), guide.width * scale, guide.height * scale)
    }
    context.setLineDash([])
    context.lineWidth = 4
    context.font = '600 13px sans-serif'
    for (const {corners, color, label} of outlines) {
        context.strokeStyle = color
        context.beginPath()
        corners.forEach(([x, y], index) => index === 0 ? context.moveTo(...at(x, y)) : context.lineTo(...at(x, y)))
        context.closePath()
        context.stroke()
        if (label) drawLabel(context, label, color, at(...corners[0]))
    }
}

/** A card name on a dark tag at the top left corner of its slot. */
function drawLabel(context: CanvasRenderingContext2D, label: string, color: string, [x, y]: [number, number]) {
    const width = context.measureText(label).width + 10
    context.fillStyle = 'rgba(0, 0, 0, 0.7)'
    context.fillRect(x, y, width, 20)
    context.fillStyle = color
    context.fillText(label, x + 5, y + 14)
}

function stop() {
    running.value = false
    clearTimeout(nextFrame)
    closeSocket()
    releaseCamera()
    status.value = 'idle'
    best.value = null
}

/** Takes back one added card: one copy less in the collection, or, scanned into a deck, out of the deck and back where it came from. */
async function undo(entry: Added) {
    try {
        if (entry.deckId !== null) await undoDeckScan(entry.deckId, entry.entryId, entry.source)
        else await changeEntry(entry.entryId, {quantity: entry.quantity - 1})
        entry.undone = true
        for (const other of added.value) if (other.entryId === entry.entryId) other.quantity -= 1
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** Books the card picked in a review like a scan: into the collection at the review's location, or into its deck. */
/** Books one card picked by hand like a scan: into the deck (taken from the stock if wanted) or into the collection at the location; returns whether it worked. */
async function book(card: ScanCard, printingId: string | null, locationId: number | null, deckId: number | null): Promise<boolean> {
    try {
        if (deckId !== null) {
            const result = await scanIntoDeck(deckId, card.oracle_id, printingId, fromStock.value)
            added.value.unshift({entryId: result.entry_id, quantity: result.quantity, card, setCode: result.set_code,
                deckId, source: result.source, undone: false})
        } else {
            const entry = await addToCollection({oracle_id: card.oracle_id, quantity: 1, location_id: locationId,
                foil: false, printing_id: printingId ?? undefined})
            added.value.unshift({entryId: entry.id, quantity: entry.quantity, card, setCode: entry.set_code, deckId: null,
                source: null, undone: false})
        }
        if (sound.value && audio) beep(audio)
        return true
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
        return false
    }
}

/** Books the card picked in a review like a scan, at the review's location or into its deck. */
async function choose(review: Review, card: ScanCard) {
    const printingId = keepPrinting.value || card.basic_land ? card.printing_id : null
    if (await book(card, printingId, review.locationId, review.deckId)) {
        reviews.value = reviews.value.filter(other => other.id !== review.id)
    }
}

function dismiss(review: Review) {
    reviews.value = reviews.value.filter(other => other.id !== review.id)
}

/** Sets how the open socket books cards to the switches, which may have changed while it was connecting. */
function sendSettings() {
    if (socket?.readyState === WebSocket.OPEN) socket.send(scanSettings(keepPrinting.value, fromStock.value))
}

watch(keepPrinting, value => {
    saveKeepPrinting(value)
    sendSettings()
})
watch(fromStock, () => sendSettings())

watch([location, deck, mode], () => {
    if (running.value) connect()
})

/** The question above a review: which card it was, or which card lies on the sheet or in a numbered slot. */
function reviewHint(review: Review): string {
    if (review.place === 'free') return t('scan.reviewHint')
    if (review.place === 'sheet') return t('scan.reviewHintSheet')
    return t('scan.reviewHintSlot', {slot: review.place})
}

/** The text of a setup check: what is fine, or what to change (a milder text for a warning where one exists); the sheet check has its own text for no sheet at all. */
function checkText(check: SetupMessage['checks'][number]): string {
    const base = `checks.${check.code}`
    const variants = check.code === 'setup.sheet' && check.params.found === undefined ? ['missing']
        : check.status === 'ok' || check.status === 'info' ? ['ok'] : [check.status, 'problem']
    const key = variants.map(variant => `${base}.${variant}`).find(candidate => i18n.global.te(candidate))
    return key ? t(key, check.params) : check.code
}

onMounted(async () => {
    try {
        [locations.value, decks.value] = await Promise.all([fetchLocations(), fetchDecks()])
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
        <UFormField :label="t('scan.target')" class="w-52">
          <USelect v-model="target" :items="targetItems" class="w-full"/>
        </UFormField>
        <UFormField v-if="deck === null" :label="t('scan.location')" class="w-52">
          <LocationSelect v-model="location" :locations="locations"/>
        </UFormField>
        <UButton v-if="!running" icon="i-lucide-camera" :loading="status === 'starting'" :label="t('scan.start')" @click="start"/>
        <UButton v-else icon="i-lucide-square" color="neutral" variant="outline" :label="t('scan.stop')" @click="stop"/>
        <UButton :icon="mode === 'setup' ? 'i-lucide-scan-line' : 'i-lucide-settings-2'" color="neutral" variant="outline"
                 :label="mode === 'setup' ? t('scan.toScan') : t('scan.toSetup')" @click="mode = mode === 'setup' ? 'scan' : 'setup'"/>
        <UButton to="/scannen/vorlage" icon="i-lucide-printer" color="neutral" variant="outline" :label="t('templates.link')"/>
        <USwitch v-model="keepPrinting" :label="t('scan.keepPrinting')" :description="t('scan.keepPrintingHint')"/>
        <USwitch v-if="deck !== null" v-model="fromStock" :label="t('scan.fromStock')" :description="t('scan.fromStockHint')"/>
        <UButton :icon="sound ? 'i-lucide-volume-2' : 'i-lucide-volume-x'" color="neutral" variant="ghost"
                 :aria-label="t('scan.sound')" :aria-pressed="sound" @click="sound = !sound"/>
      </div>
    </div>

    <UAlert v-if="status === 'unavailable'" color="warning" variant="subtle" :title="t('scan.unavailable')"/>
    <UAlert v-if="status === 'denied'" color="warning" variant="subtle" :title="t('scan.denied')"/>
    <UAlert v-if="status === 'closed'" color="warning" variant="subtle" :title="t('scan.closed')"/>

    <div class="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <div class="relative self-start overflow-hidden rounded-md bg-black">
        <video ref="video" class="block w-full object-contain" :class="{'aspect-video': !running}" muted playsinline/>
        <canvas ref="overlay" class="pointer-events-none absolute inset-0 h-full w-full"/>
        <div v-if="running && best" class="absolute bottom-2 left-2 rounded bg-black/70 px-2 py-1 text-sm text-white">
          {{ shownName(best) }}
        </div>
        <div v-if="!running" class="absolute inset-0 flex items-center justify-center p-6 text-center text-white/80">
          {{ t('scan.idle') }}
        </div>
      </div>

      <div v-if="mode === 'setup'" class="flex flex-col gap-3">
        <h2 class="eyebrow m-0">{{ t('scan.setupTitle') }}</h2>
        <p class="m-0 text-sm text-muted">{{ t('scan.setupIntro') }}</p>
        <p v-if="!running" class="m-0 text-sm">{{ t('scan.setupStart') }}</p>
        <ul v-else-if="setup" class="m-0 flex list-none flex-col gap-2 p-0">
          <li v-for="check in setup.checks" :key="check.code">
            <CheckStatus :status="check.status" labels="scan.status">{{ checkText(check) }}</CheckStatus>
          </li>
        </ul>
        <UButton v-if="running && setup?.ready" icon="i-lucide-scan-line" :label="t('scan.setupDone')" class="self-start" @click="mode = 'scan'"/>
      </div>

      <div v-else class="flex flex-col gap-4">
        <section class="flex flex-col gap-2">
          <h2 class="eyebrow m-0">{{ t('scan.findTitle') }}</h2>
          <CardFinder :choose-printing="keepPrinting" @pick="(card, printingId) => book(card, printingId, location, deck)"/>
        </section>
        <section v-if="reviews.length" class="flex flex-col gap-2">
          <h2 class="eyebrow m-0">{{ t('scan.reviewTitle', {count: reviews.length}) }}</h2>
          <UCard v-for="review in reviews" :key="review.id">
            <p class="m-0 mb-2 text-sm text-muted">{{ reviewHint(review) }}</p>
            <div class="flex flex-wrap gap-2">
              <button v-for="card in review.candidates" :key="card.oracle_id" type="button"
                      class="flex w-24 flex-col items-center gap-1 rounded-md border border-default p-1 text-center text-xs hover:border-primary focus-visible:outline-2 focus-visible:outline-primary"
                      :title="card.printed_name ? card.name : undefined" @click="choose(review, card)">
                <img v-if="card.image_normal" :src="card.image_normal" alt="" loading="lazy" class="w-full rounded-sm"/>
                <span class="line-clamp-2">{{ shownName(card) }}</span>
              </button>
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
                <span class="truncate font-medium">{{ shownName(entry.card) }}</span>
                <span v-if="entry.setCode" class="text-xs text-muted">{{ entry.setCode.toUpperCase() }}</span>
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
