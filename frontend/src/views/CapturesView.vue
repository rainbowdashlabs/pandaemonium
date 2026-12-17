<script setup lang="ts">
import {useConfirm} from '@emberbox/ui'
import {onMounted, ref, watch} from 'vue'
import {type Capture, type CaptureOutcome, deleteCapture, deleteCapturesBefore, fetchCaptures, formatBytes} from '../api/captures'
import CaptureTile from '../components/captures/CaptureTile.vue'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

/** The user's kept scans: card images with their decision and confidence, filterable, deletable one by one or by age. */
const PAGE = 60
const OUTCOMES: CaptureOutcome[] = ['counted', 'picked', 'dismissed', 'open', 'superseded']
const toast = useToast()
const confirm = useConfirm()

const captures = ref<Capture[]>([])
const total = ref(0)
const used = ref(0)
const outcome = ref<CaptureOutcome | 'all'>('all')
const before = ref('')
const loading = ref(false)
const outcomeItems = [{label: t('captures.allOutcomes'), value: 'all'},
    ...OUTCOMES.map(value => ({label: t(`captures.outcomes.${value}`), value}))]

async function load(more = false) {
    loading.value = true
    try {
        const page = await fetchCaptures({outcome: outcome.value === 'all' ? undefined : outcome.value, limit: PAGE,
            offset: more ? captures.value.length : 0})
        captures.value = more ? [...captures.value, ...page.captures] : page.captures
        total.value = page.total
        if (page.used_bytes !== null) used.value = page.used_bytes
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        loading.value = false
    }
}

async function remove(capture: Capture) {
    try {
        await deleteCapture(capture.id)
        captures.value = captures.value.filter(other => other.id !== capture.id)
        total.value -= 1
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** Deletes every scan taken before the chosen day (local midnight, the day itself stays), after asking. */
async function removeBefore() {
    if (!before.value) return
    const day = new Date(`${before.value}T00:00`)
    const confirmed = await confirm(t('captures.deleteQuestion', {date: day.toLocaleDateString('de-DE')}), {
        description: t('captures.deleteDescription'), confirmLabel: t('captures.deleteOld'), danger: true,
    })
    if (!confirmed) return
    try {
        const {deleted} = await deleteCapturesBefore(day.toISOString())
        toast.add({title: t('captures.deleted', {count: deleted}), color: 'success'})
        await load()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

watch(outcome, () => void load())
onMounted(() => void load())
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-col">
      <RouterLink to="/sammlung" class="text-sm text-muted hover:underline">← {{ t('collection.title') }}</RouterLink>
      <h1 class="headline m-0 text-3xl">{{ t('captures.title') }}</h1>
      <p class="m-0 max-w-3xl text-sm text-muted">{{ t('captures.intro') }}</p>
      <p class="m-0 text-sm">{{ t('captures.summary', {count: total, size: formatBytes(used)}) }}</p>
    </div>
    <div class="flex flex-wrap items-end gap-3">
      <UFormField :label="t('captures.outcome')" class="w-52">
        <USelect v-model="outcome" :items="outcomeItems" class="w-full"/>
      </UFormField>
      <UButton to="/api/captures/export" external download icon="i-lucide-download" color="neutral" variant="outline"
               :label="t('captures.export')" :title="t('captures.exportHint')"/>
      <UFormField :label="t('captures.deleteBefore')">
        <div class="flex gap-2">
          <UInput v-model="before" type="date"/>
          <UButton color="error" variant="outline" icon="i-lucide-trash-2" :disabled="!before" :label="t('captures.deleteOld')"
                   @click="removeBefore"/>
        </div>
      </UFormField>
    </div>
    <p v-if="!loading && !captures.length" class="m-0 text-sm text-muted">{{ t('captures.none') }}</p>
    <div class="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-6">
      <CaptureTile v-for="capture in captures" :key="capture.id" :capture="capture" @delete="remove"/>
    </div>
    <UButton v-if="captures.length < total" class="self-center" color="neutral" variant="outline" :loading="loading"
             :label="t('cards.more')" @click="load(true)"/>
  </div>
</template>
