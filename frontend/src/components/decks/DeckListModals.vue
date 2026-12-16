<script setup lang="ts">
import {copyToClipboard} from '@emberbox/ui'
import {computed, ref, watch} from 'vue'
import {type Deck, type DeckImportResult, exportDeck, importDeckList, pullList} from '../../api/decks'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'

/**
 * The deck page's list dialogs: importing a list (first checked, then added, optionally replacing
 * the deck), exporting it as text, and the pull list of where its cards lie.
 */
const props = defineProps<{ deck: Deck, mode: 'import' | 'export' | 'pull' | null }>()
const emit = defineEmits<{ close: [], imported: [] }>()
const toast = useToast()

const content = ref('')
const replace = ref(false)
const preview = ref<DeckImportResult | null>(null)
const exported = ref('')
const error = ref('')
const busy = ref(false)

const pull = computed(() => pullList(props.deck.cards))

watch(() => props.mode, async mode => {
    error.value = ''
    preview.value = null
    if (mode === 'import') {
        content.value = ''
        replace.value = false
    }
    if (mode === 'export') {
        try {
            exported.value = await exportDeck(props.deck.id)
        } catch (failure) {
            error.value = errorMessage(failure)
        }
    }
})
watch([content, replace], () => { preview.value = null })

async function runImport(apply: boolean) {
    if (busy.value || !content.value.trim()) return
    busy.value = true
    error.value = ''
    try {
        const result = await importDeckList(props.deck.id, content.value, apply, replace.value)
        if (apply) {
            toast.add({title: t('decks.importDone', {count: result.cards}), color: 'success'})
            emit('imported')
            emit('close')
        } else {
            preview.value = result
        }
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}

async function copy() {
    await copyToClipboard(exported.value)
    toast.add({title: t('decks.copied'), color: 'success'})
}

const TITLES = {import: 'decks.import', export: 'decks.export', pull: 'decks.pull'} as const
</script>

<template>
  <UModal :open="mode !== null" :title="mode ? t(TITLES[mode]) : ''" :ui="{content: 'max-w-2xl'}"
          @update:open="open => { if (!open) emit('close') }">
    <template #body>
      <UAlert v-if="error" color="error" variant="subtle" :title="error" class="mb-3"/>
      <div v-if="mode === 'import'" class="flex flex-col gap-3">
        <p class="m-0 text-sm text-muted">{{ t('decks.importIntro') }}</p>
        <UTextarea v-model="content" :rows="10" class="w-full font-mono" :placeholder="'Commander\n1 Atraxa, Praetors\' Voice\n\nDeck\n1 Sol Ring'"/>
        <UCheckbox v-model="replace" :label="t('decks.replace')"/>
        <div v-if="preview" class="flex flex-col gap-1 rounded-md border border-default p-3 text-sm">
          <span class="font-medium">{{ t('decks.importFound', {count: preview.cards}, preview.cards) }}</span>
          <template v-if="preview.unmatched.length">
            <span class="text-warning">{{ t('collection.import.unmatched', {count: preview.unmatched.length}) }}</span>
            <span class="text-muted">{{ preview.unmatched.join(', ') }}</span>
          </template>
        </div>
      </div>
      <div v-else-if="mode === 'export'" class="flex flex-col gap-3">
        <UTextarea :model-value="exported" :rows="14" class="w-full font-mono" readonly/>
      </div>
      <div v-else-if="mode === 'pull'" class="flex flex-col gap-4">
        <p class="m-0 text-sm text-muted">{{ t('decks.pullIntro') }}</p>
        <section v-for="stop in pull.stops" :key="stop.location ?? ''" class="flex flex-col gap-1">
          <h3 class="eyebrow m-0">{{ stop.location ?? t('collection.noLocation') }}</h3>
          <ul class="m-0 list-none p-0 text-sm">
            <li v-for="card in stop.cards" :key="card.name">{{ card.quantity }}× {{ card.name }}</li>
          </ul>
        </section>
        <section v-if="pull.missing.length" class="flex flex-col gap-1">
          <h3 class="eyebrow m-0 text-error">{{ t('decks.missing') }}</h3>
          <ul class="m-0 list-none p-0 text-sm">
            <li v-for="card in pull.missing" :key="card.name">{{ card.quantity }}× {{ card.name }}</li>
          </ul>
        </section>
      </div>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton color="neutral" variant="outline" :label="t('common.close')" @click="emit('close')"/>
        <template v-if="mode === 'import'">
          <UButton v-if="!preview" :loading="busy" :disabled="!content.trim()" :label="t('collection.import.check')"
                   @click="runImport(false)"/>
          <UButton v-else :loading="busy" :disabled="preview.cards === 0"
                   :label="t('decks.importApply', {count: preview.cards})" @click="runImport(true)"/>
        </template>
        <UButton v-if="mode === 'export'" icon="i-lucide-copy" :label="t('decks.copy')" @click="copy"/>
      </div>
    </template>
  </UModal>
</template>
