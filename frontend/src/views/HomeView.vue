<script setup lang="ts">
import {t} from '../i18n'
</script>

<template>
  <section class="flex max-w-3xl flex-col gap-3 py-4">
    <h1 class="headline m-0 text-3xl">{{ t('home.title') }}</h1>
    <p class="m-0 text-lg text-muted">{{ t('home.text') }}</p>
    <div class="flex flex-wrap gap-2">
      <UButton to="/scannen" icon="i-lucide-camera" :label="t('nav.scan')"/>
      <UButton to="/sammlung" color="neutral" variant="outline" icon="i-lucide-library" :label="t('nav.collection')"/>
      <UButton to="/decks" color="neutral" variant="outline" icon="i-lucide-layers" :label="t('nav.decks')"/>
      <UButton to="/karten" color="neutral" variant="outline" icon="i-lucide-search" :label="t('nav.cards')"/>
    </div>
  </section>
</template>
