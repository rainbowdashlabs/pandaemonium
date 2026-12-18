<script setup lang="ts">
import {computed} from 'vue'
import type {Ownership} from '../../api/decks'
import {t} from '../../i18n'

/** How the collection covers a deck card, with where the copies lie and which other decks play it on hover. */
const props = defineProps<{ ownership: Ownership }>()

const COLORS = {owned: 'success', shared: 'warning', partial: 'warning', missing: 'error'} as const

const details = computed(() => [
    ...props.ownership.locations.map(([location, count]) => t('decks.lies', {count, location: location ?? t('collection.noLocation')})),
    ...props.ownership.other_decks.map(([deck, count]) => t('decks.alsoIn', {count, deck})),
].join('\n'))
</script>

<template>
  <UTooltip :text="details" :disabled="!details" :content="{side: 'left'}" :ui="{content: 'whitespace-pre-line h-auto'}">
    <UBadge :color="COLORS[ownership.status]" variant="subtle" size="sm"
            :label="t(`decks.ownership.${ownership.status}`, {owned: ownership.owned})"/>
  </UTooltip>
</template>
