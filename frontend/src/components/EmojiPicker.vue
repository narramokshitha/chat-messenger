<script setup>
import { onBeforeUnmount, onMounted, ref } from 'vue'
import 'emoji-picker-element'
import emojiDataUrl from 'emoji-picker-element-data/en/emojibase/data.json?url'

const emit = defineEmits(['select'])
const picker = ref(null)

function handleEmojiClick(event) {
  emit('select', event.detail.unicode)
}

onMounted(() => {
  picker.value?.addEventListener('emoji-click', handleEmojiClick)
})

onBeforeUnmount(() => {
  picker.value?.removeEventListener('emoji-click', handleEmojiClick)
})
</script>

<template>
  <emoji-picker ref="picker" :data-source="emojiDataUrl"></emoji-picker>
</template>
