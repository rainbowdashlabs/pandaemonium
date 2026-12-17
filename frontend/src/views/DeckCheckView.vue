<script setup lang="ts">
import {useConfirm} from '@emberbox/ui'
import {computed, onMounted, ref} from 'vue'
import {useRoute, useRouter} from 'vue-router'
import {
    acceptLine, type CheckLine, checkGroups, type DeckCheck, discardCheck, fetchCheck, finishCheck, takeIn, takeOut,
} from '../api/deckChecks'
import {fetchDeck} from '../api/decks'
import CardDetailModal from '../components/cards/CardDetailModal.vue'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const confirm = useConfirm()

const check = ref<DeckCheck | null>(null)
const deckName = ref('')
const error = ref('')
const busy = ref(false)
const selected = ref<string | null>(null)

const groups = computed(() => check.value ? checkGroups(check.value) : {missing: [], extra: [], ticked: []})
const running = computed(() => check.value !== null && check.value.finished_at === null)
const SECTIONS = ['missing', 'extra', 'ticked'] as const

async function load() {
    try {
        check.value = await fetchCheck(Number(route.params.id))
        deckName.value = (await fetchDeck(check.value.deck_id)).name
    } catch (failure) {
        error.value = errorMessage(failure)
    }
}

/** Runs one change of the check and shows the check as it is afterwards. */
async function apply(change: () => Promise<DeckCheck>) {
    busy.value = true
    try {
        check.value = await change()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        busy.value = false
    }
}

function lineHint(line: CheckLine): string {
    if (line.missing) return t('deckChecks.missingHint', {scanned: line.scanned, expected: line.expected})
    if (line.extra) return line.expected ? t('deckChecks.extraHint', {scanned: line.scanned, expected: line.expected})
        : t('deckChecks.notInDeck', {scanned: line.scanned})
    return t('deckChecks.tickedHint', {count: line.scanned})
}

async function discard() {
    if (!check.value || !await confirm(t('deckChecks.discardTitle'), {description: t('deckChecks.discardText'),
        confirmLabel: t('deckChecks.discard'), danger: true})) return
    const deckId = check.value.deck_id
    try {
        await discardCheck(check.value.id)
        await router.push({name: 'Deck', params: {id: deckId}})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

onMounted(load)
</script>

<template>
  <div class="flex flex-col gap-4">
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <template v-if="check">
      <div class="flex flex-wrap items-end justify-between gap-3">
        <div class="flex flex-col">
          <h1 class="headline m-0 text-3xl">{{ t('deckChecks.title', {deck: deckName}) }}</h1>
          <p class="m-0 text-sm text-muted">
            {{ t('deckChecks.started', {date: new Date(check.started_at).toLocaleString('de-DE')}) }}
            · {{ running ? t('deckChecks.running') : t('deckChecks.finished', {date: new Date(check.finished_at!).toLocaleString('de-DE')}) }}
            · {{ check.include_side ? t('deckChecks.withSide') : t('deckChecks.withoutSide') }}
          </p>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton v-if="running" icon="i-lucide-scan-line" :label="t('deckChecks.continue')"
                   :to="{name: 'Scan', query: {pruefung: check.id}}"/>
          <UButton v-if="running" icon="i-lucide-flag" color="neutral" variant="outline" :label="t('deckChecks.finish')"
                   :loading="busy" @click="apply(() => finishCheck(check!.id))"/>
          <UButton icon="i-lucide-arrow-left" color="neutral" variant="outline" :label="t('deckChecks.toDeck')"
                   :to="{name: 'Deck', params: {id: check.deck_id}}"/>
          <UButton icon="i-lucide-trash-2" color="error" variant="ghost" :label="t('deckChecks.discard')" @click="discard"/>
        </div>
      </div>

      <div class="flex flex-col gap-1">
        <UProgress :model-value="check.ticked" :max="Math.max(check.expected, 1)"/>
        <p class="m-0 text-sm">{{ t('deckChecks.progress', {ticked: check.ticked, expected: check.expected}) }}</p>
        <UAlert v-if="!running && !check.missing && !check.extra" color="success" variant="subtle" icon="i-lucide-check"
                :title="t('deckChecks.complete')"/>
      </div>

      <section v-for="section in SECTIONS" :key="section" class="flex flex-col gap-2">
        <h2 class="eyebrow m-0">{{ t(`deckChecks.sections.${section}`) }} ({{ groups[section].length }})</h2>
        <p v-if="!groups[section].length" class="m-0 text-sm text-muted">{{ t(`deckChecks.empty.${section}`) }}</p>
        <ul v-else class="m-0 flex list-none flex-col divide-y divide-default rounded-md border border-default p-0">
          <li v-for="line in groups[section]" :key="line.card.oracle_id" class="flex flex-wrap items-center gap-3 px-3 py-1.5"
              :class="{'opacity-60': section !== 'ticked' && line.accepted}">
            <button type="button" class="flex min-w-0 grow items-center gap-3 text-left" @click="selected = line.card.oracle_id">
              <img v-if="line.card.image_art_crop" :src="line.card.image_art_crop" alt="" loading="lazy"
                   class="h-8 w-11 shrink-0 rounded-sm object-cover"/>
              <span class="flex min-w-0 flex-col">
                <span class="truncate font-medium">{{ line.card.name }}</span>
                <span class="text-xs text-muted">
                  {{ section === 'ticked' ? t('deckChecks.tickedHint', {count: Math.min(line.expected, line.scanned)}) : lineHint(line) }}
                  <template v-if="line.boards.length"> · {{ line.boards.map(board => t(`boards.${board}`)).join(', ') }}</template>
                </span>
              </span>
            </button>
            <UBadge v-if="section !== 'ticked' && line.accepted" color="neutral" variant="subtle" :label="t('deckChecks.acceptedBadge')"/>
            <template v-if="section !== 'ticked'">
              <UButton v-if="section === 'missing'" size="xs" color="neutral" variant="outline" icon="i-lucide-minus"
                       :label="t('deckChecks.takeOut')" :disabled="busy" @click="apply(() => takeOut(check!.id, line.card.oracle_id))"/>
              <UButton v-if="section === 'extra'" size="xs" color="neutral" variant="outline" icon="i-lucide-plus"
                       :label="t('deckChecks.takeIn')" :disabled="busy" @click="apply(() => takeIn(check!.id, line.card.oracle_id))"/>
              <UButton size="xs" color="neutral" variant="ghost" :icon="line.accepted ? 'i-lucide-undo-2' : 'i-lucide-check'"
                       :label="line.accepted ? t('deckChecks.notAccepted') : t('deckChecks.accept')" :disabled="busy"
                       @click="apply(() => acceptLine(check!.id, line.card.oracle_id, !line.accepted))"/>
            </template>
          </li>
        </ul>
      </section>
      <CardDetailModal :oracle-id="selected" @close="selected = null"/>
    </template>
  </div>
</template>
