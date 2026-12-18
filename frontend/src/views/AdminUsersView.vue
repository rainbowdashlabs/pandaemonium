<script setup lang="ts">
import {useConfirm} from '@emberbox/ui'
import {onMounted, ref} from 'vue'
import {useRouter} from 'vue-router'
import {createUser, listUsers, resetPassword, type Role, updateUser, type User} from '../api/users'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'
import {useSession} from '../session'

const session = useSession()
const router = useRouter()
const toast = useToast()
const confirm = useConfirm()

const users = ref<User[]>([])
const busy = ref(false)
const loadError = ref('')

const ROLE_ITEMS = [
    {label: t('roles.user'), value: 'user'},
    {label: t('roles.admin'), value: 'admin'},
]

const creating = ref(false)
const newUser = ref({username: '', password: '', role: 'user' as Role})
const createError = ref('')

const resetting = ref<User | null>(null)
const newPassword = ref('')
const resetError = ref('')

async function refresh() {
    try {
        users.value = await listUsers()
        loadError.value = ''
    } catch (failure) {
        loadError.value = errorMessage(failure)
    }
}

onMounted(refresh)

function openCreate() {
    newUser.value = {username: '', password: '', role: 'user'}
    createError.value = ''
    creating.value = true
}

async function submitCreate() {
    if (busy.value) return
    busy.value = true
    try {
        await createUser(newUser.value.username, newUser.value.password, newUser.value.role)
        creating.value = false
        toast.add({title: t('admin.users.saved'), color: 'success'})
        await refresh()
    } catch (failure) {
        createError.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}

async function change(user: User, update: { role?: Role, active?: boolean }) {
    if (update.active === false) {
        const confirmed = await confirm(t('admin.users.deactivateQuestion', {username: user.username}), {
            description: t('admin.users.deactivateDescription'),
            confirmLabel: t('admin.users.deactivate'),
            danger: true,
        })
        if (!confirmed) return
    }
    try {
        await updateUser(user.id, update)
        toast.add({title: t('admin.users.saved'), color: 'success'})
        if (user.id === session.user.value?.id) await session.reload()
        if (!session.isAdmin.value) {
            await router.push({name: 'Home'})
            return
        }
        await refresh()
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

function openReset(user: User) {
    resetting.value = user
    newPassword.value = ''
    resetError.value = ''
}

async function submitReset() {
    if (!resetting.value || busy.value) return
    busy.value = true
    try {
        await resetPassword(resetting.value.id, newPassword.value)
        resetting.value = null
        toast.add({title: t('admin.users.passwordReset'), color: 'success'})
    } catch (failure) {
        resetError.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}

function actions(user: User) {
    return [[
        user.role === 'admin'
            ? {label: t('admin.users.makeUser'), icon: 'i-lucide-user', onSelect: () => change(user, {role: 'user'})}
            : {label: t('admin.users.makeAdmin'), icon: 'i-lucide-shield', onSelect: () => change(user, {role: 'admin'})},
        user.active
            ? {label: t('admin.users.deactivate'), icon: 'i-lucide-user-x', color: 'error' as const,
                onSelect: () => change(user, {active: false})}
            : {label: t('admin.users.activate'), icon: 'i-lucide-user-check', onSelect: () => change(user, {active: true})},
        {label: t('admin.users.resetPassword'), icon: 'i-lucide-key-round', onSelect: () => openReset(user)},
    ]]
}

function createdOn(user: User): string {
    return new Date(user.created_at).toLocaleDateString('de-DE')
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <h1 class="headline m-0 text-3xl">{{ t('admin.users.title') }}</h1>
      <UButton icon="i-lucide-user-plus" :label="t('admin.users.add')" @click="openCreate"/>
    </div>

    <UAlert v-if="loadError" color="error" variant="subtle" :title="loadError"/>

    <div class="overflow-x-auto rounded-md border border-default">
      <table class="w-full text-left text-sm">
        <thead class="bg-elevated text-muted">
          <tr>
            <th class="px-3 py-2">{{ t('common.username') }}</th>
            <th class="px-3 py-2">{{ t('common.role') }}</th>
            <th class="px-3 py-2">{{ t('admin.users.status') }}</th>
            <th class="px-3 py-2">{{ t('admin.users.created') }}</th>
            <th class="px-3 py-2"><span class="sr-only">{{ t('admin.users.actions') }}</span></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="user in users" :key="user.id" class="border-t border-default">
            <td class="px-3 py-2 font-medium">
              {{ user.username }}
              <span v-if="user.id === session.user.value?.id" class="text-muted">({{ t('admin.users.you') }})</span>
            </td>
            <td class="px-3 py-2">
              <UBadge :color="user.role === 'admin' ? 'primary' : 'neutral'" variant="subtle" :label="t(`roles.${user.role}`)"/>
            </td>
            <td class="px-3 py-2">
              <UBadge :color="user.active ? 'success' : 'neutral'" variant="subtle"
                      :label="user.active ? t('admin.users.active') : t('admin.users.inactive')"/>
            </td>
            <td class="px-3 py-2 text-muted">{{ createdOn(user) }}</td>
            <td class="px-3 py-2 text-right">
              <UDropdownMenu :items="actions(user)">
                <UButton icon="i-lucide-ellipsis" color="neutral" variant="ghost" :aria-label="t('admin.users.actions')"/>
              </UDropdownMenu>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <UModal v-model:open="creating" :title="t('admin.users.add')">
      <template #body>
        <form id="create-user" class="flex flex-col gap-3" @submit.prevent="submitCreate">
          <UFormField :label="t('common.username')">
            <UInput v-model="newUser.username" class="w-full" autocomplete="off" required/>
          </UFormField>
          <UFormField :label="t('admin.users.startPassword')" :hint="t('admin.users.startPasswordHint')">
            <UInput v-model="newUser.password" type="password" class="w-full" autocomplete="new-password" required/>
          </UFormField>
          <UFormField :label="t('common.role')">
            <USelect v-model="newUser.role" :items="ROLE_ITEMS" class="w-full"/>
          </UFormField>
          <UAlert v-if="createError" color="error" variant="subtle" :title="createError"/>
        </form>
      </template>
      <template #footer>
        <div class="flex w-full justify-end gap-2">
          <UButton color="neutral" variant="outline" :label="t('common.cancel')" @click="creating = false"/>
          <UButton type="submit" form="create-user" :loading="busy" :label="t('common.save')"/>
        </div>
      </template>
    </UModal>

    <UModal :open="resetting !== null" :title="t('admin.users.resetFor', {username: resetting?.username ?? ''})"
            @update:open="open => { if (!open) resetting = null }">
      <template #body>
        <form id="reset-password" class="flex flex-col gap-3" @submit.prevent="submitReset">
          <UFormField :label="t('account.newPassword')" :hint="t('admin.users.resetHint')">
            <UInput v-model="newPassword" type="password" class="w-full" autocomplete="new-password" required/>
          </UFormField>
          <UAlert v-if="resetError" color="error" variant="subtle" :title="resetError"/>
        </form>
      </template>
      <template #footer>
        <div class="flex w-full justify-end gap-2">
          <UButton color="neutral" variant="outline" :label="t('common.cancel')" @click="resetting = null"/>
          <UButton type="submit" form="reset-password" :loading="busy" :label="t('common.save')"/>
        </div>
      </template>
    </UModal>
  </div>
</template>
