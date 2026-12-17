<script setup lang="ts">
import {computed} from 'vue'
import {splitSymbols, symbolUrl} from './symbols'

/** Text with Scryfall's symbols such as `{2}{G}` or `{T}` drawn as their images; everything else stays text. */
const props = defineProps<{ text: string }>()

const parts = computed(() => splitSymbols(props.text))
</script>

<template>
  <span>
    <template v-for="(part, index) in parts" :key="index">
      <img v-if="part.symbol" :src="symbolUrl(part.text)" :alt="part.text" class="mx-px inline size-[1.05em] align-[-0.15em]"
           loading="lazy"/>
      <template v-else>{{ part.text }}</template>
    </template>
  </span>
</template>
