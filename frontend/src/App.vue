<script setup lang="ts">
import {EmberboxApp} from '@emberbox/ui'
import {useHead} from '@unhead/vue'
import {computed} from 'vue'
import {RouterLink, RouterView, useRoute, useRouter} from 'vue-router'
import SiteFooter from './components/SiteFooter.vue'
import SiteHeader from './components/SiteHeader.vue'
import {t} from './i18n'
import {useSession} from './session'

const route = useRoute()
const router = useRouter()
const session = useSession()

useHead({
  title: () => {
    const key = route.meta.titleKey as string | undefined
    return key ? `${t(key)} – ${t('app.name')}` : t('app.name')
  },
  meta: [{name: 'robots', content: 'noindex, nofollow'}],
})

const accountItems = computed(() => [[
  {label: t('nav.account'), icon: 'i-lucide-user-cog', to: '/konto'},
  ...(session.isAdmin.value ? [
    {label: t('nav.users'), icon: 'i-lucide-users', to: '/admin/nutzer'},
    {label: t('nav.cardData'), icon: 'i-lucide-database', to: '/admin/kartendaten'},
  ] : []),
], [
  {label: t('nav.logout'), icon: 'i-lucide-log-out', onSelect: logout},
]])

async function logout() {
  await session.logout()
  await router.push({name: 'Login'})
}
</script>

<template>
  <EmberboxApp>
    <SiteHeader v-if="!route.meta.bare" :name="t('app.name')" :subtitle="t('app.subtitle')">
      <template v-if="session.user.value" #nav>
        <RouterLink to="/" class="nav-link">{{ t('nav.home') }}</RouterLink>
        <RouterLink to="/sammlung" class="nav-link" :class="{'router-link-exact-active': route.name === 'Captures'}">{{ t('nav.collection') }}</RouterLink>
        <RouterLink to="/scannen" class="nav-link" :class="{'router-link-exact-active': route.name === 'Templates'}">{{ t('nav.scan') }}</RouterLink>
        <RouterLink to="/decks" class="nav-link" :class="{'router-link-exact-active': route.name === 'Deck'}">{{ t('nav.decks') }}</RouterLink>
        <RouterLink to="/karten" class="nav-link">{{ t('nav.cards') }}</RouterLink>
        <RouterLink to="/sortierer" class="nav-link" :class="{'router-link-exact-active': route.name === 'SortPlans'}">{{ t('nav.sorter') }}</RouterLink>
      </template>
      <template v-if="session.user.value" #account>
        <UDropdownMenu :items="accountItems">
          <UButton color="neutral" variant="ghost" icon="i-lucide-circle-user" :label="session.user.value.username"/>
        </UDropdownMenu>
      </template>
    </SiteHeader>

    <main class="mx-auto w-full max-w-[1560px] grow px-4 py-6 md:px-6">
      <RouterView/>
    </main>

    <SiteFooter v-if="!route.meta.bare"/>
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
