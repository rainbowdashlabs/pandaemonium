<script setup lang="ts">
import {ref, watch} from 'vue'
import {importList, type ImportResult, type Location} from '../../api/collection'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'
import LocationSelect from './LocationSelect.vue'

/**
 * Imports a card list: a CSV export (ManaBox, Moxfield, Archidekt …) as a file or pasted, or a
 * text list. It first shows what it found and adds the cards only after a second click.
 */
const props = defineProps<{ locations: Location[], defaultLocation: number | null }>()
const open = defineModel<boolean>('open', {default: false})
const emit = defineEmits<{ imported: [] }>()
const toast = useToast()

const MAX_BYTES = 5_000_000

const content = ref('')
const location = ref<number | null>(null)
const preview = ref<ImportResult | null>(null)
const error = ref('')
const busy = ref(false)

watch(open, isOpen => {
    if (!isOpen) return
    content.value = ''
    preview.value = null
    error.value = ''
    location.value = props.defaultLocation
})
watch([content, location], () => { preview.value = null })

async function readFile(event: Event) {
    const file = (event.target as HTMLInputElement).files?.[0]
    if (!file) return
    if (file.size > MAX_BYTES) {
        error.value = t('collection.import.tooLarge')
        return
    }
    content.value = await file.text()
}

async function run(apply: boolean) {
    if (busy.value || !content.value.trim()) return
    busy.value = true
    error.value = ''
    try {
        const result = await importList(content.value, location.value, apply)
        if (apply) {
            toast.add({title: t('collection.import.done', {count: result.cards}), color: 'success'})
            open.value = false
            emit('imported')
        } else {
            preview.value = result
        }
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}
</script>

<template>
  <UModal v-model:open="open" :title="t('collection.import.title')" :ui="{content: 'max-w-2xl'}">
    <template #body>
      <div class="flex flex-col gap-3">
        <p class="m-0 text-sm text-muted">{{ t('collection.import.intro') }}</p>
        <UFormField :label="t('collection.import.file')">
          <input type="file" accept=".csv,.txt,text/csv,text/plain" class="text-sm" @change="readFile"/>
        </UFormField>
        <UFormField :label="t('collection.import.content')">
          <UTextarea v-model="content" :rows="8" class="w-full font-mono" :placeholder="t('collection.import.placeholder')"/>
        </UFormField>
        <UFormField :label="t('collection.location')">
          <LocationSelect v-model="location" :locations="locations"/>
        </UFormField>
        <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
        <div v-if="preview" class="flex flex-col gap-2 rounded-md border border-default p-3">
          <p class="m-0 font-medium">{{ t('collection.import.found', {count: preview.cards, lines: preview.lines.length}) }}</p>
          <div v-if="preview.unmatched.length" class="flex flex-col gap-1">
            <p class="m-0 text-sm text-warning">{{ t('collection.import.unmatched', {count: preview.unmatched.length}) }}</p>
            <ul class="m-0 max-h-32 list-disc overflow-y-auto pl-5 text-sm text-muted">
              <li v-for="(name, index) in preview.unmatched" :key="index">{{ name }}</li>
            </ul>
          </div>
        </div>
      </div>
    </template>
    <template #footer>
      <div class="flex w-full justify-end gap-2">
        <UButton color="neutral" variant="outline" :label="t('common.cancel')" @click="open = false"/>
        <UButton v-if="!preview" :loading="busy" :disabled="!content.trim()" :label="t('collection.import.check')"
                 @click="run(false)"/>
        <UButton v-else :loading="busy" :disabled="preview.cards === 0" icon="i-lucide-download"
                 :label="t('collection.import.apply', {count: preview.cards})" @click="run(true)"/>
      </div>
    </template>
  </UModal>
</template>
