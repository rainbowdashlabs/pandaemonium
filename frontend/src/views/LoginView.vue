<script setup lang="ts">
import {ref} from 'vue'
import {useRoute, useRouter} from 'vue-router'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'
import {useSession} from '../session'

const session = useSession()
const route = useRoute()
const router = useRouter()

const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)

/** Only paths inside the app are followed after signing in, never another site. */
function target(): string {
    const wanted = route.query.weiter
    return typeof wanted === 'string' && wanted.startsWith('/') && !wanted.startsWith('//') ? wanted : '/'
}

async function submit() {
    busy.value = true
    error.value = ''
    try {
        await session.login(username.value, password.value)
        await router.replace(target())
    } catch (failure) {
        error.value = errorMessage(failure)
        password.value = ''
    } finally {
        busy.value = false
    }
}
</script>

<template>
  <div class="mx-auto flex max-w-sm flex-col gap-4 py-8">
    <h1 class="headline m-0 text-3xl">{{ t('login.title') }}</h1>
    <form class="flex flex-col gap-3" @submit.prevent="submit">
      <UFormField :label="t('common.username')">
        <UInput v-model="username" class="w-full" autocomplete="username" autofocus required/>
      </UFormField>
      <UFormField :label="t('common.password')">
        <UInput v-model="password" type="password" class="w-full" autocomplete="current-password" required/>
      </UFormField>
      <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
      <UButton type="submit" :loading="busy" :label="t('login.submit')" block/>
    </form>
    <p class="m-0 text-sm text-muted">{{ t('login.hint') }}</p>
  </div>
</template>
