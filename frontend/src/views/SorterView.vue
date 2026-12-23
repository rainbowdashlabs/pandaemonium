<script setup lang="ts">
import {computed, onBeforeUnmount, ref} from 'vue'
import {
    BINS, binPlace, type Calibration, commandSorter, JOG_LIMIT_MM, pairSorter, removeSorter, renameSorter, type Sorter, type SorterCommand, type SorterPairing,
} from '../api/sorter'
import {useSorterWatch} from '../composables/sorterWatch'
import {t} from '../i18n'
import {codeText} from '../components/sorter/codes'
import {errorMessage} from '../i18n/errors'
import {sorterName} from '../components/sorter/sorterName'

const toast = useToast()
const {sorters, lost} = useSorterWatch(code => toast.add({title: codeText(code), color: 'warning'}))
const pairing = ref<SorterPairing | null>(null)
const names = ref<Record<number, string>>({})
const busy = ref<string | null>(null)
const jogAxis = ref<'feed' | 'field' | 'sled'>('sled')
const jogMm = ref(5)
const calibrations = ref<Record<number, Calibration>>({})
const axisItems = computed(() => (['feed', 'field', 'sled'] as const).map(axis => ({label: t(`sorter.axes.${axis}`), value: axis})))
const pairingUntil = computed(() => pairing.value ? new Date(pairing.value.expires_at).toLocaleTimeString() : '')
let pairingTimer: ReturnType<typeof setTimeout> | undefined

