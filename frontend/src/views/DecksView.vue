<script setup lang="ts">
import {onMounted, ref} from 'vue'
import {useRouter} from 'vue-router'
import {createDeck, type DeckSummary, fetchDecks, FORMATS} from '../api/decks'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const router = useRouter()
const decks = ref<DeckSummary[]>([])
const error = ref('')
const creating = ref(false)
const name = ref('')
const format = ref<string>('commander')
const busy = ref(false)

const FORMAT_ITEMS = FORMATS.map((value): {label: string, value: string} => ({label: t(`formats.${value}`), value}))

onMounted(async () => {
    try {
        decks.value = await fetchDecks()
    } catch (failure) {
        error.value = errorMessage(failure)
    }
})

async function create() {
    if (busy.value) return
    busy.value = true
    try {
        const deck = await createDeck(name.value, format.value)
        await router.push({name: 'Deck', params: {id: deck.id}})
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="headline m-0 text-3xl">{{ t('decks.title') }}</h1>
      <UButton icon="i-lucide-plus" :label="t('decks.create')" @click="creating = true; name = ''"/>
    </div>
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <p v-if="!decks.length && !error" class="m-0 text-muted">{{ t('decks.empty') }}</p>
    <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
      <RouterLink v-for="deck in decks" :key="deck.id" :to="{name: 'Deck', params: {id: deck.id}}"
                  class="group overflow-hidden rounded-md border border-default bg-default hover:border-accented">
        <div class="relative h-32 bg-elevated">
          <img v-if="deck.commanders[0]?.image_art_crop" :src="deck.commanders[0].image_art_crop" alt=""
               class="h-full w-full object-cover"/>
          <UIcon v-else name="i-lucide-layers" class="absolute inset-0 m-auto size-10 text-muted"/>
        </div>
        <div class="flex flex-col gap-1 p-3">
          <span class="headline text-lg group-hover:underline">{{ deck.name }}</span>
          <span class="text-sm text-muted">
            {{ t(`formats.${deck.format}`) }} · {{ t('decks.cardCount', {count: deck.cards}, deck.cards) }}
          </span>
          <span v-if="deck.commanders.length" class="truncate text-sm">{{ deck.commanders.map(card => card.name).join(' & ') }}</span>
        </div>
      </RouterLink>
    </div>

    <UModal v-model:open="creating" :title="t('decks.create')">
      <template #body>
        <form id="create-deck" class="flex flex-col gap-3" @submit.prevent="create">
          <UFormField :label="t('decks.name')">
            <UInput v-model="name" class="w-full" maxlength="120" required autofocus/>
          </UFormField>
          <UFormField :label="t('decks.format')">
            <USelect v-model="format" :items="FORMAT_ITEMS" class="w-full"/>
          </UFormField>
        </form>
      </template>
      <template #footer>
        <div class="flex w-full justify-end gap-2">
          <UButton color="neutral" variant="outline" :label="t('common.cancel')" @click="creating = false"/>
          <UButton type="submit" form="create-deck" :loading="busy" :label="t('decks.create')"/>
        </div>
      </template>
    </UModal>
  </div>
</template>
