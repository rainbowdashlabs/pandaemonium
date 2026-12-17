<script setup lang="ts">
import {onBeforeUnmount, onMounted, ref} from 'vue'
import {fetchSheets, printDocument, type Sheet} from '../api/templates'
import TemplateSheet from '../components/scan/TemplateSheet.vue'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const sheets = ref<Sheet[]>([])
const error = ref('')
const sheetElements = ref<Record<string, HTMLElement | null>>({})

onBeforeUnmount(() => {
    clearTimeout(removal)
    printFrame?.remove()
})

onMounted(async () => {
    try {
        sheets.value = await fetchSheets()
    } catch (failure) {
        error.value = errorMessage(failure)
    }
})

let printFrame: HTMLIFrameElement | null = null
let removal: ReturnType<typeof setTimeout> | undefined

/**
 * Prints one sheet through a hidden frame holding only the sheet, so the page around it stays off
 * the paper. The frame stays until the browser reports the print done (`afterprint`, ignored in
 * the first second, since iOS Safari fires it before the print sheet has the page); browsers
 * whose print call returns at once keep it until the next print or ten minutes at most.
 */
function print(sheet: Sheet) {
    const svg = sheetElements.value[sheet.name]?.querySelector('svg')
    if (!svg) return
    printFrame?.remove()
    clearTimeout(removal)
    const frame = document.createElement('iframe')
    printFrame = frame
    frame.style.position = 'fixed'
    frame.style.width = '0'
    frame.style.height = '0'
    frame.style.border = '0'
    frame.srcdoc = printDocument(svg.outerHTML, sheet.width > sheet.height)
    frame.onload = () => {
        const printedAt = Date.now()
        frame.contentWindow?.addEventListener('afterprint', () => {
            if (Date.now() - printedAt > 1000) frame.remove()
        })
        frame.contentWindow?.focus()
        frame.contentWindow?.print()
        removal = setTimeout(() => frame.remove(), 600_000)
    }
    document.body.appendChild(frame)
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-col gap-1">
      <h1 class="headline m-0 text-3xl">{{ t('templates.title') }}</h1>
      <p class="m-0 max-w-3xl text-muted">{{ t('templates.intro') }}</p>
    </div>
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
    <UAlert color="info" variant="subtle" icon="i-lucide-printer" :title="t('templates.scaleTitle')"
            :description="t('templates.scaleText')"/>
    <div class="grid gap-4 lg:grid-cols-2">
      <UCard v-for="sheet in sheets" :key="sheet.name">
        <div class="flex flex-col gap-3">
          <div class="flex items-center justify-between gap-2">
            <div class="flex flex-col">
              <h2 class="headline m-0 text-xl">{{ t(`templates.${sheet.name}.title`) }}</h2>
              <p class="m-0 text-sm text-muted">{{ t(`templates.${sheet.name}.text`) }}</p>
            </div>
            <UButton icon="i-lucide-printer" :label="t('templates.print')" @click="print(sheet)"/>
          </div>
          <div :ref="element => { sheetElements[sheet.name] = element as HTMLElement | null }"
               class="overflow-hidden rounded-sm border border-default [&>svg]:h-auto [&>svg]:w-full">
            <TemplateSheet :sheet="sheet"/>
          </div>
        </div>
      </UCard>
    </div>
  </div>
</template>
