<script setup lang="ts">
import {computed} from 'vue'
import type {Location} from '../../api/collection'
import type {DeckSummary} from '../../api/decks'
import {type Condition, type ConditionKind, newCondition} from '../../api/sorter'
import {t} from '../../i18n'

/** A running deck check the editor can offer, with its deck's name. */
export interface RunningCheck {
    id: number
    deckName: string
}

/** Edits one condition of a bin rule: its kind, and the fields that kind takes. */
const props = defineProps<{ locations: Location[], decks: DeckSummary[], checks: RunningCheck[], problem: string | null }>()
const model = defineModel<Condition>({required: true})
defineEmits<{ remove: [] }>()

const KINDS: ConditionKind[] = ['type', 'colours', 'rarity', 'set', 'mana_value', 'price', 'foil', 'duplicates', 'location', 'deck',
    'deck_check']
const kindItems = computed(() => KINDS.map(kind => ({label: t(`plans.kinds.${kind}`), value: kind})))
const kind = computed({
    get: () => model.value.kind,
    set: (value: ConditionKind) => { model.value = newCondition(value) },
})
const modeItems = computed(() => (['includes', 'exact', 'colourless', 'multicoloured'] as const)
    .map(mode => ({label: t(`plans.modes.${mode}`), value: mode})))
const rarityItems = computed(() => (['common', 'uncommon', 'rare', 'mythic', 'special', 'bonus'] as const)
    .map(rarity => ({label: t(`plans.rarities.${rarity}`), value: rarity as string})))
const locationItems = computed(() => props.locations.map(location => ({label: location.name, value: location.id})))
const deckItems = computed(() => props.decks.map(deck => ({label: deck.name, value: deck.id})))
const checkItems = computed(() => props.checks.map(check => ({label: check.deckName, value: check.id})))
const COLOURS = ['W', 'U', 'B', 'R', 'G']

function toggleColour(colour: string) {
    const colours = model.value.colours ?? []
    model.value = {...model.value, colours: colours.includes(colour) ? colours.filter(other => other !== colour) : [...colours, colour]}
}

const setsText = computed({
    get: () => (model.value.sets ?? []).join(', '),
    set: (value: string) => {
        model.value = {...model.value, sets: value.split(',').map(code => code.trim().toLowerCase()).filter(Boolean)}
    },
})

function field<K extends keyof Condition>(key: K) {
    return computed({
        get: () => model.value[key],
        set: (value: Condition[K]) => { model.value = {...model.value, [key]: value} },
    })
}

const mode = field('mode')
const identity = field('identity')
const word = field('word')
const rarities = field('rarities')
const moreThan = field('more_than')
const min = field('min')
const max = field('max')
const locationId = field('location_id')
const deckId = field('deck_id')
const checkId = field('check_id')
</script>

<template>
  <div class="flex flex-wrap items-end gap-2">
    <UFormField :label="t('plans.kind')"><USelect v-model="kind" :items="kindItems" class="w-52"/></UFormField>
    <template v-if="model.kind === 'colours'">
      <UFormField :label="t('plans.mode')"><USelect v-model="mode" :items="modeItems" class="w-40"/></UFormField>
      <div v-if="model.mode === 'exact' || model.mode === 'includes'" class="flex gap-1">
        <UButton v-for="colour in COLOURS" :key="colour" size="sm" :variant="model.colours?.includes(colour) ? 'solid' : 'outline'"
                 color="neutral" :label="t(`colors.${colour}`)" @click="toggleColour(colour)"/>
      </div>
      <USwitch v-model="identity" :label="t('plans.identity')"/>
    </template>
    <UFormField v-else-if="model.kind === 'type'" :label="t('plans.word')"><UInput v-model="word" class="w-40"/></UFormField>
    <UFormField v-else-if="model.kind === 'rarity'" :label="t('plans.kinds.rarity')">
      <USelect v-model="rarities" :items="rarityItems" multiple class="w-56"/>
    </UFormField>
    <UFormField v-else-if="model.kind === 'set'" :label="t('plans.sets')"><UInput v-model="setsText" class="w-56"/></UFormField>
    <template v-else-if="model.kind === 'mana_value' || model.kind === 'price'">
      <UFormField :label="t('plans.min')"><UInputNumber v-model="min" :min="0" :step="model.kind === 'price' ? 0.5 : 1" class="w-28"/></UFormField>
      <UFormField :label="t('plans.max')"><UInputNumber v-model="max" :min="0" :step="model.kind === 'price' ? 0.5 : 1" class="w-28"/></UFormField>
    </template>
    <UFormField v-else-if="model.kind === 'duplicates'" :label="t('plans.moreThan')">
      <UInputNumber v-model="moreThan" :min="0" class="w-28"/>
    </UFormField>
    <UFormField v-else-if="model.kind === 'location'" :label="t('plans.location')">
      <USelect v-model="locationId" :items="locationItems" class="w-48"/>
    </UFormField>
    <UFormField v-else-if="model.kind === 'deck'" :label="t('plans.deck')">
      <USelect v-model="deckId" :items="deckItems" class="w-48"/>
    </UFormField>
    <UFormField v-else-if="model.kind === 'deck_check'" :label="t('plans.check')">
      <USelect v-model="checkId" :items="checkItems" class="w-48"/>
    </UFormField>
    <UButton size="sm" color="neutral" variant="ghost" icon="i-lucide-x" :aria-label="t('plans.removeCondition')" @click="$emit('remove')"/>
    <p v-if="problem" class="m-0 w-full text-xs text-error">{{ t(`plans.problems.${problem}`) }}</p>
  </div>
</template>
