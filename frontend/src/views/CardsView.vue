<script setup lang="ts">
import {computed, onMounted, ref, watch} from 'vue'
import {type CardSummary, fetchTags, searchCards, type Tag} from '../api/cards'
import CardDetailModal from '../components/cards/CardDetailModal.vue'
import ColorIdentityPicker from '../components/cards/ColorIdentityPicker.vue'
import {i18n, t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const PAGE = 40

const text = ref('')
const identity = ref('')
const tag = ref<string | undefined>(undefined)
const tags = ref<Tag[]>([])
const cards = ref<CardSummary[]>([])
const total = ref(0)
const loading = ref(false)
const error = ref('')
const selected = ref<string | null>(null)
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

/** Loads the first page anew, or the next page with `more`; answers of outdated searches are dropped. */
async function load(more = false) {
    const current = ++generation
    loading.value = true
    error.value = ''
    try {
        const page = await searchCards({
            q: text.value, tag: tag.value, identity: identity.value || undefined,
            limit: PAGE, offset: more ? cards.value.length : 0,
        })
        if (current !== generation) return
        cards.value = more ? [...cards.value, ...page.cards] : page.cards
        total.value = page.total
    } catch (failure) {
        if (current === generation) error.value = errorMessage(failure)
    } finally {
        if (current === generation) loading.value = false
    }
}

watch(text, () => {
    clearTimeout(debounce)
    debounce = setTimeout(() => void load(), 250)
})
watch([identity, tag], () => void load())

onMounted(async () => {
    void load()
    try {
        tags.value = await fetchTags()
    } catch (failure) {
        error.value = errorMessage(failure)
    }
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <h1 class="headline m-0 text-3xl">{{ t('cards.title') }}</h1>

    <div class="flex flex-wrap items-end gap-3">
      <UFormField :label="t('cards.search')" class="min-w-64 grow">
        <UInput v-model="text" icon="i-lucide-search" :placeholder="t('cards.searchPlaceholder')" class="w-full"/>
      </UFormField>
      <UFormField :label="t('cards.tag')">
        <USelect v-model="tag" :items="tagItems" :placeholder="t('cards.anyTag')" class="w-56"/>
      </UFormField>
      <UButton v-if="tag" color="neutral" variant="ghost" icon="i-lucide-x" :label="t('cards.clearTag')" @click="tag = undefined"/>
      <UFormField :label="t('cards.identity')">
        <ColorIdentityPicker v-model="identity"/>
      </UFormField>
    </div>

    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <p class="m-0 text-sm text-muted">{{ t('cards.found', {count: total.toLocaleString('de-DE')}, total) }}</p>

    <div class="grid grid-cols-2 gap-3 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
      <button v-for="card in cards" :key="card.oracle_id" type="button"
              class="group flex flex-col gap-1 text-left" @click="selected = card.oracle_id">
        <img v-if="card.image_normal" :src="card.image_normal" :alt="card.name" loading="lazy"
             class="aspect-[488/680] w-full rounded-[4.75%/3.5%] bg-elevated object-cover transition group-hover:brightness-110"/>
        <div v-else class="flex aspect-[488/680] w-full items-center justify-center rounded-md bg-elevated p-2 text-center text-sm">
          {{ card.printed_name ?? card.name }}
        </div>
        <span v-if="card.printed_name" class="block truncate text-center text-xs text-muted">{{ card.printed_name }}</span>
      </button>
    </div>

    <UButton v-if="cards.length < total" class="self-center" color="neutral" variant="outline" :loading="loading"
             :label="t('cards.more')" @click="load(true)"/>

    <CardDetailModal :oracle-id="selected" @close="selected = null"/>
  </div>
</template>
