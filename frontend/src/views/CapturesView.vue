<script setup lang="ts">
import {useConfirm} from '@emberbox/ui'
import {onBeforeUnmount, onMounted, ref, watch} from 'vue'
import {
    type AllRescanStatus, applyCertainRescans, applyRescan, type Capture, fetchAllRescanStatus, startAllRescan, type CaptureOutcome, deleteCapture, deleteCapturesBefore, fetchCaptures,
    fetchRescanStatus, formatBytes, formatShare, ignoreRescan, type RescanStatus, startRescan,
} from '../api/captures'
import CaptureTile from '../components/captures/CaptureTile.vue'
import {useSession} from '../session'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

/** The user's kept scans: card images with their decision and confidence, filterable, deletable one by one or by age. */
const PAGE = 60
const OUTCOMES: CaptureOutcome[] = ['counted', 'picked', 'checked', 'dismissed', 'open', 'superseded']
const toast = useToast()
const confirm = useConfirm()

const captures = ref<Capture[]>([])
const total = ref(0)
const used = ref(0)
const outcome = ref<CaptureOutcome | 'all' | 'differs'>('all')
const rescan = ref<RescanStatus | null>(null)
const allRescan = ref<AllRescanStatus | null>(null)
const session = useSession()
let polling: ReturnType<typeof setInterval> | undefined
let allPolling: ReturnType<typeof setInterval> | undefined
const before = ref('')
const loading = ref(false)
const outcomeItems = [{label: t('captures.allOutcomes'), value: 'all'},
    ...OUTCOMES.map(value => ({label: t(`captures.outcomes.${value}`), value})),
    {label: t('captures.differing'), value: 'differs'}]

async function load(more = false) {
    loading.value = true
    try {
        const filter = outcome.value === 'all' ? {} : outcome.value === 'differs' ? {rescan: 'differs' as const} : {outcome: outcome.value}
        const page = await fetchCaptures({...filter, limit: PAGE,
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

/** Reads how the rescan stands; while it runs, again every two seconds, and the list once it is done. */
async function refreshRescan() {
    const wasRunning = rescan.value?.running ?? false
    try {
        rescan.value = await fetchRescanStatus()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
        return
    }
    if (rescan.value.running && !polling) polling = setInterval(() => void refreshRescan(), 2000)
    if (!rescan.value.running) {
        clearInterval(polling)
        polling = undefined
        if (wasRunning) await load()
    }
}

/** For admins: how the rescan of all users stands; while it runs, again every two seconds, then the own status and list. */
async function refreshAllRescan() {
    if (!session.isAdmin.value) return
    const wasRunning = allRescan.value?.running ?? false
    try {
        allRescan.value = await fetchAllRescanStatus()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
        return
    }
    if (allRescan.value.running && !allPolling) allPolling = setInterval(() => void refreshAllRescan(), 2000)
    if (!allRescan.value.running) {
        clearInterval(allPolling)
        allPolling = undefined
        if (wasRunning) await Promise.all([load(), refreshRescan()])
    }
}

async function runAllRescan() {
    try {
        await startAllRescan()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
    await refreshAllRescan()
}

async function runRescan() {
    try {
        await startRescan()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
    await refreshRescan()
}

async function settle(capture: Capture, apply: boolean) {
    try {
        if (apply) await applyRescan(capture.id)
        else await ignoreRescan(capture.id)
        await Promise.all([load(), refreshRescan()])
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function applyCertain() {
    try {
        const {applied} = await applyCertainRescans()
        toast.add({title: t('captures.appliedCount', {count: applied}), color: 'success'})
        await Promise.all([load(), refreshRescan()])
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

watch(outcome, () => void load())
onMounted(() => {
    void load()
    void refreshRescan()
    void refreshAllRescan()
})
onBeforeUnmount(() => {
    clearInterval(polling)
    clearInterval(allPolling)
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-col">
      <RouterLink to="/sammlung" class="text-sm text-muted hover:underline">← {{ t('collection.title') }}</RouterLink>
      <h1 class="headline m-0 text-3xl">{{ t('captures.title') }}</h1>
      <p class="m-0 max-w-3xl text-sm text-muted">{{ t('captures.intro') }}</p>
      <p class="m-0 text-sm">{{ t('captures.summary', {count: total, size: formatBytes(used)}) }}</p>
    </div>
    <UCard>
      <div class="flex flex-col gap-2">
        <h2 class="eyebrow m-0">{{ t('captures.rescanTitle') }}</h2>
        <p class="m-0 text-sm text-muted">{{ t('captures.rescanIntro') }}</p>
        <div class="flex flex-wrap items-center gap-2">
          <UButton icon="i-lucide-refresh-cw" :loading="rescan?.running" :disabled="rescan?.running || !total"
                   :label="t('captures.rescanStart')" @click="runRescan"/>
          <UButton v-if="rescan?.differs" color="neutral" variant="outline" icon="i-lucide-check-check"
                   :label="t('captures.applyCertain')" @click="applyCertain"/>
          <span v-if="rescan?.running" class="text-sm">{{ t('captures.rescanProgress', {done: rescan.done, total: rescan.total}) }}</span>
          <span v-else-if="rescan?.finished_at" class="text-sm">{{ t('captures.rescanDone', {count: rescan.differs}) }}</span>
          <span v-if="rescan?.picks" class="text-sm text-muted">
            {{ t('captures.accuracy', {hits: rescan.hits, picks: rescan.picks, share: formatShare(rescan.hits / rescan.picks)}) }}
          </span>
        </div>
        <UAlert v-if="rescan?.error" color="error" variant="subtle" :title="t('captures.rescanFailed')"/>
        <div v-if="session.isAdmin.value" class="flex flex-wrap items-center gap-2">
          <UButton color="neutral" variant="outline" icon="i-lucide-users" :loading="allRescan?.running"
                   :disabled="allRescan?.running" :label="t('captures.rescanAll')" @click="runAllRescan"/>
          <span v-if="allRescan?.running" class="text-sm">{{ t('captures.rescanProgress', {done: allRescan.done, total: allRescan.total}) }}</span>
          <span v-else-if="allRescan?.finished_at" class="text-sm text-muted">{{ t('captures.rescanAllDone') }}</span>
        </div>
        <UAlert v-if="allRescan?.error" color="error" variant="subtle" :title="t('captures.rescanFailed')"/>
      </div>
    </UCard>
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
      <CaptureTile v-for="capture in captures" :key="capture.id" :capture="capture" @delete="remove"
                   @apply="capture => settle(capture, true)" @ignore="capture => settle(capture, false)"/>
    </div>
    <UButton v-if="captures.length < total" class="self-center" color="neutral" variant="outline" :loading="loading"
             :label="t('cards.more')" @click="load(true)"/>
  </div>
</template>
