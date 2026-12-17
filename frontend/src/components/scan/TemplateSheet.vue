<script setup lang="ts">
import {computed} from 'vue'
import {markerCells, type Sheet} from '../../api/templates'
import {t} from '../../i18n'

/** Draws a scan sheet as SVG in real millimetres, with its texts in the user's language. */
const props = defineProps<{ sheet: Sheet }>()

const cells = computed(() => props.sheet.markers.flatMap(markerCells))
const bar = computed(() => props.sheet.scale_bar)
</script>

<template>
  <svg xmlns="http://www.w3.org/2000/svg" :width="`${sheet.width}mm`" :height="`${sheet.height}mm`"
       :viewBox="`0 0 ${sheet.width} ${sheet.height}`" font-family="Helvetica, Arial, sans-serif">
    <rect x="0" y="0" :width="sheet.width" :height="sheet.height" fill="#fff"/>
    <rect v-for="marker in sheet.markers" :key="`m${marker.id}`" :x="marker.rect.x" :y="marker.rect.y"
          :width="marker.rect.width" :height="marker.rect.height" fill="#fff"/>
    <rect v-for="(cell, index) in cells" :key="`c${index}`" :x="cell.x" :y="cell.y" :width="cell.width"
          :height="cell.height" fill="#000"/>
    <template v-for="(slot, index) in sheet.slots" :key="`s${index}`">
      <rect :x="slot.x" :y="slot.y" :width="slot.width" :height="slot.height" rx="3" fill="none" stroke="#9ca3af"
            stroke-width="0.4" stroke-dasharray="2 1.5"/>
      <text v-if="sheet.slots.length > 1" :x="slot.x + 3" :y="slot.y + slot.height - 3" font-size="3" fill="#9ca3af">
        {{ t('templates.slot', {number: index + 1}) }}
      </text>
    </template>
    <rect :x="sheet.white.x" :y="sheet.white.y" :width="sheet.white.width" :height="sheet.white.height" fill="#fff"
          stroke="#9ca3af" stroke-width="0.2"/>
    <rect :x="sheet.grey.x" :y="sheet.grey.y" :width="sheet.grey.width" :height="sheet.grey.height" fill="#808080"/>
    <rect :x="sheet.black.x" :y="sheet.black.y" :width="sheet.black.width" :height="sheet.black.height" fill="#000"/>
    <rect :x="bar.x" :y="bar.y" :width="bar.width" :height="bar.height" fill="#000"/>
    <text :x="bar.x + bar.width + 2" :y="bar.y + bar.height / 2 + 1" font-size="3">50 mm</text>
    <text :x="sheet.title_at[0]" :y="sheet.title_at[1]" :font-size="sheet.title_size" font-weight="bold" text-anchor="middle">
      {{ t(`templates.${sheet.name}.title`) }}
    </text>
    <text :x="sheet.title_at[0]" :y="sheet.title_at[1] + sheet.hint_offset" :font-size="sheet.hint_size"
          text-anchor="middle" fill="#374151">
      {{ t('templates.printHint') }}
    </text>
  </svg>
</template>
