<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import type {CardSummary} from '../../api/cards'
import {type Analysis, type AnalysisCheck, type Deck, fetchAnalysis} from '../../api/decks'
import {i18n, t} from '../../i18n'
import {curveBars} from './curve'
import {errorMessage} from '../../i18n/errors'

/**
 * The analysis of a deck: mana curve, key numbers, and every check against the targets as a
 * traffic light with icon and text; checks that fall short offer cards from the collection, which
 * the page adds on click. Reloads whenever the deck changes.
 */
const props = defineProps<{ deck: Deck }>()
const emit = defineEmits<{ add: [card: CardSummary] }>()

const analysis = ref<Analysis | null>(null)
const error = ref('')

const STATUS = {
    ok: {text: 'text-success', icon: 'i-lucide-circle-check'},
    warn: {text: 'text-warning', icon: 'i-lucide-circle-alert'},
    bad: {text: 'text-error', icon: 'i-lucide-circle-x'},
    info: {text: 'text-muted', icon: 'i-lucide-info'},
} as const

let latestRequest = 0

watch(() => props.deck, async deck => {
    const request = ++latestRequest
    try {
        const result = await fetchAnalysis(deck.id)
        if (request !== latestRequest) return
        analysis.value = result
        error.value = ''
    } catch (failure) {
        if (request === latestRequest) error.value = errorMessage(failure)
    }
}, {immediate: true})

const curve = computed(() => curveBars(analysis.value?.curve ?? {}))

function label(name: string, prefix: string): string {
    const key = `${prefix}.${name}`
    return i18n.global.te(key) ? t(key) : name
}

function checkText(check: AnalysisCheck): string {
    const params: Record<string, string | number> = {...check.params}
    if (typeof params.role === 'string') params.role = label(params.role, 'tags')
    if (typeof params.color === 'string') params.color = t(`colors.${params.color}`)
    return t(`checks.${check.code}`, params)
}
</script>

<template>
  <div class="flex flex-col gap-5">
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <template v-if="analysis">
      <div class="grid gap-3 sm:grid-cols-3">
        <UCard>
          <p class="eyebrow m-0">{{ t('analysis.averageManaValue') }}</p>
          <p class="headline m-0 text-3xl tabular-nums">{{ analysis.average_mana_value.toLocaleString('de-DE') }}</p>
        </UCard>
        <UCard>
          <p class="eyebrow m-0">{{ t('analysis.lands') }}</p>
          <p class="headline m-0 text-3xl tabular-nums">{{ analysis.lands }}</p>
        </UCard>
        <UCard>
          <p class="eyebrow m-0">{{ t('analysis.spells') }}</p>
          <p class="headline m-0 text-3xl tabular-nums">{{ analysis.spells }}</p>
        </UCard>
      </div>

      <section class="flex flex-col gap-2">
        <h3 class="eyebrow m-0">{{ t('analysis.curve') }}</h3>
        <figure class="m-0 flex flex-col gap-1">
          <div class="flex h-36 items-end gap-0.5 border-b border-default" aria-hidden="true">
            <div v-for="bar in curve" :key="bar.value" class="flex h-full flex-1 flex-col items-center justify-end"
                 :title="t('analysis.curveBar', {count: bar.count, value: bar.label})">
              <span class="text-xs tabular-nums text-muted">{{ bar.count }}</span>
              <div class="w-full max-w-10 rounded-t-[4px] bg-primary" :style="{height: `calc(${bar.height} * (100% - 1rem))`}"/>
            </div>
          </div>
          <div class="flex gap-0.5" aria-hidden="true">
            <span v-for="bar in curve" :key="bar.value" class="flex-1 text-center text-xs text-muted">{{ bar.label }}</span>
          </div>
          <table class="sr-only">
            <caption>{{ t('analysis.curveLabel') }}</caption>
            <tr><th scope="col">{{ t('analysis.manaValue') }}</th><th scope="col">{{ t('analysis.spells') }}</th></tr>
            <tr v-for="bar in curve" :key="bar.value"><td>{{ bar.label }}</td><td>{{ bar.count }}</td></tr>
          </table>
          <figcaption class="text-xs text-muted">{{ t('analysis.curveCaption') }}</figcaption>
        </figure>
      </section>

      <section class="flex flex-col gap-2">
        <h3 class="eyebrow m-0">{{ t('analysis.checks') }}</h3>
        <ul class="m-0 flex list-none flex-col divide-y divide-default rounded-md border border-default p-0">
          <li v-for="(check, index) in analysis.checks" :key="index" class="flex flex-col gap-2 px-3 py-2">
            <div class="flex items-start gap-2">
              <UIcon :name="STATUS[check.status].icon" class="mt-0.5 size-5 shrink-0" :class="STATUS[check.status].text"/>
              <span>
                <span class="sr-only">{{ t(`analysis.status.${check.status}`) }}: </span>{{ checkText(check) }}
              </span>
            </div>
            <div v-if="check.suggestions.length" class="flex flex-col gap-1 pl-7">
              <span class="text-xs text-muted">{{ t('analysis.fromCollection') }}</span>
              <div class="flex flex-wrap gap-1.5">
                <UButton v-for="card in check.suggestions" :key="card.oracle_id" size="xs" color="neutral" variant="outline"
                         icon="i-lucide-plus" :label="card.name" @click="emit('add', card)"/>
              </div>
            </div>
          </li>
        </ul>
      </section>

      <section class="flex flex-col gap-2">
        <h3 class="eyebrow m-0">{{ t('analysis.colors') }}</h3>
        <table class="w-full max-w-md text-sm">
          <thead class="text-left text-muted">
            <tr>
              <th class="py-1 font-normal">{{ t('analysis.color') }}</th>
              <th class="py-1 text-right font-normal">{{ t('analysis.pips') }}</th>
              <th class="py-1 text-right font-normal">{{ t('analysis.sources') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="color in ['W', 'U', 'B', 'R', 'G', 'C']" :key="color" class="border-t border-default"
                v-show="(analysis.pips[color] ?? 0) > 0 || (analysis.sources[color] ?? 0) > 0">
              <td class="py-1">
                <span class="inline-flex items-center gap-1.5">
                  <img :src="`https://svgs.scryfall.io/card-symbols/${color}.svg`" alt="" class="size-4"/>{{ t(`colors.${color}`) }}
                </span>
              </td>
              <td class="py-1 text-right tabular-nums">{{ analysis.pips[color] ?? 0 }}</td>
              <td class="py-1 text-right tabular-nums">{{ analysis.sources[color] ?? 0 }}</td>
            </tr>
          </tbody>
        </table>
      </section>
    </template>
  </div>
</template>
