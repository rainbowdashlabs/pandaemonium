<script setup lang="ts">
import {useConfirm} from '@emberbox/ui'
import {ref} from 'vue'
import {createLocation, deleteLocation, type Location, renameLocation} from '../../api/collection'
import {t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'

/** Lists the user's locations to add, rename and delete them. */
defineProps<{ locations: Location[] }>()
const open = defineModel<boolean>('open', {default: false})
const emit = defineEmits<{ changed: [] }>()
const toast = useToast()
const confirm = useConfirm()

const newName = ref('')
const editing = ref<number | null>(null)
const editName = ref('')

async function guarded(action: () => Promise<unknown>) {
    try {
        await action()
        emit('changed')
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function add() {
    if (!newName.value.trim()) return
    await guarded(async () => {
        await createLocation(newName.value)
        newName.value = ''
    })
}

function startEdit(location: Location) {
    editing.value = location.id
    editName.value = location.name
}

async function saveEdit(location: Location) {
    await guarded(async () => {
        await renameLocation(location.id, editName.value)
        editing.value = null
    })
}

async function remove(location: Location) {
    const confirmed = await confirm(t('locations.deleteQuestion', {name: location.name}), {
        description: t('locations.deleteDescription', {count: location.cards}, location.cards),
        confirmLabel: t('locations.delete'),
        danger: true,
    })
    if (confirmed) await guarded(() => deleteLocation(location.id))
}
</script>

<template>
  <UModal v-model:open="open" :title="t('locations.title')">
    <template #body>
      <div class="flex flex-col gap-3">
        <form class="flex gap-2" @submit.prevent="add">
          <UInput v-model="newName" :placeholder="t('locations.placeholder')" class="grow" maxlength="80"/>
          <UButton type="submit" icon="i-lucide-plus" :label="t('locations.add')"/>
        </form>
        <p v-if="!locations.length" class="m-0 text-sm text-muted">{{ t('locations.empty') }}</p>
        <ul class="m-0 flex list-none flex-col divide-y divide-default p-0">
          <li v-for="location in locations" :key="location.id" class="flex items-center gap-2 py-2">
            <template v-if="editing === location.id">
              <UInput v-model="editName" class="grow" maxlength="80" @keydown.enter.prevent="saveEdit(location)"/>
              <UButton icon="i-lucide-check" color="neutral" variant="ghost" :aria-label="t('common.save')"
                       @click="saveEdit(location)"/>
              <UButton icon="i-lucide-x" color="neutral" variant="ghost" :aria-label="t('common.cancel')"
                       @click="editing = null"/>
            </template>
            <template v-else>
              <span class="grow">{{ location.name }}</span>
              <span class="text-sm text-muted">{{ t('locations.cards', {count: location.cards}, location.cards) }}</span>
              <UButton icon="i-lucide-pencil" color="neutral" variant="ghost" :aria-label="t('locations.rename')"
                       @click="startEdit(location)"/>
              <UButton icon="i-lucide-trash-2" color="error" variant="ghost" :aria-label="t('locations.delete')"
                       @click="remove(location)"/>
            </template>
          </li>
        </ul>
      </div>
    </template>
  </UModal>
</template>
