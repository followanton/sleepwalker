<template>
  <span>{{ formattedValue }}</span>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'

const props = withDefaults(defineProps<{
  value: number | null | undefined
  duration?: number
  replayKey?: string | number | boolean
}>(), {
  duration: 520,
})

const displayValue = ref(0)
let frameId: number | null = null

const formattedValue = computed(() => Math.round(displayValue.value).toLocaleString())

function easeOutCubic(t: number) {
  return 1 - Math.pow(1 - t, 3)
}

function animateFromTo(fromValue: number, nextValue: number) {
  if (frameId != null) cancelAnimationFrame(frameId)

  const from = Number.isFinite(fromValue) ? fromValue : 0
  const to = Number.isFinite(nextValue) ? nextValue : 0
  const startedAt = performance.now()
  const duration = Math.max(0, props.duration)

  if (duration === 0 || from === to) {
    displayValue.value = to
    return
  }

  const tick = (now: number) => {
    const progress = Math.min(1, (now - startedAt) / duration)
    displayValue.value = from + (to - from) * easeOutCubic(progress)
    if (progress < 1) frameId = requestAnimationFrame(tick)
  }

  frameId = requestAnimationFrame(tick)
}

function animateTo(nextValue: number) {
  animateFromTo(displayValue.value, nextValue)
}

watch(() => props.value, value => animateTo(Number(value ?? 0)), { immediate: true })
watch(() => props.replayKey, () => animateFromTo(0, Number(props.value ?? 0)))

onBeforeUnmount(() => {
  if (frameId != null) cancelAnimationFrame(frameId)
})
</script>