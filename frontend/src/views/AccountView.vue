<script setup lang="ts">
import {ref} from 'vue'
import {changePassword} from '../api/users'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'
import {useSession} from '../session'

const {user} = useSession()
const toast = useToast()

const current = ref('')
const next = ref('')
const repeated = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
    error.value = ''
    if (next.value !== repeated.value) {
        error.value = t('account.mismatch')
        return
    }
    busy.value = true
    try {
        await changePassword(current.value, next.value)
        current.value = next.value = repeated.value = ''
        toast.add({title: t('account.changed'), color: 'success'})
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}
</script>

<template>
  <div class="flex max-w-md flex-col gap-6">
    <div class="flex flex-col gap-1">
      <h1 class="headline m-0 text-3xl">{{ t('account.title') }}</h1>
      <p v-if="user" class="m-0 text-muted">
        {{ t('account.signedInAs', {username: user.username, role: t(`roles.${user.role}`)}) }}
      </p>
    </div>
    <form class="flex flex-col gap-3" @submit.prevent="submit">
      <h2 class="eyebrow m-0">{{ t('account.changePassword') }}</h2>
      <UFormField :label="t('account.currentPassword')">
        <UInput v-model="current" type="password" class="w-full" autocomplete="current-password" required/>
      </UFormField>
      <UFormField :label="t('account.newPassword')" :hint="t('account.passwordHint')">
        <UInput v-model="next" type="password" class="w-full" autocomplete="new-password" required/>
      </UFormField>
      <UFormField :label="t('account.repeatPassword')">
        <UInput v-model="repeated" type="password" class="w-full" autocomplete="new-password" required/>
      </UFormField>
      <UAlert v-if="error" color="error" variant="subtle" :title="error"/>
      <UButton type="submit" :loading="busy" :label="t('common.save')" class="self-start"/>
    </form>
  </div>
</template>
