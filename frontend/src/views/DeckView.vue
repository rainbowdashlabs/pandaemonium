<script setup lang="ts">
import {deckPrice, formatEuro} from '../api/prices'
import {useConfirm} from '@emberbox/ui'
import {computed, onMounted, ref} from 'vue'
import {useRoute, useRouter} from 'vue-router'
import {type CardSummary, fetchTags, type Tag} from '../api/cards'
import {
    type Board, BOARDS, changeDeck, changeDeckCard, type ComboCard, type Deck, type DeckCard, deleteDeck, fetchDeck, FORMATS, moveDeckCard,
} from '../api/decks'
import CardDetailModal from '../components/cards/CardDetailModal.vue'
import SymbolText from '../components/cards/SymbolText.vue'
import AddToDeckModal from '../components/decks/AddToDeckModal.vue'
import DeckAnalysis from '../components/decks/DeckAnalysis.vue'
import DeckCombos from '../components/decks/DeckCombos.vue'
import DeckTogether from '../components/decks/DeckTogether.vue'
import DeckBuilder from '../components/decks/DeckBuilder.vue'
import DeckListModals from '../components/decks/DeckListModals.vue'
import OwnershipBadge from '../components/decks/OwnershipBadge.vue'
import {type CheckSummary, fetchDeckChecks, startCheck} from '../api/deckChecks'
import {matchesSearch, searchWords} from '../components/decks/deckSearch'
import {i18n, t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const route = useRoute()
const router = useRouter()
const toast = useToast()
const confirm = useConfirm()

const deck = ref<Deck | null>(null)
const tags = ref<Tag[]>([])
const error = ref('')
const selected = ref<string | null>(null)
const adding = ref(false)
const listMode = ref<'import' | 'export' | 'pull' | null>(null)
const editing = ref(false)
const tab = ref('cards')
const TABS = [{label: t('decks.tabCards'), value: 'cards', icon: 'i-lucide-list'},
    {label: t('decks.tabAnalysis'), value: 'analysis', icon: 'i-lucide-chart-column'},
    {label: t('decks.tabBuilder'), value: 'builder', icon: 'i-lucide-wand-sparkles'}]
const form = ref({name: '', format: 'commander', description: '', mechanics: [] as string[]})

const FORMAT_ITEMS = FORMATS.map((value): {label: string, value: string} => ({label: t(`formats.${value}`), value}))

const mechanicItems = computed(() => tags.value.filter(tag => tag.kind === 'mechanic')
    .map(tag => ({label: tagLabel(tag.name), value: tag.name})))

const shownFormat = ref<string | null>(null)
/** Whether another format would suit the deck better than its own; a deck too small for every format gains nothing from the comparison. */
const betterFormats = computed(() => (deck.value?.other_formats ?? []).some(fit => fit.issues.length < (deck.value?.issues.length ?? 0)))
const fittingFormats = computed(() => deck.value?.other_formats?.filter(fit => !fit.issues.length) ?? [])
const nearestFormats = computed(() => fittingFormats.value.length ? [] : (deck.value?.other_formats ?? []).slice(0, 3))
const shownFit = computed(() => deck.value?.other_formats?.find(fit => fit.format === shownFormat.value) ?? null)

const search = ref('')
const words = computed(() => searchWords(search.value))

/** The boards holding cards, each with the lines the search finds (all without a search) and how many it holds in all. */
const boards = computed(() => BOARDS.map(board => {
    const all = deck.value?.cards.filter(line => line.board === board) ?? []
    return {board, all, lines: words.value.length ? all.filter(line => matchesSearch(line, words.value)) : all}
}).filter(section => section.all.length))

const commanderIdentity = computed(() => {
    const commanders = deck.value?.cards.filter(line => line.board === 'commander') ?? []
    if (deck.value?.format !== 'commander' || !commanders.length) return null
    const colors = new Set(commanders.flatMap(line => line.card.color_identity))
    return 'WUBRG'.split('').filter(color => colors.has(color)).join('') || 'C'
})

const price = computed(() => deckPrice(deck.value?.cards ?? []))
const mainCount = computed(() => deck.value?.cards
    .filter(line => line.board === 'main' || line.board === 'commander')
    .reduce((sum, line) => sum + line.quantity, 0) ?? 0)

function tagLabel(name: string): string {
    const key = `tags.${name}`
    return i18n.global.te(key) ? t(key) : name
}

function issueText(issue: Deck['issues'][number]): string {
    const params = {...issue.params}
    if (typeof params.colors === 'string') params.colors = params.colors.split('').map(color => t(`colors.${color}`)).join(', ')
    return t(`issues.${issue.code}`, params)
}

async function load() {
    try {
        deck.value = await fetchDeck(Number(route.params.id))
        checks.value = await fetchDeckChecks(deck.value.id)
    } catch (failure) {
        error.value = errorMessage(failure)
    }
}

const checks = ref<CheckSummary[]>([])
const checking = ref(false)
const checkSide = ref(false)
const runningCheck = computed(() => checks.value.find(check => check.finished_at === null) ?? null)

/** Starts checking the physical deck (or takes up its running check) and opens the scan page for it. */
async function beginCheck() {
    if (!deck.value) return
    try {
        const check = await startCheck(deck.value.id, checkSide.value)
        checking.value = false
        await router.push({name: 'Scan', query: {pruefung: check.id}})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

function checkOutcome(check: CheckSummary): string {
    if (check.finished_at === null) return t('deckChecks.running')
    if (!check.missing && !check.extra) return t('deckChecks.historyComplete')
    return t('deckChecks.historyDiff', {missing: check.missing ?? 0, extra: check.extra ?? 0})
}

let latestChange = 0

/**
 * Sends a change of the deck and shows its answer, unless a later change was sent meanwhile,
 * whose answer is newer. Returns whether the change succeeded.
 */
async function applyChange(change: () => Promise<Deck>): Promise<boolean> {
    const sequence = ++latestChange
    try {
        const changed = await change()
        if (sequence === latestChange) deck.value = changed
        return true
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
        if (sequence === latestChange) await load()
        return false
    }
}

function changeQuantity(line: DeckCard, delta: number) {
    if (!deck.value) return
    const id = deck.value.id
    return applyChange(() => changeDeckCard(id, line.card.oracle_id, line.board, delta))
}

async function addCard(card: CardSummary, board: Board) {
    if (!deck.value) return
    const id = deck.value.id
    if (await applyChange(() => changeDeckCard(id, card.oracle_id, board, 1))) {
        toast.add({title: t('decks.added', {name: card.name, board: t(`boards.${board}`)}), color: 'success'})
    }
}

/** Puts a card a combo lacks into the main deck. */
function addComboCard(card: ComboCard) {
    if (card.oracle_id) void addCard({oracle_id: card.oracle_id, name: card.name} as CardSummary, 'main')
}

function move(line: DeckCard, board: Board) {
    if (!deck.value || board === line.board) return
    const id = deck.value.id
    return applyChange(() => moveDeckCard(id, line.card.oracle_id, line.board, board))
}

function openSettings() {
    if (!deck.value) return
    form.value = {name: deck.value.name, format: deck.value.format, description: deck.value.description,
        mechanics: [...deck.value.mechanics]}
    editing.value = true
}

async function saveSettings() {
    if (!deck.value) return
    try {
        deck.value = await changeDeck(deck.value.id, form.value)
        editing.value = false
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function remove() {
    if (!deck.value) return
    const confirmed = await confirm(t('decks.deleteQuestion', {name: deck.value.name}), {
        description: t('decks.deleteDescription'), confirmLabel: t('decks.delete'), danger: true,
    })
    if (!confirmed) return
    try {
        await deleteDeck(deck.value.id)
        await router.push({name: 'Decks'})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

function moveItems(line: DeckCard) {
    return [BOARDS.filter(board => board !== line.board).map(board => ({
        label: t('decks.moveTo', {board: t(`boards.${board}`)}), icon: 'i-lucide-arrow-right-left',
        onSelect: () => move(line, board),
    }))]
}

onMounted(async () => {
    await load()
    try {
        tags.value = await fetchTags()
    } catch (failure) {
        error.value = errorMessage(failure)
    }
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <template v-if="deck">
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div class="flex flex-col gap-1">
          <RouterLink to="/decks" class="text-sm text-muted hover:underline">← {{ t('decks.title') }}</RouterLink>
          <h1 class="headline m-0 text-3xl">{{ deck.name }}</h1>
          <p class="m-0 text-sm text-muted">
            {{ t(`formats.${deck.format}`) }} · {{ t('decks.cardCount', {count: mainCount}, mainCount) }}
            <template v-if="deck.mechanics.length"> · {{ deck.mechanics.map(tagLabel).join(', ') }}</template>
            · <span :title="t('prices.source')">{{ t('decks.price', {total: formatEuro(price.total), missing: formatEuro(price.missing)}) }}</span>
          </p>
          <p v-if="deck.description" class="m-0 max-w-3xl whitespace-pre-line">{{ deck.description }}</p>
        </div>
        <div class="flex flex-wrap gap-2">
          <UButton icon="i-lucide-plus" :label="t('decks.addCard')" @click="adding = true"/>
          <UButton icon="i-lucide-map-pin" color="neutral" variant="outline" :label="t('decks.pull')" @click="listMode = 'pull'"/>
          <UButton v-if="runningCheck" icon="i-lucide-list-checks" color="neutral" variant="outline" :label="t('deckChecks.resume')"
                   :to="{name: 'Scan', query: {pruefung: runningCheck.id}}"/>
          <UButton v-else icon="i-lucide-list-checks" color="neutral" variant="outline" :label="t('deckChecks.start')"
                   @click="checking = true"/>
          <UDropdownMenu :items="[[
            {label: t('decks.import'), icon: 'i-lucide-file-down', onSelect: () => { listMode = 'import' }},
            {label: t('decks.export'), icon: 'i-lucide-file-up', onSelect: () => { listMode = 'export' }},
            {label: t('decks.settings'), icon: 'i-lucide-settings', onSelect: openSettings},
          ], [
            {label: t('decks.delete'), icon: 'i-lucide-trash-2', color: 'error', onSelect: remove},
          ]]">
            <UButton icon="i-lucide-ellipsis" color="neutral" variant="outline" :aria-label="t('decks.more')"/>
          </UDropdownMenu>
        </div>
      </div>

      <UAlert v-if="deck.issues.length" color="warning" variant="subtle" icon="i-lucide-triangle-alert"
              :title="t('decks.issuesTitle', {count: deck.issues.length}, deck.issues.length)">
        <template #description>
          <ul class="m-0 list-disc pl-5">
            <li v-for="(issue, index) in deck.issues" :key="index">{{ issueText(issue) }}</li>
          </ul>
          <div v-if="betterFormats" class="mt-2 flex flex-wrap items-center gap-1">
            <span>{{ fittingFormats.length ? t('decks.validIn') : t('decks.nearestFormats') }}</span>
            <UButton v-for="fit in fittingFormats.length ? fittingFormats : nearestFormats" :key="fit.format" size="xs"
                     :color="fit.issues.length ? 'neutral' : 'success'" variant="soft"
                     :label="fit.issues.length ? t('decks.formatIssues', {format: t(`formats.${fit.format}`), count: fit.issues.length}, fit.issues.length)
                                               : t(`formats.${fit.format}`)"
                     @click="shownFormat = shownFormat === fit.format ? null : fit.format"/>
          </div>
          <ul v-if="betterFormats && shownFit?.issues.length" class="m-0 mt-1 list-disc pl-5">
            <li v-for="(issue, index) in shownFit.issues" :key="index">{{ issueText(issue) }}</li>
          </ul>
          <p v-else-if="betterFormats && shownFit" class="m-0 mt-1">{{ t('decks.formatClean', {format: t(`formats.${shownFit.format}`)}) }}</p>
        </template>
      </UAlert>

      <UTabs v-model="tab" :items="TABS" :content="false" class="w-full max-w-lg"/>

      <DeckAnalysis v-if="tab === 'analysis'" :deck="deck" @add="card => addCard(card, 'main')"/>
      <DeckCombos v-if="tab === 'analysis'" :deck="deck" @add="card => addComboCard(card)"/>
      <DeckTogether v-if="tab === 'analysis'" :deck="deck" @add="card => addCard(card, 'main')"/>
      <DeckBuilder v-if="tab === 'builder'" :deck="deck" @applied="value => { deck = value; tab = 'cards' }"
                   @show="id => { selected = id }"/>

      <p v-if="tab === 'cards' && !deck.cards.length" class="m-0 text-muted">{{ t('decks.noCards') }}</p>

      <UInput v-if="tab === 'cards' && deck.cards.length" v-model="search" icon="i-lucide-search" class="w-full max-w-sm"
              :placeholder="t('decks.searchPlaceholder')" :aria-label="t('decks.search')" @keydown.esc="search = ''"/>

      <section v-for="section in tab === 'cards' ? boards : []" :key="section.board" class="flex flex-col gap-2">
        <h2 class="eyebrow m-0">
          {{ t(`boards.${section.board}`) }} ({{ section.all.reduce((sum, line) => sum + line.quantity, 0) }})
          <span v-if="words.length" class="text-muted">{{ t('decks.searchHits', {count: section.lines.length}, section.lines.length) }}</span>
        </h2>
        <ul v-if="section.lines.length" class="m-0 flex list-none flex-col divide-y divide-default rounded-md border border-default p-0">
          <li v-for="line in section.lines" :key="line.card.oracle_id" class="flex flex-wrap items-center gap-3 px-3 py-1.5">
            <button type="button" class="flex min-w-0 grow items-center gap-3 text-left" @click="selected = line.card.oracle_id">
              <img v-if="line.card.image_art_crop" :src="line.card.image_art_crop" alt="" loading="lazy"
                   class="h-8 w-11 shrink-0 rounded-sm object-cover"/>
              <span class="truncate font-medium">{{ line.card.name }}</span>
              <SymbolText v-if="line.card.mana_cost" :text="line.card.mana_cost" class="shrink-0"/>
            </button>
            <OwnershipBadge v-if="section.board !== 'maybe'" :ownership="line.ownership"/>
            <div class="flex items-center gap-1">
              <UButton icon="i-lucide-minus" size="xs" color="neutral" variant="outline" :aria-label="t('collection.less')"
                       @click="changeQuantity(line, -1)"/>
              <span class="w-7 text-center tabular-nums">{{ line.quantity }}</span>
              <UButton icon="i-lucide-plus" size="xs" color="neutral" variant="outline" :aria-label="t('collection.more')"
                       @click="changeQuantity(line, 1)"/>
            </div>
            <UDropdownMenu :items="moveItems(line)">
              <UButton icon="i-lucide-ellipsis-vertical" size="xs" color="neutral" variant="ghost" :aria-label="t('decks.more')"/>
            </UDropdownMenu>
          </li>
        </ul>
      </section>

      <CardDetailModal :oracle-id="selected" @close="selected = null"/>
      <AddToDeckModal v-model:open="adding" :deck="deck" :identity="commanderIdentity" @add="addCard"/>
      <DeckListModals :deck="deck" :mode="listMode" @close="listMode = null" @imported="load"/>
      <UModal v-model:open="checking" :title="t('deckChecks.startTitle')" :description="t('deckChecks.startText')">
        <template #body>
          <USwitch v-model="checkSide" :label="t('deckChecks.includeSide')"/>
        </template>
        <template #footer>
          <UButton icon="i-lucide-scan-line" :label="t('deckChecks.startScan')" @click="beginCheck"/>
        </template>
      </UModal>

      <section v-if="tab === 'cards' && checks.length" class="flex flex-col gap-2">
        <h2 class="eyebrow m-0">{{ t('deckChecks.history') }}</h2>
        <ul class="m-0 flex list-none flex-col divide-y divide-default rounded-md border border-default p-0">
          <li v-for="check in checks" :key="check.id" class="flex items-center justify-between gap-3 px-3 py-1.5">
            <RouterLink :to="{name: 'DeckCheck', params: {id: check.id}}" class="hover:underline">
              {{ new Date(check.started_at).toLocaleString('de-DE') }}
            </RouterLink>
            <span class="text-sm" :class="check.finished_at && !check.missing && !check.extra ? 'text-success' : 'text-muted'">
              {{ checkOutcome(check) }}
            </span>
          </li>
        </ul>
      </section>

      <UModal v-model:open="editing" :title="t('decks.settings')">
        <template #body>
          <form id="deck-settings" class="flex flex-col gap-3" @submit.prevent="saveSettings">
            <UFormField :label="t('decks.name')">
              <UInput v-model="form.name" class="w-full" maxlength="120" required/>
            </UFormField>
            <UFormField :label="t('decks.format')">
              <USelect v-model="form.format" :items="FORMAT_ITEMS" class="w-full"/>
            </UFormField>
            <UFormField :label="t('decks.mechanics')" :hint="t('decks.mechanicsHint')">
              <USelectMenu v-model="form.mechanics" :items="mechanicItems" value-key="value" multiple class="w-full"/>
            </UFormField>
            <UFormField :label="t('decks.description')">
              <UTextarea v-model="form.description" :rows="4" class="w-full" maxlength="5000"/>
            </UFormField>
          </form>
        </template>
        <template #footer>
          <div class="flex w-full justify-end gap-2">
            <UButton color="neutral" variant="outline" :label="t('common.cancel')" @click="editing = false"/>
            <UButton type="submit" form="deck-settings" :label="t('common.save')"/>
          </div>
        </template>
      </UModal>
    </template>
  </div>
</template>
