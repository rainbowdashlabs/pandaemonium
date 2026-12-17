<script setup lang="ts">
import {ref, watch} from 'vue'
import {type ComboCard, type Combos, type Deck, fetchCombos} from '../../api/decks'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'

/**
 * The deck's combos from Commander Spellbook: those it holds, and those one more card would
 * complete, with that card's copies in the collection and a button to put it into the deck.
 */
const props = defineProps<{ deck: Deck }>()
const emit = defineEmits<{ add: [card: ComboCard] }>()

const combos = ref<Combos | null>(null)
const error = ref('')
let latest = 0

watch(() => props.deck.id, () => {
    combos.value = null
})

watch(() => props.deck, async deck => {
    const request = ++latest
    try {
        const result = await fetchCombos(deck.id)
        if (request !== latest) return
        combos.value = result
        error.value = ''
    } catch (failure) {
        if (request === latest) error.value = errorMessage(failure)
    }
}, {immediate: true})
</script>

<template>
  <section class="flex flex-col gap-3">
    <h2 class="eyebrow m-0">{{ t('combos.title') }}</h2>
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <p v-else-if="!combos" class="m-0 text-sm text-muted">{{ t('combos.loading') }}</p>
    <p v-else-if="!combos.available" class="m-0 text-sm text-muted">{{ t('combos.unavailable') }}</p>
    <template v-else>
      <p v-if="!combos.included.length && !combos.almost.length" class="m-0 text-sm text-muted">{{ t('combos.none') }}</p>
      <div v-if="combos.included.length" class="flex flex-col gap-2">
        <h3 class="m-0 text-sm font-semibold">{{ t('combos.included', {count: combos.included.length}) }}</h3>
        <UCard v-for="combo in combos.included" :key="combo.id">
          <p class="m-0 font-medium">{{ combo.cards.map(card => card.name).join(' + ') }}</p>
          <p class="m-0 text-sm text-muted">{{ combo.results.join(', ') }}</p>
          <details v-if="combo.description" class="text-sm">
            <summary class="cursor-pointer">{{ t('combos.howTo') }}</summary>
            <p class="m-0 mt-1 whitespace-pre-line">{{ combo.description }}</p>
          </details>
          <a :href="combo.link" target="_blank" rel="noopener" class="text-sm">{{ t('combos.details') }}</a>
        </UCard>
      </div>
      <div v-if="combos.almost.length" class="flex flex-col gap-2">
        <h3 class="m-0 text-sm font-semibold">{{ t('combos.almost', {count: combos.almost.length}) }}</h3>
        <UCard v-for="combo in combos.almost" :key="combo.id">
          <p class="m-0 font-medium">{{ combo.cards.map(card => card.name).join(' + ') }}</p>
          <p class="m-0 text-sm text-muted">{{ combo.results.join(', ') }}</p>
          <div class="mt-1 flex flex-wrap items-center gap-2">
            <UButton v-for="card in combo.missing" :key="card.name" size="xs" color="neutral" variant="outline" icon="i-lucide-plus"
                     :disabled="!card.oracle_id" :label="t('combos.add', {name: card.name})" @click="emit('add', card)"/>
            <span v-for="card in combo.missing" :key="`owned-${card.name}`" class="text-xs text-muted">
              {{ card.owned ? t('combos.owned', {name: card.name, count: card.owned}) : t('combos.notOwned', {name: card.name}) }}
            </span>
            <a :href="combo.link" target="_blank" rel="noopener" class="text-sm">{{ t('combos.details') }}</a>
          </div>
        </UCard>
      </div>
      <p class="m-0 text-xs text-muted">{{ t('combos.source') }}</p>
    </template>
  </section>
</template>
