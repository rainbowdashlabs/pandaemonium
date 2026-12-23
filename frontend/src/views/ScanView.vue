<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref, watch} from 'vue'
import {ApiError} from '../api/client'
import {addToCollection, changeEntry, fetchLocations, type Location, refinishCopy} from '../api/collection'
import LocationSelect from '../components/collection/LocationSelect.vue'
import CheckStatus from '../components/checks/CheckStatus.vue'
import CardFinder from '../components/scan/CardFinder.vue'
import SlotDetails from '../components/scan/SlotDetails.vue'
import {cropFraming, drawOverlay, type Outline, settledCrop, slotOutlines, slotsCrop, WHOLE_FRAME} from '../components/scan/overlay'
import {placeOf, type Review, ReviewBoard} from '../components/scan/reviews'
import {
    beep, type FrameMessage, loadKeepPrinting, percent, shownName, saveKeepPrinting, type ScanCard, type ScanMessage, scanSettings,
    type ScanSource, scanUrl,
    type SetupMessage,
} from '../components/scan/scanSocket'
import {type DeckSummary, fetchDeck, fetchDecks, scanIntoDeck, undoDeckScan} from '../api/decks'
import {dismissCapture, moreCandidates, supersedeCapture} from '../api/captures'
import {useCameraScan} from '../composables/cameraScan'
import {LiveViewer, type RtcSignal} from '../composables/livePicture'
import {usePhonePairing} from '../composables/phonePairing'
import {phonePageUrl, targetMessage} from '../api/pairing'
import {type DeckCheck, fetchCheck, finishCheck, tickCard, untickCard} from '../api/deckChecks'
import {useRoute, useRouter} from 'vue-router'
import {currentSession, fetchPlans, type SortPlan} from '../api/sorter'
import {codeText} from '../components/sorter/codes'
import {pickedPlace} from '../components/sorter/sorted'
import SortPanel from '../components/sorter/SortPanel.vue'
import {useSorterWatch} from '../composables/sorterWatch'
import {i18n, t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const toast = useToast()
const route = useRoute()
const router = useRouter()

/** A copy counted for the running deck check, newest first, to take back while checking. */
interface Ticked {
    key: number
    card: ScanCard
    undone: boolean
}

let tickKeys = 0

const check = ref<DeckCheck | null>(null)
const checkDeckName = ref('')
const ticks = ref<Ticked[]>([])
const checkId = computed(() => check.value?.id ?? null)

interface Added {
    entryId: number
    quantity: number
    card: ScanCard
    setCode: string | null
    foil: boolean
    deckId: number | null
    source: ScanSource | null
    undone: boolean
}

const video = ref<HTMLVideoElement | null>(null)
const overlay = ref<HTMLCanvasElement | null>(null)
const field = ref<HTMLElement | null>(null)
const FIELD_MAX_HEIGHT_SHARE = 0.5
const fieldWidth = ref(0)
const windowHeight = ref(window.innerHeight)
const frameSize = ref<{ width: number, height: number } | null>(null)
const crop = ref(WHOLE_FRAME)
const framing = computed(() => frameSize.value && fieldWidth.value
    ? cropFraming(fieldWidth.value, windowHeight.value * FIELD_MAX_HEIGHT_SHARE, frameSize.value.width,
                  frameSize.value.height, crop.value)
    : null)
let fieldObserver: ResizeObserver | null = null

/**
 * Shows the part of the frame a scan sheet's slots lie in, at most FIELD_MAX_HEIGHT_SHARE of the
 * window high, so the details below stay in view; without a sheet the whole frame.
 */
function frame(width: number, height: number, sheetSlots: [number, number][][] | null) {
    frameSize.value = {width, height}
    crop.value = sheetSlots ? settledCrop(crop.value, slotsCrop(sheetSlots, width, height)) : WHOLE_FRAME
}

watch(field, element => {
    fieldObserver?.disconnect()
    fieldObserver = null
    if (!element) return
    fieldObserver = new ResizeObserver(([entry]) => { fieldWidth.value = entry.contentRect.width })
    fieldObserver.observe(element)
})

function measureWindow() {
    windowHeight.value = window.innerHeight
}
const locations = ref<Location[]>([])
const location = ref<number | null>(null)
const deck = ref<number | null>(null)
const decks = ref<DeckSummary[]>([])
const fromStock = ref(true)
const foil = ref(false)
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
const best = ref<ScanCard | null>(null)
const lastFrame = ref<FrameMessage | null>(null)
const exhausted = ref(new Set<string>())
const loadingMore = ref<string | null>(null)
const added = ref<Added[]>([])
const reviews = ref<Review[]>([])
let board = new ReviewBoard()
const sound = ref(true)
const keepPrinting = ref(loadKeepPrinting())
const mode = ref<'scan' | 'setup'>('scan')
const setup = ref<SetupMessage | null>(null)

let audio: AudioContext | null = null

const sorter = useSorterWatch(code => toast.add({title: codeText(code), color: 'warning'}))
const plans = ref<SortPlan[]>([])
const sorting = computed(() => sorter.session.value !== null && ['starting', 'running', 'paused'].includes(sorter.session.value.state))

const addedCount = computed(() => added.value.filter(entry => !entry.undone).length)

const camera = useCameraScan(video, {
    url: () => scanUrl(window.location, {locationId: location.value, deckId: deck.value, mode: mode.value, checkId: checkId.value}),
    opened: send => send(scanSettings(keepPrinting.value, fromStock.value, foil.value)),
    answered: message => handle(message as ScanMessage),
})
const {running, status, torchAvailable, torch} = camera

function toggleTorch() {
    void camera.setTorch(!torch.value)
}

const phone = usePhonePairing({
    opened: send => {
        send(targetMessage(location.value, deck.value, checkId.value))
        send(scanSettings(keepPrinting.value, fromStock.value, foil.value))
    },
    answered: message => handle(message as ScanMessage),
    signalled: signal => void viewer?.handle(signal).catch(() => undefined),
    ended: () => toast.add({title: t('scan.pairingEnded'), color: 'warning'}),
})
const {pairing, phoneConnected, reconnecting} = phone
const liveShown = ref(false)
const liveFailed = ref(false)
const LIVE_RETRIES = 3
let viewer: LiveViewer | null = null
let retries = 0

/**
 * Shows the paired phone's camera live in the camera field while it is connected; scanning goes on
 * without it. A picture that breaks off is connected anew, up to LIVE_RETRIES times in a row; no
 * picture at all shows that none is possible.
 */
function startLive(retry = false) {
    stopLive()
    if (!retry) retries = 0
    if (!pairing.value) return
    viewer = new LiveViewer(pairing.value.ice_servers, (signal: RtcSignal) => phone.send(JSON.stringify(signal)), stream => {
        liveShown.value = true
        liveFailed.value = false
        retries = 0
        if (video.value) {
            video.value.srcObject = stream
            void video.value.play().catch(() => undefined)
        }
    }, () => {
        if (retries < LIVE_RETRIES) {
            retries += 1
            startLive(true)
        } else {
            liveFailed.value = true
        }
    })
    void viewer.start().catch(() => { liveFailed.value = true })
}

function stopLive() {
    viewer?.stop()
    viewer = null
    liveShown.value = false
    liveFailed.value = false
    if (video.value && !running.value) video.value.srcObject = null
}

watch(phoneConnected, connected => {
    if (connected) startLive()
    else stopLive()
})
const pairingQr = ref('')
const pairingLink = computed(() => phone.pairing.value ? phonePageUrl(window.location, phone.pairing.value.token) : '')

/** Pairs a phone in place of this page's camera: the page shows a QR code for the phone, then what the phone films. */
async function pairPhone() {
    stop()
    mode.value = 'scan'
    board = new ReviewBoard()
    try {
        await phone.pair()
        await drawPairingQr()
        audio ??= new AudioContext()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** Draws the QR code of the pairing's phone page, so a phone that left can come back. */
async function drawPairingQr() {
    const {default: QRCode} = await import('qrcode')
    pairingQr.value = await QRCode.toString(pairingLink.value, {type: 'svg', margin: 1})
}

/** Opens the camera and starts scanning; the camera needs HTTPS or localhost. */
async function start() {
    setup.value = null
    board = new ReviewBoard()
    if (await camera.start()) audio ??= new AudioContext()
}

/** Scans with a new socket for the current location, deck and mode, keeping the camera running. */
function connect() {
    setup.value = null
    board = new ReviewBoard()
    camera.reconnect()
}

function handle(message: ScanMessage) {
    if (message.type === 'error') {
        toast.add({title: errorMessage(new ApiError(400, message.detail)), color: 'error'})
        return
    }
    if (message.type === 'setup') {
        setup.value = message
        const color = message.ready ? '#22c55e' : '#f59e0b'
        frame(message.width, message.height, message.slots)
        draw(message.slots.map(corners => ({corners, color, label: null})), message.width, message.height, false)
        return
    }
    const onSheet = message.template !== null
    lastFrame.value = message
    frame(message.width, message.height,
          onSheet ? message.slots.flatMap(slot => slot.corners ? [slot.corners] : []) : null)
    best.value = onSheet ? null : message.slots[0]?.best ?? null
    draw(slotOutlines(message.slots, onSheet), message.width, message.height, !onSheet)
    for (const card of message.added) {
        added.value.unshift({entryId: card.entry_id, quantity: card.quantity, card: card.card, setCode: card.set_code,
            foil: card.foil, deckId: deck.value, source: card.source, undone: false})
        for (const entry of added.value) if (entry.entryId === card.entry_id) entry.quantity = card.quantity
    }
    board.see(message.slots.map((slot, index) => ({place: placeOf(onSheet, message.slots.length, index), status: slot.status})))
    for (const review of message.reviews) {
        const result = board.add(reviews.value, {id: review.review_id, captureId: review.capture_id, candidates: review.candidates,
            locationId: location.value, deckId: deck.value, place: placeOf(onSheet, message.slots.length, review.slot)})
        reviews.value = result.reviews
        if (result.replaced?.captureId) void supersedeCapture(result.replaced.captureId).catch(() => undefined)
    }
    if (message.ticked?.length) {
        for (const tick of message.ticked) ticks.value.unshift({key: ++tickKeys, card: tick.card, undone: false})
        void refreshCheck()
    }
    if (sound.value && audio && (message.added.length || message.ticked?.length)) beep(audio)
    else if (sound.value && audio && message.reviews.length) beep(audio, 440, 0.2)
}

function draw(outlines: Outline[], width: number, height: number, guideFrame: boolean) {
    if (overlay.value && video.value) drawOverlay(overlay.value, video.value, outlines, width, height, guideFrame)
}

function stop() {
    camera.stop()
    best.value = null
}

/**
 * Marks one added card as foil or not after the fact: only that copy changes finish, so it may
 * move to another entry, and the cards that shared its old or new entry show the counts after it.
 */
async function toggleFoil(entry: Added) {
    try {
        const result = await refinishCopy(entry.entryId, !entry.foil)
        const before = entry.entryId
        for (const other of added.value) {
            if (other === entry) continue
            if (result.id !== before && other.entryId === before) other.quantity -= 1
            if (other.entryId === result.id) other.quantity = result.quantity
        }
        entry.entryId = result.id
        entry.foil = result.foil
        entry.quantity = result.quantity
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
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

/** Books one card picked by hand like a scan: into the deck (taken from the stock if wanted) or into the collection at the location; returns whether it worked. */
async function book(card: ScanCard, printingId: string | null, locationId: number | null, deckId: number | null,
                    captureId: string | null = null): Promise<boolean> {
    try {
        if (deckId !== null) {
            const result = await scanIntoDeck(deckId, card.oracle_id, printingId, fromStock.value, foil.value, captureId)
            added.value.unshift({entryId: result.entry_id, quantity: result.quantity, card, setCode: result.set_code,
                foil: foil.value, deckId, source: result.source, undone: false})
        } else {
            const entry = await addToCollection({oracle_id: card.oracle_id, quantity: 1, location_id: locationId,
                foil: foil.value, printing_id: printingId ?? undefined, capture_id: captureId ?? undefined})
            added.value.unshift({entryId: entry.id, quantity: entry.quantity, card, setCode: entry.set_code, foil: entry.foil,
                deckId: null, source: null, undone: false})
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
    if (check.value) {
        try {
            check.value = await tickCard(check.value.id, card.oracle_id, card.printing_id, review.captureId)
            ticks.value.unshift({key: ++tickKeys, card, undone: false})
            reviews.value = reviews.value.filter(other => other.id !== review.id)
            if (sound.value && audio) beep(audio)
        } catch (failure) {
            toast.add({title: errorMessage(failure), color: 'error'})
        }
        return
    }
    const printingId = keepPrinting.value || card.basic_land ? card.printing_id : null
    const place = review.deckId === null
        ? await pickedPlace(sorter.session.value?.plan_id, card.oracle_id, printingId, foil.value, review.locationId,
            failure => toast.add({title: errorMessage(failure), color: 'warning'}))
        : {locationId: review.locationId, placement: null}
    if (await book(card, printingId, place.locationId, review.deckId, review.captureId)) {
        if (place.placement) {
            const label = place.placement.label ? ` (${place.placement.label})` : ''
            toast.add({title: t('sorter.belongsIn', {bin: place.placement.bin + 1, label}), color: 'info'})
        }
        reviews.value = reviews.value.filter(other => other.id !== review.id)
    }
}

/** Loads the bin plans for the sort panel, again before each start, as they may have changed on their page. */
async function loadPlans() {
    try {
        plans.value = await fetchPlans()
    } catch {
        return
    }
}

/** Lowers the shown quantity of the entry the sort panel took a sorted card's copy out of; its last copy gone, it shows as undone. */
function sortedUndone(entryId: number | null) {
    const entry = added.value.find(other => other.entryId === entryId && other.deckId === null && !other.undone)
    if (!entry) return
    entry.quantity -= 1
    if (entry.quantity <= 0) entry.undone = true
}

/** Drops a review the scan could not decide, keeping its capture labelled as none of these. */
function dismiss(review: Review) {
    reviews.value = reviews.value.filter(other => other.id !== review.id)
    if (review.captureId) void dismissCapture(review.captureId).catch(() => undefined)
}

/** Loads the next most similar cards for a review the first suggestions did not fit; with none left the button goes. */
async function loadMore(review: Review) {
    if (!review.captureId) return
    loadingMore.value = review.id
    try {
        const found = await moreCandidates(review.captureId, review.candidates.map(card => card.oracle_id))
        if (!found.length) exhausted.value = new Set([...exhausted.value, review.id])
        reviews.value = reviews.value.map(other => other.id === review.id
            ? {...other, candidates: [...other.candidates, ...found]} : other)
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        loadingMore.value = null
    }
}

/** Sets how the open socket books cards to the switches. */
function sendSettings() {
    camera.send(scanSettings(keepPrinting.value, fromStock.value, foil.value))
    phone.send(scanSettings(keepPrinting.value, fromStock.value, foil.value))
}

watch(keepPrinting, value => {
    saveKeepPrinting(value)
    sendSettings()
})
watch([fromStock, foil], () => sendSettings())

watch([location, deck, mode], () => {
    if (running.value) connect()
    phone.send(targetMessage(location.value, deck.value))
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

/**
 * The deck check the page counts for, from the `pruefung` query, with its deck's name; none
 * without the query. A check that cannot be loaded (discarded, say) leaves check mode visibly:
 * the address loses the query and a toast shows why, so cards are not booked unnoticed. A
 * finished check opens its result instead.
 */
async function loadCheck() {
    const id = Number(route.query.pruefung)
    ticks.value = []
    if (!id) {
        check.value = null
        return
    }
    try {
        check.value = await fetchCheck(id)
        checkDeckName.value = (await fetchDeck(check.value.deck_id)).name
    } catch (failure) {
        check.value = null
        toast.add({title: errorMessage(failure), description: t('deckChecks.leftCheck'), color: 'warning'})
        await router.replace({name: 'Scan'})
        return
    }
    if (check.value.finished_at) await router.replace({name: 'DeckCheck', params: {id}})
}

/** Follows a change of the `pruefung` query while the page stays open: the scan and the phone count for the new target. */
watch(() => route.query.pruefung, async () => {
    await loadCheck()
    if (running.value) camera.reconnect()
    phone.send(targetMessage(location.value, deck.value, checkId.value))
})

async function refreshCheck() {
    if (!check.value) return
    try {
        check.value = await fetchCheck(check.value.id)
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** Takes back one counted copy of the check. */
async function untick(tick: Ticked) {
    if (!check.value) return
    try {
        check.value = await untickCard(check.value.id, tick.card.oracle_id)
        tick.undone = true
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** Ends the check and shows its result. */
async function endCheck() {
    if (!check.value) return
    try {
        const id = check.value.id
        stop()
        await finishCheck(id)
        await router.push({name: 'DeckCheck', params: {id}})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

onMounted(async () => {
    window.addEventListener('resize', measureWindow)
    void loadPlans()
    void currentSession().then(running => {
        if (running && !sorter.session.value) sorter.show(running)
    }).catch(() => undefined)
    try {
        await loadCheck()
        if (await phone.resume()) {
            await drawPairingQr()
            audio ??= new AudioContext()
        }
        [locations.value, decks.value] = await Promise.all([fetchLocations(), fetchDecks()])
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
})
onBeforeUnmount(() => {
    window.removeEventListener('resize', measureWindow)
    fieldObserver?.disconnect()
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
        <UFormField v-if="!check" :label="t('scan.target')" class="w-52">
          <USelect v-model="target" :items="targetItems" class="w-full"/>
        </UFormField>
        <UFormField v-if="!check && deck === null" :label="t('scan.location')" class="w-52">
          <LocationSelect v-model="location" :locations="locations"/>
        </UFormField>
        <UButton v-if="!running && !pairing" icon="i-lucide-camera" :loading="status === 'starting'" :label="t('scan.start')" @click="start"/>
        <UButton v-if="!pairing" icon="i-lucide-smartphone" color="neutral" variant="outline" :label="t('scan.pairPhone')"
                 @click="pairPhone"/>
        <UButton v-else icon="i-lucide-unlink" color="neutral" variant="outline" :label="t('scan.unpairPhone')" @click="phone.unpair()"/>
        <UButton v-if="running" icon="i-lucide-square" color="neutral" variant="outline" :label="t('scan.stop')" @click="stop"/>
        <UButton v-if="!pairing" :icon="mode === 'setup' ? 'i-lucide-scan-line' : 'i-lucide-settings-2'" color="neutral" variant="outline"
                 :label="mode === 'setup' ? t('scan.toScan') : t('scan.toSetup')" @click="mode = mode === 'setup' ? 'scan' : 'setup'"/>
        <UButton to="/scannen/vorlage" icon="i-lucide-printer" color="neutral" variant="outline" :label="t('templates.link')"/>
        <USwitch v-if="!check" v-model="keepPrinting" :label="t('scan.keepPrinting')" :description="t('scan.keepPrintingHint')"/>
        <USwitch v-if="!check" v-model="foil" :label="t('scan.foil')" :description="t('scan.foilHint')"/>
        <USwitch v-if="!check && deck !== null" v-model="fromStock" :label="t('scan.fromStock')" :description="t('scan.fromStockHint')"/>
        <UButton v-if="torchAvailable" :icon="torch ? 'i-lucide-flashlight' : 'i-lucide-flashlight-off'"
                 color="neutral" variant="ghost" :aria-label="t('scan.torch')" :aria-pressed="torch"
                 @click="toggleTorch"/>
        <UButton :icon="sound ? 'i-lucide-volume-2' : 'i-lucide-volume-x'" color="neutral" variant="ghost"
                 :aria-label="t('scan.sound')" :aria-pressed="sound" @click="sound = !sound"/>
      </div>
    </div>

    <UAlert v-if="status === 'reconnecting' || reconnecting" color="info" variant="subtle" :title="t('scan.reconnecting')"/>
    <UAlert v-if="status === 'unavailable'" color="warning" variant="subtle" :title="t('scan.unavailable')"/>
    <UAlert v-if="status === 'denied'" color="warning" variant="subtle" :title="t('scan.denied')"/>
    <UAlert v-if="status === 'closed'" color="warning" variant="subtle" :title="t('scan.closed')"/>

    <div class="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
      <UCard v-if="pairing && !phoneConnected" class="self-start">
        <div class="flex flex-wrap items-center gap-4">
          <div class="w-48 shrink-0 rounded bg-white p-1" role="img" :aria-label="t('scan.pairQr')" v-html="pairingQr"/>
          <div class="flex min-w-0 flex-col gap-2">
            <h2 class="eyebrow m-0">{{ t('scan.pairTitle') }}</h2>
            <p class="m-0 text-sm text-muted">{{ t('scan.pairIntro') }}</p>
            <a :href="pairingLink" class="break-all text-sm">{{ pairingLink }}</a>
          </div>
        </div>
      </UCard>
      <div v-else ref="field" class="relative self-start overflow-hidden rounded-md bg-black"
           :style="framing && (running || liveShown) ? {height: `${framing.height}px`} : undefined">
        <div :class="framing && (running || liveShown) ? 'absolute transition-all duration-300' : 'relative'"
             :style="framing && (running || liveShown) ? {left: `${framing.left}px`, top: `${framing.top}px`,
                     width: `${framing.frameWidth}px`, height: `${framing.frameHeight}px`} : undefined">
          <video ref="video" class="block h-full w-full object-contain"
                 :class="{'aspect-video': !running && !liveShown, 'max-h-[50vh]': !(framing && (running || liveShown))}"
                 muted playsinline/>
          <canvas ref="overlay" class="pointer-events-none absolute inset-0 h-full w-full"/>
        </div>
        <div v-if="running && best" class="absolute bottom-2 left-2 rounded bg-black/70 px-2 py-1 text-sm text-white">
          {{ shownName(best) }}
        </div>
        <div v-if="foil && (running || phoneConnected)" class="absolute right-2 top-2 rounded bg-warning px-2 py-1 text-sm font-semibold text-inverted">
          {{ t('scan.foilOn') }}
        </div>
        <div v-if="phoneConnected" class="absolute left-2 top-2 rounded bg-black/70 px-2 py-1 text-sm text-white">
          {{ t('scan.phoneFilming') }}
        </div>
        <div v-if="phoneConnected && !liveShown" class="absolute inset-0 flex items-center justify-center p-6 text-center text-white/80">
          {{ liveFailed ? t('scan.liveFailed') : t('scan.liveConnecting') }}
        </div>
        <div v-else-if="!running && !liveShown" class="absolute inset-0 flex items-center justify-center p-6 text-center text-white/80">
          {{ t('scan.idle') }}
        </div>
      </div>

      <SlotDetails v-if="mode === 'scan' && (running || phoneConnected) && lastFrame" :slots="lastFrame.slots"
                   :template="lastFrame.template" :width="lastFrame.width" :height="lastFrame.height"
                   class="lg:col-start-1 lg:row-start-2"/>

      <div v-if="mode === 'setup'" class="flex flex-col gap-3 lg:col-start-2 lg:row-span-2 lg:row-start-1">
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

      <div v-else class="flex flex-col gap-4 lg:col-start-2 lg:row-span-2 lg:row-start-1">
        <SortPanel v-if="sorter.online.value.length || sorter.session.value" :sorters="sorter.sorters.value"
                   :session="sorter.session.value" :plans="plans" :lost="sorter.lost.value" @show="sorter.show" @starting="loadPlans"
                   @undone="sortedUndone"/>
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
                <span v-if="card.by_name" class="tabular-nums text-muted" :title="t('scan.nameSimilarityHint')">
                  {{ t('scan.nameSimilarity', {percent: percent(card.similarity)}) }}
                </span>
                <span v-else class="tabular-nums text-muted" :title="t('scan.similarityHint')">{{ percent(card.similarity) }}</span>
              </button>
            </div>
            <div class="mt-2 flex flex-wrap gap-2">
              <UButton v-if="review.captureId && !exhausted.has(review.id)" size="sm" color="neutral" variant="outline"
                       icon="i-lucide-list-plus" :loading="loadingMore === review.id" :label="t('scan.more')" @click="loadMore(review)"/>
              <UButton size="sm" color="neutral" variant="ghost" :label="t('scan.none')" @click="dismiss(review)"/>
            </div>
          </UCard>
        </section>

        <section v-if="check" class="flex flex-col gap-2">
          <h2 class="eyebrow m-0">{{ t('deckChecks.scanTitle', {deck: checkDeckName}) }}</h2>
          <UProgress :model-value="check.ticked" :max="Math.max(check.expected, 1)"/>
          <p class="m-0 text-sm">{{ t('deckChecks.progress', {ticked: check.ticked, expected: check.expected}) }}
            <template v-if="check.extra"> · {{ t('deckChecks.extraCount', {count: check.extra}, check.extra) }}</template>
          </p>
          <div class="flex flex-wrap gap-2">
            <UButton size="sm" icon="i-lucide-flag" :label="t('deckChecks.finish')" @click="endCheck"/>
            <UButton size="sm" color="neutral" variant="outline" icon="i-lucide-list-checks" :label="t('deckChecks.showResult')"
                     :to="{name: 'DeckCheck', params: {id: check.id}}"/>
          </div>
          <ul class="m-0 flex max-h-[40vh] list-none flex-col divide-y divide-default overflow-y-auto p-0">
            <li v-for="tick in ticks" :key="tick.key" class="flex items-center gap-3 py-1.5"
                :class="{'opacity-50 line-through': tick.undone}">
              <img v-if="tick.card.image_normal" :src="tick.card.image_normal" alt="" class="h-12 rounded-sm"/>
              <span class="min-w-0 grow truncate font-medium">{{ shownName(tick.card) }}</span>
              <UButton v-if="!tick.undone" size="sm" color="neutral" variant="ghost" icon="i-lucide-undo-2"
                       :aria-label="t('scan.undo')" @click="untick(tick)"/>
            </li>
          </ul>
        </section>
        <section v-else class="flex flex-col gap-2">
          <h2 class="eyebrow m-0">{{ t('scan.addedTitle', {count: addedCount}) }}</h2>
          <p v-if="!added.length" class="m-0 text-sm text-muted">{{ t('scan.nothingYet') }}</p>
          <ul class="m-0 flex max-h-[60vh] list-none flex-col divide-y divide-default overflow-y-auto p-0">
            <li v-for="(entry, index) in added" :key="index" class="flex items-center gap-3 py-1.5"
                :class="{'opacity-50 line-through': entry.undone}">
              <img v-if="entry.card.image_normal" :src="entry.card.image_normal" alt="" class="h-12 rounded-sm"/>
              <span class="flex min-w-0 grow flex-col">
                <span class="truncate font-medium">{{ shownName(entry.card) }}</span>
                <span v-if="entry.setCode || entry.foil" class="text-xs text-muted">
                  {{ [entry.setCode?.toUpperCase(), entry.foil ? t('collection.foil') : null].filter(Boolean).join(' · ') }}
                </span>
              </span>
              <UButton v-if="!entry.undone" size="sm" :color="entry.foil ? 'warning' : 'neutral'"
                       :variant="entry.foil ? 'soft' : 'ghost'" icon="i-lucide-sparkles"
                       :aria-label="entry.foil ? t('scan.markPlain') : t('scan.markFoil')"
                       :title="entry.foil ? t('scan.markPlain') : t('scan.markFoil')" @click="toggleFoil(entry)"/>
              <UButton v-if="!entry.undone && !sorting" size="sm" color="neutral" variant="ghost" icon="i-lucide-undo-2"
                       :aria-label="t('scan.undo')" @click="undo(entry)"/>
            </li>
          </ul>
        </section>
      </div>
    </div>
  </div>
</template>
