<script setup lang="ts">
/**
 * The app's header bar: logo and name as the way home, navigation, actions, colour mode and a slot
 * for the account. Built like the Emberbox header, but without the link to the Emberbox hub.
 */
defineProps<{
  name: string
  subtitle?: string
}>()
</script>

<template>
  <header class="bg-default">
    <div class="mx-auto flex w-full max-w-[1560px] flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2 md:h-15 md:px-6">
      <ULink to="/" class="flex shrink-0 items-center gap-3 text-highlighted hover:text-highlighted">
        <img src="/favicon.svg" alt="" class="size-8 rounded-sm"/>
        <span class="flex items-baseline gap-2">
          <span class="font-condensed text-xl font-bold uppercase tracking-wide">{{ name }}</span>
          <span v-if="subtitle" class="eyebrow hidden sm:inline">{{ subtitle }}</span>
        </span>
      </ULink>
      <nav v-if="$slots.nav" class="flex grow flex-wrap gap-x-5 gap-y-1">
        <slot name="nav"/>
      </nav>
      <div class="ml-auto flex shrink-0 items-center gap-2">
        <slot name="actions"/>
        <UColorModeButton/>
        <slot name="account"/>
      </div>
    </div>
    <div class="h-[3px] bg-signal"/>
  </header>
</template>
