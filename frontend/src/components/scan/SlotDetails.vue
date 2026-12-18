<script setup lang="ts">
import {t} from '../../i18n'
import {percent, type ScanSlot} from './scanSocket'

/**
 * What the recognition saw in the last frame, slot by slot: status, the candidates with their
 * similarity, the margin between the first two, and what OCR read on the name line with how sure
 * it was and how closely it matched the card.
 */
defineProps<{ slots: ScanSlot[], template: string | null, width: number, height: number }>()
</script>

<template>
  <section class="flex flex-col gap-2">
    <div class="flex flex-wrap items-baseline justify-between gap-2">
      <h2 class="eyebrow m-0">{{ t('scan.details.title') }}</h2>
      <span class="text-xs text-muted">
        {{ template ? t('scan.details.sheet', {template}) : t('scan.details.free') }} · {{ width }} × {{ height }}
      </span>
    </div>
    <p v-if="!slots.length" class="m-0 text-sm text-muted">{{ t('scan.details.none') }}</p>
    <div class="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
      <div v-for="(slot, index) in slots" :key="index" class="flex flex-col gap-1 rounded-md border border-default p-2 text-xs">
        <div class="flex items-center justify-between gap-2">
          <span class="font-semibold">{{ slots.length > 1 ? t('scan.details.slot', {slot: index + 1}) : t('scan.details.card') }}</span>
          <UBadge size="sm" color="neutral" variant="subtle" :label="t(`scan.slotStatus.${slot.status}`)"/>
        </div>
        <template v-if="slot.details.candidates.length">
          <div v-for="(candidate, rank) in slot.details.candidates" :key="rank" class="flex justify-between gap-2"
               :class="{'font-medium': rank === 0, 'text-muted': rank > 0}">
            <span class="truncate">{{ candidate.printed_name ?? candidate.name }} <span class="text-muted">{{ candidate.set_code.toUpperCase() }}</span></span>
            <span class="tabular-nums">{{ percent(candidate.similarity) }}</span>
          </div>
          <span class="text-muted">{{ t('scan.details.margin', {margin: percent(slot.details.margin)}) }}</span>
        </template>
        <span class="text-muted">
          {{ slot.details.read_name
            ? t('scan.details.read', {name: slot.details.read_name, confidence: percent(slot.details.read_confidence),
                                      match: percent(slot.details.name_similarity)})
            : t('scan.details.notRead') }}
        </span>
        <span v-if="slot.details.read_collector" class="text-muted">
          {{ t(slot.details.printing_read ? 'scan.details.collectorDecided' : 'scan.details.collector',
               {line: slot.details.read_collector}) }}
        </span>
      </div>
    </div>
  </section>
</template>
