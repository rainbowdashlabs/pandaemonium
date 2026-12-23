<script setup lang="ts">
import {computed, onMounted, ref} from 'vue'
import {fetchLocations, type Location} from '../api/collection'
import {fetchDeckChecks} from '../api/deckChecks'
import {type DeckSummary, fetchDecks} from '../api/decks'
import {
    createPlan, deletePlan, emptyBins, fetchPlans, newCondition, type PlanBin, REST_BIN, REVIEW_BIN, savePlan, type SortPlan,
} from '../api/sorter'
import LocationSelect from '../components/collection/LocationSelect.vue'
import ConditionEditor, {type RunningCheck} from '../components/sorter/ConditionEditor.vue'
import {conditionProblem, type KnownIds, planValid} from '../components/sorter/planCheck'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'

const toast = useToast()
const plans = ref<SortPlan[]>([])
const selected = ref<number | null>(null)
const name = ref('')
const bins = ref<PlanBin[]>(emptyBins())
const locations = ref<Location[]>([])
const decks = ref<DeckSummary[]>([])
const checks = ref<RunningCheck[]>([])
const saving = ref(false)
const known = computed<KnownIds>(() => ({
    locations: new Set(locations.value.map(location => location.id)),
    decks: new Set(decks.value.map(deck => deck.id)),
    checks: new Set(checks.value.map(check => check.id)),
}))
const valid = computed(() => planValid(name.value, bins.value, known.value))
const planItems = computed(() => plans.value.map(plan => ({label: plan.name, value: plan.id})))

/** Opens a plan in the editor, or a new empty one. */
function open(plan: SortPlan | null) {
    selected.value = plan?.id ?? null
    name.value = plan?.name ?? t('plans.defaultName')
    bins.value = plan ? structuredClone(plan.bins) : emptyBins()
}

function pick(id: number) {
    open(plans.value.find(plan => plan.id === id) ?? null)
}

function binTitle(bin: PlanBin): string {
    const number = t('plans.bin', {number: bin.bin + 1})
    if (bin.bin === REVIEW_BIN) return `${number} · ${t('plans.reviewBin')}`
    if (bin.bin === REST_BIN) return `${number} · ${t('plans.restBin')}`
    return number
}

function addRule(bin: PlanBin) {
    bin.rules.push({conditions: [newCondition('type')]})
}

function removeCondition(bin: PlanBin, rule: number, condition: number) {
    bin.rules[rule].conditions.splice(condition, 1)
    if (!bin.rules[rule].conditions.length) bin.rules.splice(rule, 1)
}

/** Saves the plan in the editor, new or changed, once it is valid (see `planValid`). */
async function save() {
    if (!valid.value) return
    saving.value = true
    try {
        const saved = selected.value === null ? await createPlan(name.value, bins.value) : await savePlan(selected.value, name.value, bins.value)
        plans.value = await fetchPlans()
        open(saved)
        toast.add({title: t('plans.saved'), color: 'success'})
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    } finally {
        saving.value = false
    }
}

async function remove() {
    if (selected.value === null || !window.confirm(t('plans.deleteConfirm'))) return
    try {
        await deletePlan(selected.value)
        plans.value = await fetchPlans()
        open(plans.value[0] ?? null)
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
}

/** The deck checks still running, which a rule can sort cards for. */
async function runningChecks(all: DeckSummary[]): Promise<RunningCheck[]> {
    const found = await Promise.all(all.map(async deck => (await fetchDeckChecks(deck.id))
        .filter(check => check.finished_at === null).map(check => ({id: check.id, deckName: deck.name}))))
    return found.flat()
}

onMounted(async () => {
    try {
        [plans.value, locations.value, decks.value] = await Promise.all([fetchPlans(), fetchLocations(), fetchDecks()])
        checks.value = await runningChecks(decks.value)
        open(plans.value[0] ?? null)
    } catch (failure) {
        toast.add({title: errorMessage(failure), color: 'error'})
    }
})
</script>

<template>
  <div class="flex flex-col gap-4">
    <div class="flex flex-col">
      <h1 class="headline m-0 text-3xl">{{ t('plans.title') }}</h1>
      <p class="m-0 max-w-3xl text-sm text-muted">{{ t('plans.intro') }}</p>
    </div>

    <div class="flex flex-wrap items-end gap-2">
      <USelect v-if="plans.length" :model-value="selected ?? undefined" :items="planItems" class="w-60"
               @update:model-value="value => pick(Number(value))"/>
      <UButton color="neutral" variant="outline" icon="i-lucide-plus" :label="t('plans.new')" @click="open(null)"/>
      <UFormField :label="t('plans.name')" :error="name.trim() ? undefined : t('plans.problems.missing')"><UInput v-model="name" class="w-60"/></UFormField>
      <UButton icon="i-lucide-save" :loading="saving" :disabled="!valid" :label="t('plans.save')" @click="save"/>
      <UButton v-if="selected !== null" color="error" variant="ghost" icon="i-lucide-trash-2" :label="t('plans.delete')" @click="remove"/>
    </div>

    <div class="grid gap-3 md:grid-cols-3">
      <UCard v-for="bin in bins" :key="bin.bin">
        <div class="flex flex-col gap-3">
          <h2 class="eyebrow m-0">{{ binTitle(bin) }}</h2>
          <UFormField :label="t('plans.label')"><UInput v-model="bin.label" class="w-full"/></UFormField>
          <UFormField :label="t('plans.location')"
                      :error="bin.location_id === null || known.locations.has(bin.location_id) ? undefined : t('plans.problems.gone')">
            <LocationSelect v-model="bin.location_id" :locations="locations"/>
          </UFormField>
          <template v-if="bin.bin !== REVIEW_BIN && bin.bin !== REST_BIN">
            <h3 class="m-0 text-sm font-semibold">{{ t('plans.rules') }}</h3>
            <p v-if="!bin.rules.length" class="m-0 text-xs text-muted">{{ t('plans.noRules') }}</p>
            <div v-for="(rule, ruleIndex) in bin.rules" :key="ruleIndex" class="flex flex-col gap-2 rounded-md border border-default p-2">
              <p v-if="ruleIndex > 0" class="m-0 text-xs uppercase text-muted">{{ t('plans.or') }}</p>
              <p class="m-0 text-xs text-muted">{{ t('plans.rule', {number: ruleIndex + 1}) }}</p>
              <ConditionEditor v-for="(_, conditionIndex) in rule.conditions" :key="conditionIndex"
                               v-model="rule.conditions[conditionIndex]" :locations="locations" :decks="decks" :checks="checks"
                               :problem="conditionProblem(rule.conditions[conditionIndex], known)"
                               @remove="removeCondition(bin, ruleIndex, conditionIndex)"/>
              <UButton size="xs" color="neutral" variant="ghost" icon="i-lucide-plus" class="self-start" :label="t('plans.addCondition')"
                       @click="rule.conditions.push(newCondition('type'))"/>
            </div>
            <UButton size="sm" color="neutral" variant="outline" icon="i-lucide-plus" class="self-start" :label="t('plans.addRule')"
                     @click="addRule(bin)"/>
          </template>
        </div>
      </UCard>
    </div>
  </div>
</template>
