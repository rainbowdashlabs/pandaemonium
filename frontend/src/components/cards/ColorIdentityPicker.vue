<script setup lang="ts">
import {t} from '../../i18n'

/**
 * Picks a colour identity as letters of WUBRG. Empty means no filter; `C` alone means colourless
 * only. Picking a colour drops `C`, picking `C` drops the colours.
 */
const model = defineModel<string>({default: ''})

const OPTIONS = ['W', 'U', 'B', 'R', 'G', 'C'] as const

function toggle(letter: string) {
    if (letter === 'C') {
        model.value = model.value === 'C' ? '' : 'C'
        return
    }
    const current = new Set(model.value.replace('C', ''))
    if (current.has(letter)) current.delete(letter)
    else current.add(letter)
    model.value = 'WUBRG'.split('').filter(color => current.has(color)).join('')
}
</script>

<template>
  <div class="flex flex-wrap items-center gap-1" role="group" :aria-label="t('cards.identity')">
    <UButton v-for="letter in OPTIONS" :key="letter" size="sm" square
             :color="model.includes(letter) ? 'primary' : 'neutral'"
             :variant="model.includes(letter) ? 'solid' : 'outline'"
             :aria-pressed="model.includes(letter)" :title="t(`colors.${letter}`)" @click="toggle(letter)">
      <img :src="`https://svgs.scryfall.io/card-symbols/${letter}.svg`" :alt="t(`colors.${letter}`)" class="size-5"/>
    </UButton>
  </div>
</template>
