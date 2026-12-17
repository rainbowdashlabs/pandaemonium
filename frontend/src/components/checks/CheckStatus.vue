<script setup lang="ts">
import {t} from '../../i18n'

/** One line of a checklist: a coloured status icon, the status for screen readers, then the text. */
const props = defineProps<{
    status: 'ok' | 'warn' | 'bad' | 'info'
    labels: 'analysis.status' | 'scan.status'
}>()

const STATUS = {
    ok: {text: 'text-success', icon: 'i-lucide-circle-check'},
    warn: {text: 'text-warning', icon: 'i-lucide-circle-alert'},
    bad: {text: 'text-error', icon: 'i-lucide-circle-x'},
    info: {text: 'text-muted', icon: 'i-lucide-info'},
} as const
</script>

<template>
  <div class="flex items-start gap-2">
    <UIcon :name="STATUS[props.status].icon" class="mt-0.5 size-5 shrink-0" :class="STATUS[props.status].text"/>
    <span><span class="sr-only">{{ t(`${props.labels}.${props.status}`) }}: </span><slot/></span>
  </div>
</template>
