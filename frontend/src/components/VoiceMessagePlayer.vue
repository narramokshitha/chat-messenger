<script setup>
import { computed, onBeforeUnmount, ref } from 'vue'

let activeAudioElement = null

defineProps({
  src: { type: String, required: true },
  label: { type: String, required: true },
})

const audioElement = ref(null)
const isPlaying = ref(false)
const currentTime = ref(0)
const duration = ref(0)
const playbackError = ref(false)
const progress = computed(() => duration.value ? (currentTime.value / duration.value) * 100 : 0)

function formatTime(seconds) {
  const safeSeconds = Number.isFinite(seconds) ? Math.floor(seconds) : 0
  return `${Math.floor(safeSeconds / 60)}:${String(safeSeconds % 60).padStart(2, '0')}`
}

function updateDuration() {
  const audio = audioElement.value
  if (audio && Number.isFinite(audio.duration)) duration.value = audio.duration
}

function handleAudioPlay() {
  const audio = audioElement.value
  if (!audio) return

  if (activeAudioElement && activeAudioElement !== audio) activeAudioElement.pause()
  activeAudioElement = audio
  isPlaying.value = true
}

function handleAudioPause() {
  isPlaying.value = false
  if (activeAudioElement === audioElement.value) activeAudioElement = null
}

function handleAudioError() {
  playbackError.value = true
  handleAudioPause()
}

async function togglePlayback() {
  const audio = audioElement.value
  if (!audio) return

  playbackError.value = false
  if (isPlaying.value) {
    audio.pause()
    return
  }

  if (audio.ended) audio.currentTime = 0
  try {
    await audio.play()
  } catch {
    playbackError.value = true
  }
}

function seekAudio(event) {
  const audio = audioElement.value
  if (audio && Number.isFinite(audio.duration)) audio.currentTime = Number(event.target.value)
}

onBeforeUnmount(() => {
  const audio = audioElement.value
  audio?.pause()
  if (activeAudioElement === audio) activeAudioElement = null
})
</script>

<template>
  <div class="voice-message-player" :class="{ 'is-playing': isPlaying, 'has-error': playbackError }">
    <audio
      ref="audioElement"
      preload="metadata"
      crossorigin="use-credentials"
      :src="src"
      @play="handleAudioPlay"
      @pause="handleAudioPause"
      @timeupdate="currentTime = $event.target.currentTime"
      @loadedmetadata="updateDuration"
      @durationchange="updateDuration"
      @ended="handleAudioPause"
      @error="handleAudioError"
    ></audio>
    <button
      type="button"
      class="voice-play-button"
      :aria-label="`${isPlaying ? 'Pause' : 'Play'} ${label}`"
      @click="togglePlayback"
    >
      <svg v-if="isPlaying" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="6" y="5" width="4" height="14" rx="1"></rect>
        <rect x="14" y="5" width="4" height="14" rx="1"></rect>
      </svg>
      <svg v-else viewBox="0 0 24 24" aria-hidden="true">
        <path d="M8 5.8c0-.8.9-1.3 1.6-.9l9.1 6.1a1.2 1.2 0 0 1 0 2L9.6 19c-.7.4-1.6-.1-1.6-.9V5.8Z"></path>
      </svg>
    </button>
    <input
      class="voice-seek"
      type="range"
      min="0"
      :max="duration || 0"
      :value="currentTime"
      :style="{ '--audio-progress': `${progress}%` }"
      :aria-label="`Seek ${label}`"
      :disabled="!duration || playbackError"
      @input="seekAudio"
    />
    <span v-if="playbackError" class="voice-time" role="status">Unavailable</span>
    <span v-else class="voice-time" aria-live="off">{{ formatTime(currentTime) }} / {{ formatTime(duration) }}</span>
  </div>
</template>