/** Starts pairing a sorter: shows a code for its setup page until it expires. */
async function pair() {
    try {
        pairing.value = await pairSorter()
        clearTimeout(pairingTimer)
        pairingTimer = setTimeout(() => { pairing.value = null }, new Date(pairing.value.expires_at).getTime() - Date.now())
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function rename(sorter: Sorter) {
    const name = (names.value[sorter.id] ?? '').trim()
    if (!name) return
    try {
        await renameSorter(sorter.id, name)
        delete names.value[sorter.id]
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

async function remove(sorter: Sorter) {
    if (!window.confirm(t('sorter.removeConfirm'))) return
    try {
        await removeSorter(sorter.id)
        toast.add({title: t('sorter.removed'), color: 'success'})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** Sends one test or setup command and shows that it is done; a `status` answer fills the calibration form. */
async function send(sorter: Sorter, command: SorterCommand, key: string) {
    busy.value = `${sorter.id}:${key}`
    try {
        const answer = await commandSorter(sorter.id, command)
        if (answer.calibration) calibrations.value = {...calibrations.value, [sorter.id]: {...answer.calibration}}
        toast.add({title: command.type === 'calibrate' ? t('sorter.saved') : t('sorter.done'), color: 'success'})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        busy.value = null
    }
}

function calibrate(sorter: Sorter) {
    const calibration = calibrations.value[sorter.id]
    if (calibration) void send(sorter, {type: 'calibrate', ...calibration}, 'calibrate')
}

onBeforeUnmount(() => clearTimeout(pairingTimer))
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-wrap items-end justify-between gap-3">
      <div class="flex flex-col">
        <h1 class="headline m-0 text-3xl">{{ t('sorter.title') }}</h1>
        <p class="m-0 max-w-2xl text-sm text-muted">{{ t('sorter.intro') }}</p>
      </div>
      <div class="flex flex-wrap gap-2">
        <UButton icon="i-lucide-link" :label="t('sorter.pair')" @click="pair"/>
        <UButton to="/sortierer/plaene" icon="i-lucide-layout-grid" color="neutral" variant="outline" :label="t('sorter.plans')"/>
      </div>
    </div>

    <UCard v-if="pairing">
      <div class="flex flex-col gap-2">
        <h2 class="eyebrow m-0">{{ t('sorter.pairTitle') }}</h2>
        <p class="m-0 font-mono text-3xl tracking-[0.3em]">{{ pairing.code }}</p>
        <p class="m-0 text-sm text-muted">{{ t('sorter.pairIntro', {time: pairingUntil}) }}</p>
      </div>
    </UCard>

    <UAlert v-if="lost" color="warning" variant="subtle" :title="t('sorter.lost')"/>
    <p v-if="!sorters.length" class="m-0 text-sm text-muted">{{ t('sorter.none') }}</p>

    <UCard v-for="(sorter, index) in sorters" :key="sorter.id">
      <div class="flex flex-col gap-4">
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex flex-col">
            <h2 class="m-0 text-xl font-semibold">{{ sorterName(sorter, index) }}</h2>
            <p class="m-0 text-sm text-muted">
              <UBadge :color="sorter.online ? 'success' : 'neutral'" variant="subtle"
                      :label="sorter.online ? t('sorter.online') : t('sorter.offline')"/>
              <template v-if="sorter.homed"> · {{ t('sorter.homed') }}</template>
              <template v-if="sorter.firmware"> · {{ t('sorter.firmware', {version: sorter.firmware}) }}</template>
              <template v-if="sorter.last_seen_at"> · {{ t('sorter.lastSeen', {time: new Date(sorter.last_seen_at).toLocaleString()}) }}</template>
            </p>
          </div>
          <div class="flex flex-wrap items-end gap-2">
            <UFormField :label="t('sorter.name')">
              <UInput v-model="names[sorter.id]" :placeholder="sorterName(sorter, index)" @keydown.enter="rename(sorter)"/>
            </UFormField>
            <UButton color="neutral" variant="outline" :label="t('sorter.rename')" @click="rename(sorter)"/>
            <UButton color="error" variant="ghost" icon="i-lucide-trash-2" :label="t('sorter.remove')" @click="remove(sorter)"/>
          </div>
        </div>

        <template v-if="sorter.online">
          <section class="flex flex-col gap-2">
            <h3 class="eyebrow m-0">{{ t('sorter.test') }}</h3>
            <div class="flex flex-wrap gap-2">
              <UButton size="sm" :loading="busy === `${sorter.id}:home`" :label="t('sorter.home')"
                       @click="send(sorter, {type: 'home'}, 'home')"/>
              <UButton size="sm" :loading="busy === `${sorter.id}:feed`" :label="t('sorter.feed')"
                       @click="send(sorter, {type: 'feed'}, 'feed')"/>
              <UButton size="sm" color="neutral" variant="outline" :label="t('sorter.tiltBack')"
                       @click="send(sorter, {type: 'tilt', row: 0}, 'tilt')"/>
              <UButton size="sm" color="neutral" variant="outline" :label="t('sorter.tiltFront')"
                       @click="send(sorter, {type: 'tilt', row: 1}, 'tilt')"/>
            </div>
            <div class="grid w-fit grid-cols-3 gap-2">
              <UButton v-for="bin in BINS" :key="bin" size="sm" color="neutral" variant="soft" :label="t('sorter.bin', {number: bin})"
                       @click="send(sorter, {type: 'route', ...binPlace(bin - 1)}, 'route')"/>
            </div>
            <div class="flex flex-wrap items-end gap-2">
              <UFormField :label="t('sorter.axis')"><USelect v-model="jogAxis" :items="axisItems" class="w-40"/></UFormField>
              <UFormField :label="t('sorter.millimetres')"><UInputNumber v-model="jogMm" :step="0.5" :min="-JOG_LIMIT_MM" :max="JOG_LIMIT_MM" class="w-32"/></UFormField>
              <UButton size="sm" color="neutral" variant="outline" :label="t('sorter.jog')"
                       :disabled="jogMm === null || jogMm === undefined" @click="send(sorter, {type: 'jog', axis: jogAxis, mm: jogMm}, 'jog')"/>
            </div>
            <div class="flex flex-wrap gap-2">
              <UButton size="sm" color="neutral" variant="ghost" icon="i-lucide-lamp" :label="`${t('sorter.light')}: ${t('sorter.on')}`"
                       @click="send(sorter, {type: 'light', on: true}, 'light')"/>
              <UButton size="sm" color="neutral" variant="ghost" :label="`${t('sorter.light')}: ${t('sorter.off')}`"
                       @click="send(sorter, {type: 'light', on: false}, 'light')"/>
              <UButton size="sm" color="neutral" variant="ghost" icon="i-lucide-sparkles" :label="`${t('sorter.gloss')}: ${t('sorter.on')}`"
                       @click="send(sorter, {type: 'gloss', on: true}, 'gloss')"/>
              <UButton size="sm" color="neutral" variant="ghost" :label="`${t('sorter.gloss')}: ${t('sorter.off')}`"
                       @click="send(sorter, {type: 'gloss', on: false}, 'gloss')"/>
            </div>
          </section>

          <section class="flex flex-col gap-2">
            <h3 class="eyebrow m-0">{{ t('sorter.calibration') }}</h3>
            <p class="m-0 text-sm text-muted">{{ t('sorter.calibrationIntro') }}</p>
            <div v-if="calibrations[sorter.id]" class="flex flex-wrap items-end gap-2">
              <UFormField :label="t('sorter.feedStroke')"><UInputNumber v-model="calibrations[sorter.id]!.feedStroke" :step="0.1" class="w-32"/></UFormField>
              <UFormField :label="t('sorter.feedHandover')"><UInputNumber v-model="calibrations[sorter.id]!.feedHandover" :step="0.1" class="w-32"/></UFormField>
              <UFormField :label="t('sorter.tiltAngle')"><UInputNumber v-model="calibrations[sorter.id]!.tiltAngle" :step="1" class="w-32"/></UFormField>
              <UFormField :label="t('sorter.tiltCentre')"><UInputNumber v-model="calibrations[sorter.id]!.tiltCentre" :step="1" class="w-32"/></UFormField>
              <UFormField v-for="(_, column) in calibrations[sorter.id]!.columns" :key="column" :label="t('sorter.column', {number: column + 1})">
                <UInputNumber v-model="calibrations[sorter.id]!.columns[column]" :step="0.1" class="w-32"/>
              </UFormField>
            </div>
            <div class="flex flex-wrap gap-2">
              <UButton size="sm" color="neutral" variant="outline" :label="t('sorter.readCalibration')"
                       @click="send(sorter, {type: 'status'}, 'status')"/>
              <UButton v-if="calibrations[sorter.id]" size="sm" :loading="busy === `${sorter.id}:calibrate`"
                       :label="t('sorter.saveCalibration')" @click="calibrate(sorter)"/>
            </div>
          </section>
        </template>
      </div>
    </UCard>
  </div>
</template>
