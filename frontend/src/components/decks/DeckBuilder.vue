<script setup lang="ts">
import {cardsPrice, formatEuro} from '../../api/prices'
import {computed, ref} from 'vue'
import {applyProposal, groupPicks, type Pick, type Proposal, proposeCards} from '../../api/builder'
import type {Deck} from '../../api/decks'
import {i18n, t} from '../../i18n'
import {errorMessage} from '../../i18n/errors'
import ColorIdentityPicker from '../cards/ColorIdentityPicker.vue'

/**
 * The builder: proposes cards from the collection that fill the deck, grouped by why each was
 * chosen. A card left out is kept out of the next proposal; the chosen ones go into the main deck
 * on request. Commander decks take their colours from the commander, other decks from a choice here.
 */
const props = defineProps<{ deck: Deck }>()
const emit = defineEmits<{ applied: [deck: Deck], show: [oracleId: string] }>()
const toast = useToast()

const proposal = ref<Proposal | null>(null)
const exclude = ref<string[]>([])
const colors = ref('')
const buyList = ref(false)
const busy = ref(false)
const error = ref('')

const isCommander = computed(() => props.deck.format === 'commander')
const groups = computed(() => groupPicks(proposal.value?.picks ?? []))
const total = computed(() => proposal.value?.picks.reduce((sum, pick) => sum + pick.quantity, 0) ?? 0)

function tagLabel(name: string): string {
    return i18n.global.te(`tags.${name}`) ? t(`tags.${name}`) : name
}

function groupLabel(reason: string): string {
    if (reason.startsWith('role:')) return t('builder.groups.role', {role: tagLabel(reason.slice(5))})
    return t(`builder.groups.${reason}`)
}

async function propose() {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
        proposal.value = await proposeCards(props.deck.id, {
            exclude: exclude.value,
            colors: isCommander.value ? undefined : colors.value.replace('C', '').split('').filter(Boolean),
            buy_list: buyList.value,
        })
    } catch (failure) {
        error.value = errorMessage(failure)
    } finally {
        busy.value = false
    }
}

function leaveOut(pick: Pick) {
    exclude.value = [...exclude.value, pick.card.oracle_id]
    void propose()
}

async function apply() {
    if (!proposal.value || busy.value) return
    busy.value = true
    try {
        const deck = await applyProposal(props.deck.id, proposal.value.picks.map(pick => ({
            oracle_id: pick.card.oracle_id, quantity: pick.quantity,
        })))
        toast.add({title: t('builder.applied', {count: total.value}), color: 'success'})
        proposal.value = null
        emit('applied', deck)
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        busy.value = false
    }
}
</script>

<template>
  <div class="flex flex-col gap-4">
    <p class="m-0 max-w-3xl text-sm text-muted">{{ isCommander ? t('builder.introCommander') : t('builder.intro') }}</p>
    <div class="flex flex-wrap items-end gap-3">
      <UFormField v-if="!isCommander" :label="t('builder.colors')">
        <ColorIdentityPicker v-model="colors"/>
      </UFormField>
      <UCheckbox v-model="buyList" :label="t('builder.buyList')"/>
      <UButton icon="i-lucide-wand-sparkles" :loading="busy" :label="t('builder.propose')" @click="propose"/>
      <UButton v-if="exclude.length" color="neutral" variant="ghost" icon="i-lucide-rotate-ccw"
               :label="t('builder.resetExcluded', {count: exclude.length})" @click="exclude = []; propose()"/>
    </div>
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>

    <template v-if="proposal">
      <p v-if="!proposal.picks.length" class="m-0 text-muted">{{ t('builder.nothing') }}</p>
      <template v-else>
        <div class="flex flex-wrap items-center justify-between gap-3">
          <div class="flex flex-col">
            <p class="m-0 text-sm">{{ t('builder.summary', {count: total, lands: proposal.lands_target}) }}</p>
            <p v-if="proposal.mechanics.length && !deck.mechanics.length" class="m-0 text-xs text-muted">
              {{ t('builder.derived', {mechanics: proposal.mechanics.map(name => tagLabel(name)).join(', ')}) }}
            </p>
          </div>
          <UButton icon="i-lucide-check" :loading="busy" :label="t('builder.apply', {count: total})" @click="apply"/>
        </div>
        <section v-for="group in groups" :key="group.reason" class="flex flex-col gap-1">
          <h3 class="eyebrow m-0">{{ groupLabel(group.reason) }} ({{ group.picks.reduce((sum, pick) => sum + pick.quantity, 0) }})</h3>
          <ul class="m-0 flex list-none flex-col divide-y divide-default rounded-md border border-default p-0">
            <li v-for="pick in group.picks" :key="pick.card.oracle_id" class="flex items-center gap-3 px-3 py-1.5">
              <button type="button" class="flex min-w-0 grow items-center gap-3 text-left" @click="emit('show', pick.card.oracle_id)">
                <img v-if="pick.card.image_art_crop" :src="pick.card.image_art_crop" alt="" loading="lazy"
                     class="h-8 w-11 shrink-0 rounded-sm object-cover"/>
                <span class="truncate">{{ pick.quantity }}× {{ pick.card.name }}</span>
              </button>
              <UButton v-if="group.reason !== 'basic'" size="xs" color="neutral" variant="ghost" icon="i-lucide-x"
                       :aria-label="t('builder.leaveOut', {name: pick.card.name})" @click="leaveOut(pick)"/>
            </li>
          </ul>
        </section>
      </template>
      <section v-if="proposal.buy.length" class="flex flex-col gap-1">
        <h3 class="eyebrow m-0">{{ t('builder.buyTitle') }}</h3>
        <p class="m-0 text-sm text-muted">{{ t('builder.buyHint') }}</p>
        <p class="m-0 text-sm" :title="t('prices.source')">
          {{ t('builder.buyPrice', {total: formatEuro(cardsPrice(proposal.buy.map(pick => pick.card)))}) }}
        </p>
        <div class="flex flex-wrap gap-1.5">
          <UButton v-for="pick in proposal.buy" :key="pick.card.oracle_id" size="xs" color="neutral" variant="outline"
                   :label="pick.card.price_eur !== null ? `${pick.card.name} · ${formatEuro(pick.card.price_eur)}` : pick.card.name"
                   @click="emit('show', pick.card.oracle_id)"/>
        </div>
      </section>
    </template>
  </div>
</template>
