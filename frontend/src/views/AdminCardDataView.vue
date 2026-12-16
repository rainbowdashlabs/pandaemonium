<script setup lang="ts">
import {usePolling} from '@emberbox/ui'
import {computed, ref} from 'vue'
import {type CardDataStatus, fetchCardDataStatus, type Job, type JobKind, startCardDataJob} from '../api/cardData'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const toast = useToast()
const status = ref<CardDataStatus | null>(null)
const error = ref('')

const {refresh} = usePolling(async () => {
    try {
        status.value = await fetchCardDataStatus()
        error.value = ''
    } catch (failure) {
        error.value = errorMessage(failure)
        throw failure
    }
}, {intervalMs: 5000, maxIntervalMs: 60000})

const counts = computed(() => status.value ? [
    {label: t('admin.cardData.cards'), value: status.value.cards},
    {label: t('admin.cardData.printings'), value: status.value.printings},
    {label: t('admin.cardData.taggedCards'), value: status.value.tagged_cards},
    {label: t('admin.cardData.indexedPrintings'), value: status.value.indexed_printings},
] : [])

async function start(kind: JobKind) {
    try {
        await startCardDataJob(kind)
        toast.add({title: t('admin.cardData.started'), color: 'success'})
        await refresh()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

function formatTime(value: string | null): string {
    return value ? new Date(value).toLocaleString('de-DE') : t('admin.cardData.never')
}

/** The counts of a successful run in words: cards and printings, or tags and how many cards they mark. */
function resultText(job: Job): string {
    const counts = job.last_run?.counts ?? {}
    if (job.kind === 'cards') {
        return t('admin.cardData.cardsResult', {cards: format(counts.cards ?? 0), printings: format(counts.printings ?? 0)})
    }
    if (job.kind === 'texts') {
        return t('admin.cardData.textsResult', {embedded: format(counts.embedded ?? 0)})
    }
    if (job.kind === 'images') {
        return t('admin.cardData.imagesResult', {embedded: format(counts.embedded ?? 0), failed: format(counts.failed ?? 0)})
    }
    const assignments = Object.values(counts).reduce((sum, count) => sum + count, 0)
    return t('admin.cardData.tagsResult', {tags: Object.keys(counts).length, assignments: format(assignments)})
}

function format(value: number): string {
    return value.toLocaleString('de-DE')
}

function statusColor(job: Job): 'info' | 'success' | 'error' | 'neutral' {
    if (job.running) return 'info'
    if (job.last_run?.status === 'succeeded') return 'success'
    if (job.last_run?.status === 'failed') return 'error'
    return 'neutral'
}

function statusLabel(job: Job): string {
    if (job.running) return t('admin.cardData.running')
    return job.last_run ? t(`admin.cardData.status.${job.last_run.status}`) : t('admin.cardData.never')
}
</script>

<template>
  <div class="flex flex-col gap-5">
    <div class="flex flex-col gap-1">
      <h1 class="headline m-0 text-3xl">{{ t('admin.cardData.title') }}</h1>
      <p class="m-0 max-w-3xl text-muted">{{ t('admin.cardData.intro') }}</p>
    </div>

    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>

    <div class="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <UCard v-for="count in counts" :key="count.label">
        <p class="eyebrow m-0">{{ count.label }}</p>
        <p class="headline m-0 text-3xl">{{ count.value.toLocaleString('de-DE') }}</p>
      </UCard>
    </div>

    <div v-if="status" class="grid gap-3 md:grid-cols-2">
      <UCard v-for="job in status.jobs" :key="job.kind">
        <div class="flex flex-col gap-2">
          <div class="flex items-center justify-between gap-2">
            <h2 class="headline m-0 text-xl">{{ t(`admin.cardData.jobs.${job.kind}.title`) }}</h2>
            <UBadge :color="statusColor(job)" variant="subtle" :label="statusLabel(job)"/>
          </div>
          <p class="m-0 text-sm text-muted">{{ t(`admin.cardData.jobs.${job.kind}.text`) }}</p>
          <dl class="m-0 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-sm">
            <dt class="text-muted">{{ t('admin.cardData.lastSuccess') }}</dt>
            <dd class="m-0">{{ formatTime(job.last_success) }}</dd>
            <template v-if="job.last_run">
              <dt class="text-muted">{{ t('admin.cardData.lastRun') }}</dt>
              <dd class="m-0">{{ formatTime(job.last_run.started_at) }}</dd>
              <template v-if="job.last_run.counts">
                <dt class="text-muted">{{ t('admin.cardData.result') }}</dt>
                <dd class="m-0">{{ resultText(job) }}</dd>
              </template>
              <template v-if="job.last_run.error">
                <dt class="text-muted">{{ t('admin.cardData.error') }}</dt>
                <dd class="m-0 break-words font-mono text-xs">{{ job.last_run.error }}</dd>
              </template>
            </template>
          </dl>
          <UButton class="self-start" icon="i-lucide-refresh-cw" :loading="job.running" :disabled="job.running"
                   :label="t('admin.cardData.startNow')" @click="start(job.kind)"/>
        </div>
      </UCard>
    </div>
  </div>
</template>
