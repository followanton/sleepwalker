<template>
  <div class="user-menu" ref="menuRef">
    <button
      :class="['user-badge', { 'is-locked': locked }]"
      @click="open = !open"
      :title="locked ? 'No credits left. An administrator can grant more.' : profile.email"
    >
      {{ initials }}
    </button>
    <Transition name="fade">
      <div v-if="open" class="user-dropdown" @click.stop>
        <div class="dropdown-header">
          <span class="user-email">{{ profile.email }}</span>
        </div>

        <div class="dropdown-row usage-row">
          <span class="row-label">Credits</span>
          <span class="row-value">{{ creditsAmountLabel }}</span>
        </div>

        <button class="dropdown-row menu-link-row" type="button" @click="handleShowUsage">
          <Gauge :size="14" />
          <span>Usage</span>
        </button>

        <div class="dropdown-divider" />

        <button class="dropdown-row logout-row" @click="$emit('logout')">
          <LogOut :size="14" />
          <span>Sign out</span>
        </button>
      </div>
    </Transition>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted } from 'vue'
import { Gauge, LogOut } from 'lucide-vue-next'
import type { DbProfile } from '@/lib/supabase'

const props = defineProps<{
  profile: DbProfile
  creditsAmountLabel: string
  locked?: boolean
}>()

const emit = defineEmits<{
  (e: 'logout'): void
  (e: 'showUsage'): void
}>()

const open = ref(false)
const menuRef = ref<HTMLElement | null>(null)

const initials = computed(() => {
  const email = props.profile.email || ''
  return email.substring(0, 2).toUpperCase()
})

// Close the menu before switching to the usage view
function handleShowUsage() {
  open.value = false
  emit('showUsage')
}

// Close on outside click
function handleClickOutside(e: MouseEvent) {
  if (menuRef.value && !menuRef.value.contains(e.target as Node)) {
    open.value = false
  }
}

onMounted(() => document.addEventListener('click', handleClickOutside))
onUnmounted(() => document.removeEventListener('click', handleClickOutside))
</script>

<style scoped>
.user-menu { position: relative; }
.user-badge { width: 32px; height: 32px; border-radius: 50%; background: #22c55e; color: white; font-size: 12px; font-weight: 600; border: none; cursor: pointer; display: flex; align-items: center; justify-content: center; position: relative; }
/* Locked-state pulse draws the eye to the avatar so the user opens the menu
   and sees the credit balance. */
.user-badge.is-locked {
  background: #ef4444;
  animation: user-badge-pulse 2s ease-in-out infinite;
}
@keyframes user-badge-pulse {
  0%, 100% { box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.55); }
  50%      { box-shadow: 0 0 0 8px rgba(239, 68, 68, 0); }
}
.user-dropdown { position: absolute; top: 100%; right: 0; margin-top: 8px; background: var(--bg-secondary); border: 1px solid var(--surface-12); border-radius: 12px; box-shadow: 0 16px 36px var(--shadow-color), inset 0 1px 0 var(--surface-8); min-width: 320px; max-width: min(420px, calc(100vw - 24px)); padding: 12px 0; z-index: 100; }
.dropdown-header { padding: 8px 16px 12px; border-bottom: 1px solid var(--surface-8); }
.user-email { display: block; font-size: 14px; font-weight: 500; color: var(--text-primary); }
.dropdown-row { display: flex; align-items: center; justify-content: space-between; padding: 8px 16px; font-size: 13px; }
.row-label { color: var(--text-secondary); }
.row-value { color: var(--text-primary); font-weight: 500; }
.dropdown-divider { height: 1px; background: var(--surface-8); margin: 8px 0; }
.menu-link-row, .logout-row { gap: 8px; justify-content: flex-start; cursor: pointer; border: none; background: none; width: 100%; color: var(--text-secondary); font: inherit; font-size: 13px; }
.menu-link-row:hover, .logout-row:hover { background: var(--surface-5); color: var(--text-primary); }
.fade-enter-active, .fade-leave-active { transition: opacity 0.15s, transform 0.15s; }
.fade-enter-from, .fade-leave-to { opacity: 0; transform: translateY(-4px); }
</style>
