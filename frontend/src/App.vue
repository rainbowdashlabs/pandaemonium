<script setup lang="ts">
import {EmberboxApp} from '@emberbox/ui'
import {useHead} from '@unhead/vue'
import {RouterLink, RouterView, useRoute} from 'vue-router'
import SiteFooter from './components/SiteFooter.vue'
import SiteHeader from './components/SiteHeader.vue'
import {t} from './i18n'

const route = useRoute()

useHead({
  title: () => {
    const key = route.meta.titleKey as string | undefined
    return key ? `${t(key)} – ${t('app.name')}` : t('app.name')
  },
  meta: [{name: 'robots', content: 'noindex, nofollow'}],
})
</script>

<template>
  <EmberboxApp>
    <SiteHeader :name="t('app.name')" :subtitle="t('app.subtitle')">
      <template #nav>
        <RouterLink to="/" class="nav-link">{{ t('nav.home') }}</RouterLink>
      </template>
    </SiteHeader>

    <main class="mx-auto w-full max-w-[1560px] grow px-4 py-6 md:px-6">
      <RouterView/>
    </main>

    <SiteFooter/>
  </EmberboxApp>
</template>

<style scoped>
.nav-link {
  color: var(--ui-text-muted);
  font-size: 15px;
  padding-bottom: 3px;
  border-bottom: 2px solid transparent;
  transition: color 0.15s;
}

.nav-link:hover {
  color: var(--ui-text-highlighted);
}

.nav-link.router-link-exact-active {
  color: var(--ui-text-highlighted);
  font-weight: 600;
  border-bottom-color: var(--ui-signal);
}
</style>
