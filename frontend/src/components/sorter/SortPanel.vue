<script setup lang="ts">
import {computed, ref, watch} from 'vue'
import {
    BINS, pauseSorting, resumeSorting, type SortedCard, type Sorter, type SortPlan, type SortSession, startSorting, stopSorting,
} from '../../api/sorter'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'
import {codeText} from './codes'
import {canUndo, undoSorted} from './sorted'
import {sorterName} from './sorterName'

/**
 * The scan page's sorting controls: which sorter and bin plan, start, pause, resume and stop, the
 * bins as they stand at the machine (back row on top) with how many cards each got, and the card
 * sorted last with its bin. Undo takes the last card back once (see `undoSorted`), marked by the
 * card's number in the session, so a later view of the same card does not offer it again; the marks
 * start anew with each session. After a reload of the page they are gone. `undone` hands the entry
 * it lowered to the page.
 */
const props = defineProps<{ sorters: Sorter[], session: SortSession | null, plans: SortPlan[], lost: boolean }>()
const emit = defineEmits<{ show: [session: SortSession | null], starting: [], undone: [entryId: number | null] }>()
const toast = useToast()

const NO_PLAN = -1
const sorterId = ref<number | null>(null)
const planId = ref(NO_PLAN)
const undone = ref(new Set<number>())
const chosenSorter = computed({
    get: () => sorterId.value ?? undefined,
    set: (value: number | undefined) => { sorterId.value = value ?? null },
})
const online = computed(() => props.sorters.filter(sorter => sorter.online))
const sorterItems = computed(() => online.value.map(sorter => ({label: sorterName(sorter, props.sorters.indexOf(sorter)), value: sorter.id})))
const planItems = computed(() => [{label: t('sorter.noPlan'), value: NO_PLAN},
    ...props.plans.map(plan => ({label: plan.name, value: plan.id}))])
const active = computed(() => props.session !== null && ['starting', 'running', 'paused'].includes(props.session.state))
const plan = computed(() => props.plans.find(entry => entry.id === props.session?.plan_id) ?? null)
const last = computed(() => props.session?.last ?? null)
const lastUndone = computed(() => last.value !== null && undone.value.has(last.value.seq))

watch(() => props.session, (next, previous) => {
    if (next && (next.state === 'starting' || next.sorter_id !== previous?.sorter_id)) undone.value = new Set()
})

watch(online, sorters => {
    if (!sorters.some(sorter => sorter.id === sorterId.value)) sorterId.value = sorters[0]?.id ?? null
}, {immediate: true})

function binLabel(bin: number): string {
    const label = plan.value?.bins[bin]?.label
    return label ? t('sorter.binLabel', {number: bin + 1, label}) : t('sorter.bin', {number: bin + 1})
}

async function act(action: () => Promise<SortSession>) {
    try {
        emit('show', await action())
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

function start() {
    if (sorterId.value === null) return
    undone.value = new Set()
    emit('starting')
    void act(() => startSorting(sorterId.value!, planId.value === NO_PLAN ? null : planId.value))
}

async function undo(card: SortedCard) {
    if (undone.value.has(card.seq)) return
    undone.value = new Set([...undone.value, card.seq])
    const result = await undoSorted(card)
    if (!result.done) undone.value = new Set([...undone.value].filter(seq => seq !== card.seq))
    if (result.failure !== null) {
        toast.add({title: errorMessage(result.failure), color: 'error'})
        return
    }
    emit('undone', card.entry_id)
    toast.add({title: t('sorter.undone', {bin: card.bin + 1}), color: 'info'})
}

function lastText(card: SortedCard): string {
    if (card.review || !card.card) return t('sorter.lastReview', {bin: card.bin + 1})
    return t('sorter.last', {name: card.card.printed_name || card.card.name, bin: card.bin + 1})
}
</script>

<template>
  <UCard>
    <div class="flex flex-col gap-3">
      <div class="flex flex-wrap items-start justify-between gap-2">
        <div class="flex flex-col">
          <h2 class="eyebrow m-0">{{ t('sorter.sortTitle') }}</h2>
          <p class="m-0 text-sm text-muted">{{ t('sorter.sortIntro') }}</p>
        </div>
        <UButton to="/sortierer/plaene" size="xs" color="neutral" variant="ghost" icon="i-lucide-layout-grid" :label="t('sorter.editPlans')"/>
      </div>
      <UAlert v-if="lost" color="warning" variant="subtle" :title="t('sorter.lost')"/>
      <div v-if="!active" class="flex flex-wrap items-end gap-2">
        <UFormField v-if="online.length > 1" :label="t('sorter.chooseSorter')">
          <USelect v-model="chosenSorter" :items="sorterItems" class="w-48"/>
        </UFormField>
        <UFormField :label="t('sorter.plan')"><USelect v-model="planId" :items="planItems" class="w-64"/></UFormField>
        <UButton icon="i-lucide-play" :disabled="sorterId === null" :label="t('sorter.start')" @click="start"/>
      </div>
      <template v-if="session">
        <div class="flex flex-wrap items-center gap-2">
          <UBadge :color="session.state === 'error' ? 'error' : session.state === 'paused' ? 'warning' : 'primary'" variant="subtle"
                  :label="t(`sorter.states.${session.state}`)"/>
          <span v-if="active && session.state !== 'paused'" class="text-sm text-muted">{{ t(`sorter.phases.${session.phase}`) }}</span>
          <span v-if="session.reason" class="text-sm">{{ codeText(session.reason) }}</span>
        </div>
        <div class="grid grid-cols-3 gap-2">
          <div v-for="bin in BINS" :key="bin" class="flex flex-col rounded-md border border-default p-2"
               :class="{'border-primary': last?.bin === bin - 1}">
            <span class="truncate text-xs text-muted">{{ binLabel(bin - 1) }}</span>
            <span class="text-2xl font-semibold tabular-nums">{{ session.counts[bin - 1] }}</span>
          </div>
        </div>
        <div v-if="last" class="flex flex-wrap items-center gap-2 text-sm" :class="{'opacity-50 line-through': lastUndone}">
          <img v-if="last.card?.image_normal" :src="last.card.image_normal" alt="" class="h-12 rounded-sm"/>
          <span class="grow">{{ lastText(last) }}</span>
          <UBadge v-if="last.foil" color="warning" variant="soft"
                  :label="t('sorter.foilBy', {source: t(`sorter.sources.${last.foil_source ?? 'unsure'}`)})"/>
          <span v-if="last.problem" class="w-full text-xs text-warning">{{ codeText(last.problem, 'problems') }}</span>
          <UButton v-if="canUndo(last) && !lastUndone" size="sm" color="neutral" variant="ghost" icon="i-lucide-undo-2"
                   :label="t('sorter.undo')" @click="undo(last)"/>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton v-if="session.state === 'running' || session.state === 'starting'" color="neutral" variant="outline" icon="i-lucide-pause"
                   :label="t('sorter.pause')" @click="act(pauseSorting)"/>
          <UButton v-if="session.state === 'paused'" icon="i-lucide-play" :label="t('sorter.resume')" @click="act(resumeSorting)"/>
          <UButton v-if="active" color="error" variant="outline" icon="i-lucide-square" :label="t('sorter.stop')" @click="act(stopSorting)"/>
          <UButton v-if="!active" color="neutral" variant="ghost" :label="t('sorter.close')" @click="emit('show', null)"/>
        </div>
      </template>
    </div>
  </UCard>
</template>
