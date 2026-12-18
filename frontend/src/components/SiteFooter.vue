<script setup lang="ts">
import {buildInfo, formatBuiltAt} from '@emberbox/ui'
import {onMounted, ref} from 'vue'
import {t} from '../i18n'

/** Where the source code of Pandaemonium lives; the footer also carries the attribution Scryfall and the Fan Content Policy ask for. */
const SOURCE = 'https://github.com/rainbowdashlabs/pandaemonium'
const year = new Date(buildInfo.builtAt).getUTCFullYear() || new Date().getUTCFullYear()
const builtAt = ref('')
onMounted(() => {
  builtAt.value = formatBuiltAt()
})
</script>

<template>
  <footer class="mt-auto border-t border-default">
    <div class="mx-auto flex w-full max-w-[1560px] flex-col items-center gap-2 px-4 py-5 text-center text-[13px] text-muted md:px-6">
      <p class="m-0">
        <ULink to="https://scryfall.com" target="_blank" rel="noreferrer noopener" class="text-default hover:underline">
          {{ t('footer.cardData') }}
        </ULink>
      </p>
      <p class="m-0 max-w-3xl">{{ t('footer.fanContent') }}</p>
      <p class="m-0 flex flex-wrap items-center justify-center gap-x-3 gap-y-1">
        <ULink :to="SOURCE" target="_blank" rel="noreferrer noopener" class="flex items-center gap-1.5 text-default hover:underline">
          <UIcon name="i-lucide-github" aria-hidden="true"/>
          {{ t('footer.source') }}
        </ULink>
        <span aria-hidden="true">·</span>
        <span>© {{ year }} RainbowDashLabs and Contributor · AGPL-3.0</span>
        <template v-if="builtAt">
          <span aria-hidden="true">·</span>
          <span>{{ buildInfo.commit }} · {{ builtAt }}</span>
        </template>
      </p>
    </div>
  </footer>
</template>
