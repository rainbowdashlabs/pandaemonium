<script setup lang="ts">
import {computed, onBeforeUnmount, onMounted, ref} from 'vue'
import {useRoute} from 'vue-router'
import {drawOverlay, phoneOutlines} from '../components/scan/overlay'
import {type PhoneMessage, phoneUrl} from '../components/scan/scanSocket'
import {useCameraScan} from '../composables/cameraScan'
import {LiveSender} from '../composables/livePicture'
import {t} from '../i18n'
import {errorMessage} from '../i18n/errors'
import {ApiError} from '../api/client'

/**
 * The paired phone: films for the page it was paired with, without signing in. It shows the
 * camera with the slots, buzzes for each card counted (twice for one to review) and nothing of
 * the collection; the page shows the rest, with the camera live (see `LiveSender`).
 */
const route = useRoute()
const token = computed(() => String(route.params.token))
const video = ref<HTMLVideoElement | null>(null)
const overlay = ref<HTMLCanvasElement | null>(null)
const user = ref<string | null>(null)
const ended = ref(false)
const counted = ref(0)
const reviewed = ref(0)
const error = ref('')

const iceServers = ref<RTCIceServer[]>([])
const camera = useCameraScan(video, {
    url: () => phoneUrl(window.location, token.value),
    answered: message => handle(message as PhoneMessage),
})
const live = new LiveSender(() => iceServers.value, () => camera.currentStream(),
    signal => camera.send(JSON.stringify(signal)))

function handle(message: PhoneMessage) {
    if (message.type === 'paired') {
        user.value = message.user
        iceServers.value = message.ice_servers
        return
    }
    if (message.type === 'rtc') {
        void live.handle(message).catch(() => undefined)
        return
    }
    if (message.type === 'closed') {
        ended.value = true
        live.close()
        camera.stop()
        return
    }
    if (message.type === 'error') {
        error.value = errorMessage(new ApiError(400, message.detail))
        return
    }
    error.value = ''
    const onSheet = message.template !== null
    if (overlay.value && video.value) {
        drawOverlay(overlay.value, video.value, phoneOutlines(message.slots, onSheet), message.width, message.height, !onSheet)
    }
    counted.value += message.added
    reviewed.value += message.reviews
    if (message.added) navigator.vibrate?.(80)
    else if (message.reviews) navigator.vibrate?.([60, 60, 60])
}

/** Says goodbye when the phone page really closes (not when it only goes to the background), which ends the pairing. */
function leave(event: PageTransitionEvent) {
    if (event.persisted) return
    camera.send(JSON.stringify({type: 'leave'}))
}

onMounted(() => window.addEventListener('pagehide', leave))
onBeforeUnmount(() => window.removeEventListener('pagehide', leave))

async function start() {
    ended.value = false
    await camera.start()
}
</script>

<template>
  <div class="flex flex-col gap-3">
    <h1 class="headline m-0 text-2xl">{{ t('phone.title') }}</h1>
    <p class="m-0 text-sm text-muted">
      {{ user ? t('phone.pairedWith', {user}) : t('phone.intro') }}
    </p>
    <UAlert v-if="ended" color="warning" variant="subtle" :title="t('phone.ended')"/>
    <UAlert v-else-if="camera.status.value === 'closed'" color="warning" variant="subtle" :title="t('phone.refused')"/>
    <UAlert v-else-if="camera.status.value === 'reconnecting'" color="info" variant="subtle" :title="t('phone.reconnecting')"/>
    <UAlert v-if="camera.status.value === 'denied'" color="warning" variant="subtle" :title="t('scan.denied')"/>
    <UAlert v-if="camera.status.value === 'unavailable'" color="warning" variant="subtle" :title="t('scan.unavailable')"/>
    <UAlert v-if="error" color="error" variant="subtle" :title="error"/>

    <div class="flex flex-wrap items-center gap-2">
      <UButton v-if="!camera.running.value" icon="i-lucide-camera" :loading="camera.status.value === 'starting'"
               :label="t('scan.start')" :disabled="ended" @click="start"/>
      <UButton v-else icon="i-lucide-square" color="neutral" variant="outline" :label="t('scan.stop')" @click="camera.stop()"/>
      <UButton v-if="camera.torchAvailable.value" :icon="camera.torch.value ? 'i-lucide-flashlight' : 'i-lucide-flashlight-off'"
               color="neutral" variant="ghost" :aria-label="t('scan.torch')" :aria-pressed="camera.torch.value"
               @click="camera.setTorch(!camera.torch.value)"/>
      <span class="text-sm" aria-live="polite">{{ t('phone.counts', {counted, reviewed}) }}</span>
    </div>

    <div class="relative self-start overflow-hidden rounded-md bg-black">
      <video ref="video" class="block w-full object-contain" :class="{'aspect-[3/4]': !camera.running.value}" muted playsinline/>
      <canvas ref="overlay" class="pointer-events-none absolute inset-0 h-full w-full"/>
    </div>
    <p class="m-0 text-xs text-muted">{{ t('phone.reconnectHint') }}</p>
  </div>
</template>
