<script setup lang="ts">
import {ref, watch} from 'vue'
import type {CardSummary} from '../../api/cards'
import {type Deck, fetchTogether, type Together} from '../../api/decks'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'

/** Cards the user's own other decks often play together with this deck's cards, with a button to put one into the deck. */
const props = defineProps<{ deck: Deck }>()
const emit = defineEmits<{ add: [card: CardSummary] }>()

const together = ref<Together[] | null>(null)
const error = ref('')
let latest = 0

watch(() => props.deck, async deck => {
    const request = ++latest
    try {
        const result = await fetchTogether(deck.id)
        if (request !== latest) return
        together.value = result
        error.value = ''
    } catch (failure) {
        if (request === latest) error.value = errorMessage(failure)
    }
}, {immediate: true})
</script>

<template>
  <section class="flex flex-col gap-2">
    <h2 class="eyebrow m-0">{{ t('together.title') }}</h2>
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <p v-else-if="together && !together.length" class="m-0 text-sm text-muted">{{ t('together.none') }}</p>
    <ul v-else-if="together" class="m-0 flex list-none flex-col gap-1 p-0">
      <li v-for="entry in together" :key="entry.card.oracle_id" class="flex flex-wrap items-center gap-2 text-sm">
        <UButton size="xs" color="neutral" variant="outline" icon="i-lucide-plus" :label="entry.card.name" @click="emit('add', entry.card)"/>
        <span class="text-muted">{{ t('together.decks', {count: entry.decks}) }}</span>
        <span class="text-muted">{{ entry.owned ? t('together.owned', {count: entry.owned}) : t('together.notOwned') }}</span>
      </li>
    </ul>
    <p class="m-0 text-xs text-muted">{{ t('together.hint') }}</p>
  </section>
</template>
