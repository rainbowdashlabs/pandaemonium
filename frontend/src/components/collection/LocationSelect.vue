<script setup lang="ts">
import {computed} from 'vue'
import type {Location} from '../../api/collection'
import {t} from '../../i18n'

/** Picks one of the user's locations or none; the value is the location id or null. */
const props = withDefaults(defineProps<{ locations: Location[], size?: 'sm' | 'md' }>(), {size: 'md'})
const model = defineModel<number | null>({default: null})

const NONE = -1
const items = computed(() => [
    {label: t('collection.noLocation'), value: NONE},
    ...props.locations.map(location => ({label: location.name, value: location.id})),
])
const selected = computed({
    get: () => model.value ?? NONE,
    set: (value: number) => { model.value = value === NONE ? null : value },
})
</script>

<template>
  <USelect v-model="selected" :items="items" :size="size" class="w-full"/>
</template>
