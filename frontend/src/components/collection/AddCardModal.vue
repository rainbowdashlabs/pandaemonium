<script setup lang="ts">
import {ref, watch} from 'vue'
import {type CardSummary, searchCards} from '../../api/cards'
import {addToCollection, type Location} from '../../api/collection'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'
import LocationSelect from './LocationSelect.vue'

/** Finds a card by name and adds copies of it to the collection; stays open for the next card. */
const props = defineProps<{ locations: Location[], defaultLocation: number | null }>()
const open = defineModel<boolean>('open', {default: false})
const emit = defineEmits<{ added: [] }>()
const toast = useToast()

const text = ref('')
const results = ref<CardSummary[]>([])
const quantity = ref(1)
const foil = ref(false)
const location = ref<number | null>(null)
const busy = ref(false)
let generation = 0
let debounce: ReturnType<typeof setTimeout> | undefined

watch(open, isOpen => {
    if (!isOpen) return
    text.value = ''
    results.value = []
    quantity.value = 1
    foil.value = false
    location.value = props.defaultLocation
})

watch(text, value => {
    clearTimeout(debounce)
    debounce = setTimeout(async () => {
        const current = ++generation
        if (value.trim().length < 2) {
            results.value = []
            return
        }
        try {
            const page = await searchCards({q: value, limit: 8})
            if (current === generation) results.value = page.cards
        } catch (failure) {
            toast.add({title: errorMessage(failure), color: 'error'})
        }
    }, 200)
})

async function add(card: CardSummary) {
    if (busy.value) return
    busy.value = true
    try {
        await addToCollection({oracle_id: card.oracle_id, quantity: quantity.value, location_id: location.value,
            foil: foil.value})
        toast.add({title: t('collection.added', {count: quantity.value, name: card.name}), color: 'success'})
        text.value = ''
        results.value = []
        quantity.value = 1
        emit('added')
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        busy.value = false
    }
}
</script>

<template>
  <UModal v-model:open="open" :title="t('collection.add')">
    <template #body>
      <div class="flex flex-col gap-3">
        <div class="grid grid-cols-[1fr_6rem] gap-3">
          <UFormField :label="t('collection.location')">
            <LocationSelect v-model="location" :locations="locations"/>
          </UFormField>
          <UFormField :label="t('collection.quantity')">
            <UInputNumber v-model="quantity" :min="1" :max="9999" class="w-full"/>
          </UFormField>
        </div>
        <UCheckbox v-model="foil" :label="t('collection.foil')"/>
        <UFormField :label="t('cards.search')">
          <UInput v-model="text" icon="i-lucide-search" :placeholder="t('cards.searchPlaceholder')" class="w-full" autofocus/>
        </UFormField>
        <ul class="m-0 flex list-none flex-col gap-1 p-0">
          <li v-for="card in results" :key="card.oracle_id">
            <button type="button" :disabled="busy"
                    class="flex w-full items-center gap-3 rounded-md p-1.5 text-left hover:bg-elevated"
                    @click="add(card)">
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
