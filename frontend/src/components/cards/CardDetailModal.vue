<script setup lang="ts">
import {type Capture, captureImageUrl, fetchCaptures} from '../../api/captures'
import {formatEuro} from '../../api/prices'
import {ref, watch} from 'vue'
import {type CardDetail, fetchCard} from '../../api/cards'
import {t, i18n} from '../../i18n'
import {errorMessage} from '../../i18n/errors'
import SymbolText from './SymbolText.vue'

/** Shows one card: image, rules text, tags, legality in the common formats and its printings. */
const props = defineProps<{ oracleId: string | null }>()
const emit = defineEmits<{ close: [] }>()

const FORMATS = ['commander', 'standard', 'pioneer', 'modern', 'legacy', 'vintage', 'pauper'] as const

const card = ref<CardDetail | null>(null)
const error = ref('')

const scans = ref<Capture[]>([])

watch(() => props.oracleId, async id => {
    card.value = null
    scans.value = []
    error.value = ''
    if (!id) return
    try {
        const [found, kept] = await Promise.all([fetchCard(id), fetchCaptures({oracle_id: id, limit: 12}).catch(() => null)])
        card.value = found
        scans.value = kept?.captures ?? []
    } catch (failure) {
        error.value = errorMessage(failure)
    }
}, {immediate: true})

function tagLabel(tag: string): string {
    const key = `tags.${tag}`
    return i18n.global.te(key) ? t(key) : tag
}
</script>

<template>
  <UModal :open="oracleId !== null" :title="card?.name ?? t('cards.loading')" :ui="{content: 'max-w-3xl'}"
          @update:open="open => { if (!open) emit('close') }">
    <template #body>
      <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
      <div v-else-if="card" class="grid gap-5 md:grid-cols-[260px_1fr]">
        <img v-if="card.image_normal" :src="card.image_normal" :alt="card.name" class="w-full rounded-[4.75%/3.5%]"/>
        <div class="flex flex-col gap-3">
          <div class="flex flex-wrap items-center gap-2">
            <SymbolText v-if="card.mana_cost" :text="card.mana_cost"/>
            <span class="text-muted">{{ card.type_line }}</span>
            <span v-if="card.price_eur !== null" class="text-sm">{{ t('prices.from', {price: formatEuro(card.price_eur)}) }}</span>
          </div>
          <p v-if="card.price_eur !== null" class="m-0 text-xs text-muted">{{ t('prices.source') }}</p>
          <p class="m-0 whitespace-pre-line"><SymbolText :text="card.oracle_text"/></p>
          <div v-if="card.tags.length" class="flex flex-wrap gap-1">
            <UBadge v-for="tag in card.tags" :key="tag" color="neutral" variant="subtle" :label="tagLabel(tag)"/>
          </div>
          <div class="flex flex-wrap gap-1">
            <UBadge v-for="format in FORMATS" :key="format" variant="subtle"
                    :color="card.legalities[format] === 'legal' ? 'success' : card.legalities[format] === 'restricted' ? 'warning' : 'neutral'"
                    :label="`${t(`formats.${format}`)}: ${t(`legality.${card.legalities[format] ?? 'not_legal'}`)}`"/>
          </div>
          <div v-if="scans.length" class="flex flex-col gap-1">
            <h3 class="eyebrow m-0">{{ t('captures.yourScans', {count: scans.length}) }}</h3>
            <div class="flex gap-2 overflow-x-auto">
              <img v-for="scan in scans" :key="scan.id" :src="captureImageUrl(scan.id)" loading="lazy"
                   :alt="t('captures.yourScan')" :title="new Date(scan.captured_at).toLocaleString('de-DE')"
                   class="h-28 shrink-0 rounded-sm"/>
            </div>
          </div>
          <div v-if="card.printings.length" class="flex flex-col gap-1">
            <h3 class="eyebrow m-0">{{ t('cards.printings', {count: card.printings.length}, card.printings.length) }}</h3>
            <ul class="m-0 max-h-40 list-none overflow-y-auto p-0 text-sm">
              <li v-for="printing in card.printings" :key="printing.scryfall_id" class="py-0.5">
                {{ printing.set_name }} <span class="text-muted">({{ printing.set_code.toUpperCase() }} {{ printing.collector_number }})</span>
                <span v-if="printing.price_eur !== null" class="text-muted"> · {{ formatEuro(printing.price_eur) }}</span>
                <span v-if="printing.price_eur_foil !== null" class="text-muted"> · {{ t('prices.foil', {price: formatEuro(printing.price_eur_foil)}) }}</span>
                <span v-if="printing.lang !== 'en'" class="text-muted"> · {{ printing.lang.toUpperCase() }}<template v-if="printing.printed_name">: {{ printing.printed_name }}</template></span>
              </li>
            </ul>
          </div>
        </div>
      </div>
    </template>
  </UModal>
</template>
