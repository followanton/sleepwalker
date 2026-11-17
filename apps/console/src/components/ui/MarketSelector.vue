<template>
  <div class="market-selector" ref="container">
    <button
      type="button"
      class="market-selector-trigger"
      :class="{ open: isOpen }"
      @click="toggle"
    >
      <span class="selected-value">{{ selectedLabel }}</span>
      <ChevronDown :size="14" class="chevron" />
    </button>
    
    <Teleport to="body">
      <div
        v-if="isOpen"
        class="market-selector-dropdown"
        :style="dropdownStyle"
        ref="dropdown"
      >
        <div class="search-container">
          <Search :size="14" class="search-icon" />
          <input
            ref="searchInput"
            v-model="searchQuery"
            type="text"
            class="search-input"
            :placeholder="searchPlaceholder"
            @keydown.escape="close"
            @keydown.enter="selectFirst"
            @keydown.down.prevent="focusNext"
            @keydown.up.prevent="focusPrev"
          />
        </div>
        <div class="options-list" ref="optionsList">
          <button
            v-for="(option, index) in filteredOptions"
            :key="option.code"
            type="button"
            class="option"
            :class="{ selected: option.code === modelValue, focused: focusedIndex === index }"
            @click="select(option.code)"
            @mouseenter="focusedIndex = index"
          >
            <span class="option-code">{{ option.code }}</span>
            <span class="option-name">{{ option.name }}</span>
          </button>
          <div v-if="filteredOptions.length === 0" class="no-results">
            No results found
          </div>
        </div>
      </div>
    </Teleport>
    
    <!-- Backdrop for click-outside -->
    <Teleport to="body">
      <div v-if="isOpen" class="market-selector-backdrop" @click="close" />
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from 'vue'
import { ChevronDown, Search } from 'lucide-vue-next'

interface Option {
  code: string
  name: string
}

const props = defineProps<{
  modelValue: string
  options: Option[]
  placeholder?: string
  searchPlaceholder?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

const container = ref<HTMLElement | null>(null)
const dropdown = ref<HTMLElement | null>(null)
const searchInput = ref<HTMLInputElement | null>(null)
const optionsList = ref<HTMLElement | null>(null)

const isOpen = ref(false)
const searchQuery = ref('')
const focusedIndex = ref(0)
const dropdownStyle = ref<Record<string, string>>({})

const selectedLabel = computed(() => {
  const opt = props.options.find(o => o.code === props.modelValue)
  return opt ? `${opt.code.toUpperCase()} · ${opt.name}` : props.placeholder || 'Select...'
})

const filteredOptions = computed(() => {
  if (!searchQuery.value) return props.options
  const q = searchQuery.value.toLowerCase()
  return props.options.filter(o => 
    o.code.toLowerCase().includes(q) || o.name.toLowerCase().includes(q)
  )
})

function positionDropdown() {
  if (!container.value) return
  const rect = container.value.getBoundingClientRect()
  dropdownStyle.value = {
    top: `${rect.bottom + 4}px`,
    left: `${rect.left}px`,
    width: `${Math.max(rect.width, 220)}px`,
  }
}

function toggle() {
  isOpen.value ? close() : open()
}

function open() {
  isOpen.value = true
  searchQuery.value = ''
  focusedIndex.value = 0
  positionDropdown()
  nextTick(() => searchInput.value?.focus())
}

function close() {
  isOpen.value = false
  searchQuery.value = ''
}

function select(code: string) {
  emit('update:modelValue', code)
  close()
}

function selectFirst() {
  const option = filteredOptions.value[focusedIndex.value]
  if (option) {
    select(option.code)
  }
}

function focusNext() {
  if (focusedIndex.value < filteredOptions.value.length - 1) {
    focusedIndex.value++
    scrollToFocused()
  }
}

function focusPrev() {
  if (focusedIndex.value > 0) {
    focusedIndex.value--
    scrollToFocused()
  }
}

function scrollToFocused() {
  nextTick(() => {
    const list = optionsList.value
    const focused = list?.children[focusedIndex.value] as HTMLElement
    if (focused && list) {
      focused.scrollIntoView({ block: 'nearest' })
    }
  })
}

watch(searchQuery, () => { focusedIndex.value = 0 })
</script>

<style scoped>
.market-selector {
  position: relative;
  flex: 1;
}

.market-selector-trigger {
  width: 100%;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 10px 12px;
  background-color: var(--surface-5);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-primary);
  font-family: inherit;
  font-size: 14px;
  cursor: pointer;
  transition: border-color 0.2s, background-color 0.2s;
  text-align: left;
}
.market-selector-trigger:hover { border-color: var(--text-muted); }
.market-selector-trigger.open { border-color: var(--text-muted); background-color: var(--hover); }
.market-selector-trigger .chevron {
  color: var(--text-muted);
  transition: transform 0.2s;
  flex-shrink: 0;
}
.market-selector-trigger.open .chevron { transform: rotate(180deg); }

.selected-value {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.market-selector-backdrop {
  position: fixed;
  inset: 0;
  z-index: 999;
}

.market-selector-dropdown {
  position: fixed;
  z-index: 1000;
  background-color: var(--bg-tertiary);
  border: 1px solid var(--border);
  border-radius: 10px;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.4);
  overflow: hidden;
}

.search-container {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
}
.search-icon { color: var(--text-muted); flex-shrink: 0; }
.search-input {
  flex: 1;
  background: transparent;
  border: none;
  color: var(--text-primary);
  font-size: 14px;
  font-family: inherit;
  outline: none;
}
.search-input::placeholder { color: var(--text-muted); }

.options-list {
  max-height: 240px;
  overflow-y: auto;
  padding: 4px;
}

.option {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  background: transparent;
  border: none;
  border-radius: 6px;
  color: var(--text-primary);
  font-size: 14px;
  font-family: inherit;
  cursor: pointer;
  text-align: left;
  transition: background-color 0.1s;
}
.option:hover, .option.focused { background-color: var(--hover); }
.option.selected { background-color: var(--interactive-selected); }
.option-code {
  min-width: 28px;
  font-weight: 500;
  color: var(--text-secondary);
  text-transform: uppercase;
  font-size: 12px;
}
.option-name { color: var(--text-primary); }

.no-results {
  padding: 16px;
  text-align: center;
  color: var(--text-muted);
  font-size: 13px;
}
</style>

