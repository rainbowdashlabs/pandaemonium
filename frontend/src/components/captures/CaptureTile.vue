<script setup lang="ts">
import {type Capture, captureImageUrl, formatShare} from '../../api/captures'
import {t} from '../../i18n'

/** One kept scan: its card image, the card and how it ended, how sure the recognition was, and a delete button. */
defineProps<{ capture: Capture }>()
const emit = defineEmits<{ delete: [capture: Capture] }>()
</script>

<template>
  <figure class="m-0 flex flex-col gap-1 rounded-md border border-default p-1.5 text-xs">
    <img :src="captureImageUrl(capture.id)" alt="" loading="lazy" class="aspect-[488/680] w-full rounded-sm bg-elevated object-cover"/>
    <figcaption class="flex flex-col gap-0.5">
      <span class="truncate font-medium">{{ capture.card?.name ?? t('captures.noCard') }}</span>
      <span class="text-muted">{{ t(`captures.outcomes.${capture.outcome}`) }} · {{ new Date(capture.captured_at).toLocaleString('de-DE') }}</span>
      <span class="text-muted">
        {{ t('captures.confidence', {similarity: formatShare(capture.similarity), margin: formatShare(capture.margin)}) }}
      </span>
      <span v-if="capture.read_name" class="truncate text-muted">
        {{ t('captures.read', {name: capture.read_name, confidence: formatShare(capture.read_confidence)}) }}
      </span>
      <UButton size="xs" color="error" variant="ghost" icon="i-lucide-trash-2" class="self-start"
               :label="t('captures.delete')" @click="emit('delete', capture)"/>
    </figcaption>
  </figure>
</template>
