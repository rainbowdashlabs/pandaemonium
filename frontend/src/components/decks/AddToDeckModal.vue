<script setup lang="ts">
import {ref, watch} from 'vue'
import {type CardSummary, searchCards} from '../../api/cards'
import {type Board, BOARDS, type Deck} from '../../api/decks'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'

/**
 * Finds cards by name and has the deck page put one copy more onto a board; for commander decks with a commander
 * the search keeps to the commander's colour identity. Stays open for the next card.
 */
const props = defineProps<{ deck: Deck, identity: string | null }>()
const open = defineModel<boolean>('open', {default: false})
const emit = defineEmits<{ add: [card: CardSummary, board: Board] }>()
const toast = useToast()

const text = ref('')
const board = ref<Board>('main')
const results = ref<CardSummary[]>([])
let generation = 0
let debounce: ReturnType<typeof setTimeout> | undefined

const BOARD_ITEMS = BOARDS.map(value => ({label: t(`boards.${value}`), value}))

watch(open, isOpen => {
    if (!isOpen) return
    text.value = ''
    results.value = []
    board.value = props.deck.format === 'commander' && !props.deck.cards.some(line => line.board === 'commander')
        ? 'commander' : 'main'
})

watch([text, board], () => {
    clearTimeout(debounce)
    debounce = setTimeout(async () => {
        const current = ++generation
        if (text.value.trim().length < 2) {
            results.value = []
            return
        }
        try {
            const identity = board.value === 'commander' ? undefined : props.identity ?? undefined
            const page = await searchCards({q: text.value, identity, limit: 8, playable: true})
            if (current === generation) results.value = page.cards
        } catch (failure) {
            toast.add({title: errorMessage(failure), color: 'error'})
        }
    }, 200)
})

/** Asks the deck page to add one copy, so the page orders the answer among its other changes. */
function add(card: CardSummary) {
    emit('add', card, board.value)
    text.value = ''
}
</script>

<template>
  <UModal v-model:open="open" :title="t('decks.addCard')">
    <template #body>
      <div class="flex flex-col gap-3">
        <div class="grid grid-cols-[1fr_10rem] gap-3">
          <UFormField :label="t('cards.search')">
            <UInput v-model="text" icon="i-lucide-search" class="w-full" autofocus/>
          </UFormField>
          <UFormField :label="t('decks.board')">
            <USelect v-model="board" :items="BOARD_ITEMS" class="w-full"/>
          </UFormField>
        </div>
        <p v-if="identity && board !== 'commander'" class="m-0 text-xs text-muted">{{ t('decks.identityHint', {identity}) }}</p>
        <ul class="m-0 flex list-none flex-col gap-1 p-0">
          <li v-for="card in results" :key="card.oracle_id">
            <button type="button" class="flex w-full items-center gap-3 rounded-md p-1.5 text-left hover:bg-elevated" @click="add(card)">
              <img v-if="card.image_art_crop" :src="card.image_art_crop" alt="" class="h-9 w-12 rounded-sm object-cover"/>
              <span class="flex flex-col">
                <span class="font-medium">{{ card.printed_name ?? card.name }}</span>
                <span class="text-xs text-muted"><template v-if="card.printed_name">{{ card.name }} · </template>{{ card.type_line }}</span>
              </span>
              <UIcon name="i-lucide-plus" class="ml-auto size-5 text-muted"/>
            </button>
          </li>
        </ul>
      </div>
    </template>
  </UModal>
</template>
