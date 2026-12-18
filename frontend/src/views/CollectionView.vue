<script setup lang="ts">
import {computed, onMounted, ref, watch} from 'vue'
import {fetchTags, type Tag} from '../api/cards'
import {
    canMergePrintings, changeEntry, type Entry, fetchCollection, fetchLocations, type Location, mergePrintings, removeEntry,
} from '../api/collection'
import {formatEuro} from '../api/prices'
import {captureImageUrl} from '../api/captures'
import CardDetailModal from '../components/cards/CardDetailModal.vue'
import ColorIdentityPicker from '../components/cards/ColorIdentityPicker.vue'
import AddCardModal from '../components/collection/AddCardModal.vue'
import ImportModal from '../components/collection/ImportModal.vue'
import LocationSelect from '../components/collection/LocationSelect.vue'
import LocationsModal from '../components/collection/LocationsModal.vue'
import {i18n, t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const PAGE = 60
const toast = useToast()

const text = ref('')
const identity = ref('')
const tag = ref<string | undefined>(undefined)
const locationFilter = ref<string>('all')
const tags = ref<Tag[]>([])
const locations = ref<Location[]>([])
const entries = ref<Entry[]>([])
const totals = ref({entries: 0, cards: 0, value: 0})
const loading = ref(false)
const error = ref('')
const selected = ref<string | null>(null)
const adding = ref(false)
const importing = ref(false)
const managing = ref(false)
let generation = 0
let debounce: ReturnType<typeof setTimeout> | undefined

function tagLabel(name: string): string {
    const key = `tags.${name}`
    return i18n.global.te(key) ? t(key) : name
}

const tagItems = computed(() => [
    {type: 'label' as const, label: t('cards.roles')},
    ...tags.value.filter(entry => entry.kind === 'role').map(entry => ({label: tagLabel(entry.name), value: entry.name})),
    {type: 'separator' as const},
    {type: 'label' as const, label: t('cards.mechanics')},
    ...tags.value.filter(entry => entry.kind === 'mechanic').map(entry => ({label: tagLabel(entry.name), value: entry.name})),
])

const locationItems = computed(() => [
    {label: t('collection.allLocations'), value: 'all'},
    {label: t('collection.noLocation'), value: 'none'},
    ...locations.value.map(location => ({label: location.name, value: String(location.id)})),
])

const defaultLocation = computed(() => /^\d+$/.test(locationFilter.value) ? Number(locationFilter.value) : null)

/** Loads the first page anew, or the next one with `more`; answers of outdated searches are dropped. */
async function load(more = false) {
    const current = ++generation
    loading.value = true
    error.value = ''
    try {
        const page = await fetchCollection({
            q: text.value, tag: tag.value, identity: identity.value,
            location: locationFilter.value === 'all' ? undefined : locationFilter.value,
            limit: PAGE, offset: more ? entries.value.length : 0,
        })
        if (current !== generation) return
        entries.value = more ? [...entries.value, ...page.entries] : page.entries
        totals.value = {entries: page.total_entries, cards: page.total_cards, value: page.total_value_eur}
    } catch (failure) {
        if (current === generation) error.value = errorMessage(failure)
    } finally {
        if (current === generation) loading.value = false
    }
}

async function loadLocations() {
    try {
        locations.value = await fetchLocations()
    } catch (failure) {
        error.value = errorMessage(failure)
    }
}

async function refresh() {
    await Promise.all([load(), loadLocations()])
}

/**
 * Puts the result of a change into the loaded list instead of reloading it, so pages loaded with
 * "more" stay: the changed entry is replaced, or removed when it is gone or merged into another
 * entry, which then takes the new quantity. Totals and location counts are fetched anew.
 */
async function applyChange(entry: Entry, change: () => Promise<Entry | null>) {
    try {
        const result = await change()
        const others = entries.value.filter(other => other.id !== entry.id)
        if (result === null) {
            entries.value = others
        } else if (result.id === entry.id) {
            entries.value = entries.value.map(other => other.id === entry.id ? result : other)
        } else {
            entries.value = others.map(other => other.id === result.id ? result : other)
        }
        await Promise.all([refreshTotals(), loadLocations()])
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function refreshTotals() {
    const page = await fetchCollection({
        q: text.value, tag: tag.value, identity: identity.value,
        location: locationFilter.value === 'all' ? undefined : locationFilter.value, limit: 1,
    })
    totals.value = {entries: page.total_entries, cards: page.total_cards, value: page.total_value_eur}
}

function setQuantity(entry: Entry, quantity: number) {
    return applyChange(entry, () => changeEntry(entry.id, {quantity}))
}

function move(entry: Entry, locationId: number | null) {
    return applyChange(entry, () => changeEntry(entry.id, {location_id: locationId}))
}

function remove(entry: Entry) {
    return applyChange(entry, async () => {
        await removeEntry(entry.id)
        return null
    })
}

/** Merges the card's entries at the entry's location into one without a printing, then reloads the list. */
async function merge(entry: Entry) {
    try {
        await mergePrintings(entry.card.oracle_id, entry.location_id)
        await refresh()
        toast.add({title: t('collection.merged', {name: entry.card.name}), color: 'success'})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

watch(text, () => {
    clearTimeout(debounce)
    debounce = setTimeout(() => void load(), 250)
})
watch([identity, tag, locationFilter], () => void load())

onMounted(async () => {
    void refresh()
    try {
        tags.value = await fetchTags()
    } catch (failure) {
        error.value = errorMessage(failure)
    }
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div class="flex flex-col">
        <h1 class="headline m-0 text-3xl">{{ t('collection.title') }}</h1>
        <p class="m-0 text-sm text-muted">
          {{ t('collection.totals', {cards: totals.cards.toLocaleString('de-DE'), entries: totals.entries.toLocaleString('de-DE')}) }}
          · {{ t('collection.value', {value: formatEuro(totals.value)}) }}
          <span class="block text-xs text-muted">{{ t('prices.source') }}</span>
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <UButton to="/scannen" icon="i-lucide-camera" :label="t('nav.scan')"/>
        <UButton icon="i-lucide-plus" color="neutral" variant="outline" :label="t('collection.add')" @click="adding = true"/>
        <UButton icon="i-lucide-file-up" color="neutral" variant="outline" :label="t('collection.import.title')"
                 @click="importing = true"/>
        <UButton icon="i-lucide-archive" color="neutral" variant="outline" :label="t('locations.title')"
                 @click="managing = true"/>
        <UButton to="/sammlung/scans" icon="i-lucide-images" color="neutral" variant="outline" :label="t('captures.title')"/>
      </div>
    </div>

    <div class="flex flex-wrap items-end gap-3">
      <UFormField :label="t('cards.search')" class="min-w-56 grow">
        <UInput v-model="text" icon="i-lucide-search" class="w-full"/>
      </UFormField>
      <UFormField :label="t('collection.location')">
        <USelect v-model="locationFilter" :items="locationItems" class="w-48"/>
      </UFormField>
      <UFormField :label="t('cards.tag')">
        <USelect v-model="tag" :items="tagItems" :placeholder="t('cards.anyTag')" class="w-52"/>
      </UFormField>
      <UButton v-if="tag" color="neutral" variant="ghost" icon="i-lucide-x" :label="t('cards.clearTag')" @click="tag = undefined"/>
      <UFormField :label="t('cards.identity')">
        <ColorIdentityPicker v-model="identity"/>
      </UFormField>
    </div>

    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>

    <div v-if="!loading && !entries.length" class="flex flex-col items-center gap-2 py-10 text-center">
      <UIcon name="i-lucide-library" class="size-10 text-muted"/>
      <p class="m-0 text-muted">{{ t('collection.empty') }}</p>
    </div>

    <ul v-else class="m-0 flex list-none flex-col divide-y divide-default rounded-md border border-default p-0">
      <li v-for="entry in entries" :key="entry.id" class="flex flex-wrap items-center gap-3 px-3 py-2">
        <button type="button" class="flex min-w-0 grow items-center gap-3 text-left" @click="selected = entry.card.oracle_id">
          <img v-if="entry.capture_id" :src="captureImageUrl(entry.capture_id)" :alt="t('captures.yourScan')" loading="lazy"
               class="h-14 w-10 shrink-0 rounded-sm object-cover"/>
          <img v-else-if="entry.card.image_art_crop" :src="entry.card.image_art_crop" alt="" loading="lazy"
               class="h-10 w-14 shrink-0 rounded-sm object-cover"/>
          <span class="flex min-w-0 flex-col">
            <span class="truncate font-medium">
              {{ entry.printed_name ?? entry.card.name }}
              <UBadge v-if="entry.foil" size="sm" color="warning" variant="subtle" :label="t('collection.foil')"/>
              <span v-if="entry.set_code" class="text-xs text-muted">({{ entry.set_code.toUpperCase() }}<template v-if="entry.lang && entry.lang !== 'en'"> · {{ entry.lang.toUpperCase() }}</template>)</span>
            </span>
            <span class="truncate text-xs text-muted">
              <template v-if="entry.printed_name">{{ entry.card.name }} · </template>{{ entry.card.type_line }}
              <template v-if="entry.price_eur !== null"> · {{ t('collection.each', {price: formatEuro(entry.price_eur)}) }}</template>
            </span>
          </span>
        </button>
        <div class="w-44">
          <LocationSelect :model-value="entry.location_id" :locations="locations" size="sm"
                          :aria-label="t('collection.location')" @update:model-value="value => move(entry, value)"/>
        </div>
        <div class="flex items-center gap-1">
          <UButton icon="i-lucide-minus" size="sm" color="neutral" variant="outline" :aria-label="t('collection.less')"
                   @click="setQuantity(entry, entry.quantity - 1)"/>
          <span class="w-8 text-center font-medium tabular-nums">{{ entry.quantity }}</span>
          <UButton icon="i-lucide-plus" size="sm" color="neutral" variant="outline" :aria-label="t('collection.more')"
                   @click="setQuantity(entry, entry.quantity + 1)"/>
        </div>
        <UButton v-if="canMergePrintings(entry)" icon="i-lucide-combine" size="sm" color="neutral" variant="ghost"
                 :aria-label="t('collection.mergePrintings')" :title="t('collection.mergePrintings')" @click="merge(entry)"/>
        <UButton icon="i-lucide-trash-2" size="sm" color="error" variant="ghost" :aria-label="t('collection.remove')"
                 @click="remove(entry)"/>
      </li>
    </ul>

    <UButton v-if="entries.length < totals.entries" class="self-center" color="neutral" variant="outline"
             :loading="loading" :label="t('cards.more')" @click="load(true)"/>

    <CardDetailModal :oracle-id="selected" @close="selected = null"/>
    <AddCardModal v-model:open="adding" :locations="locations" :default-location="defaultLocation" @added="refresh"/>
    <ImportModal v-model:open="importing" :locations="locations" :default-location="defaultLocation" @imported="refresh"/>
    <LocationsModal v-model:open="managing" :locations="locations" @changed="refresh"/>
  </div>
</template>
