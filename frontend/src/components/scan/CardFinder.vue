<script setup lang="ts">
import {onBeforeUnmount, ref, watch} from 'vue'
import {type CardSummary, fetchCard, type Printing, searchCards} from '../../api/cards'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'
import {asScanned, needsPrinting, PRINTING_LIMIT} from './finder'
import type {ScanCard} from './scanSocket'

/**
 * Finds a card the camera cannot read by its name (English or a printed name such as the German
 * one) and shows the hits as images. A pick is emitted as a scanned card; when the printing
 * matters (`choosePrinting`, or a basic land) its newest PRINTING_LIMIT printings are shown as
 * images to pick from first. After a pick the search closes and the field is empty again for the
 * next card.
 */
const props = defineProps<{ choosePrinting: boolean }>()
const emit = defineEmits<{ pick: [card: ScanCard, printingId: string | null] }>()

const LIMIT = 12
const text = ref('')
const hits = ref<CardSummary[]>([])
const chosen = ref<CardSummary | null>(null)
const printings = ref<Printing[]>([])
const error = ref('')
let debounce: ReturnType<typeof setTimeout> | undefined
let latest = 0

watch(text, value => {
    clearTimeout(debounce)
    chosen.value = null
    debounce = setTimeout(() => void search(value), 250)
})

async function search(value: string) {
    const request = ++latest
    if (value.trim().length < 2) {
        hits.value = []
        error.value = ''
        return
    }
    try {
        const page = await searchCards({q: value.trim(), limit: LIMIT})
        if (request === latest) {
            hits.value = page.cards
            error.value = ''
        }
    } catch (failure) {
        if (request === latest) error.value = errorMessage(failure)
    }
}

/** Empties the field and closes the hits, cancelling a search still under way. */
function reset() {
    clearTimeout(debounce)
    latest += 1
    text.value = ''
    hits.value = []
    printings.value = []
    chosen.value = null
}

async function pick(card: CardSummary) {
    error.value = ''
    if (!needsPrinting(props.choosePrinting, card.type_line)) {
        emit('pick', asScanned(card, null), null)
        reset()
        return
    }
    try {
        printings.value = (await fetchCard(card.oracle_id)).printings.slice(0, PRINTING_LIMIT)
        chosen.value = card
    } catch (failure) {
        error.value = errorMessage(failure)
    }
}

function pickPrinting(printing: Printing) {
    if (!chosen.value) return
    error.value = ''
    emit('pick', asScanned(chosen.value, printing), printing.scryfall_id)
    reset()
}

onBeforeUnmount(() => clearTimeout(debounce))
</script>

<template>
  <div class="flex flex-col gap-2">
    <UInput v-model="text" icon="i-lucide-search" :placeholder="t('scan.findPlaceholder')" :aria-label="t('scan.findTitle')"/>
    <p v-if="error" class="m-0 text-sm text-error">{{ error }}</p>
    <template v-if="chosen">
      <p class="m-0 text-sm text-muted">{{ t('scan.findPrinting', {name: chosen.name}) }}</p>
      <div class="grid grid-cols-3 gap-2 sm:grid-cols-4">
        <button v-for="printing in printings" :key="printing.scryfall_id" type="button"
                class="flex flex-col items-center gap-1 rounded-md border border-default p-1 text-center text-xs hover:border-primary focus-visible:outline-2 focus-visible:outline-primary"
                @click="pickPrinting(printing)">
          <img v-if="printing.image_normal" :src="printing.image_normal" alt="" loading="lazy" class="w-full rounded-sm"/>
          <span>{{ printing.set_code.toUpperCase() }} {{ printing.collector_number }}<template v-if="printing.lang !== 'en'"> · {{ printing.lang.toUpperCase() }}</template></span>
        </button>
      </div>
      <UButton class="self-start" size="sm" color="neutral" variant="ghost" :label="t('scan.findBack')" @click="chosen = null"/>
    </template>
    <div v-else-if="hits.length" class="grid grid-cols-3 gap-2 sm:grid-cols-4">
      <button v-for="card in hits" :key="card.oracle_id" type="button"
              class="flex flex-col items-center gap-1 rounded-md border border-default p-1 text-center text-xs hover:border-primary focus-visible:outline-2 focus-visible:outline-primary"
              @click="pick(card)">
        <img v-if="card.image_normal" :src="card.image_normal" alt="" loading="lazy" class="w-full rounded-sm"/>
        <span class="line-clamp-2">{{ card.printed_name ?? card.name }}</span>
      </button>
    </div>
  </div>
</template>
