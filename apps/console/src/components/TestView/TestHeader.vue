<template>
  <div class="test-header">
    <div class="test-header-left">
      <!-- Editable test name -->
      <div class="test-name-row">
        <template v-if="isEditingName">
          <input
            ref="nameInputRef"
            v-model="editedName"
            type="text"
            class="test-name-input"
            maxlength="40"
            @keydown.enter.prevent="saveName"
            @keydown.escape.prevent="cancelEditName"
            @blur="saveName"
          />
        </template>
        <template v-else>
          <h2 @click="startEditName">{{ selectedTest.name }}</h2>
          <button
            type="button"
            class="edit-name-btn"
            @click="startEditName"
            title="Edit test name"
            aria-label="Edit test name"
          >
            <Pencil :size="12" />
          </button>
        </template>
      </div>
      <div class="test-meta-pills">
        <span class="meta-pill meta-type">{{ testTypeLabel }}</span>
        <a :href="fullUrl" target="_blank" rel="noreferrer" class="meta-pill meta-url">
          <img
            :src="faviconUrl"
            :alt="displayDomain"
            class="meta-favicon"
            loading="lazy"
            @error="($event.target as HTMLImageElement).style.display = 'none'"
          />
          {{ displayUrl }}
        </a>
        <span v-if="marketContextLabel" class="meta-pill meta-market">{{ marketContextLabel }}</span>
        <span v-if="selectedTest.lastRun" class="meta-pill meta-time">{{ formatRelativeTime(selectedTest.lastRun) }}</span>
      </div>
      <!-- Tags row (separate from meta pills) - only show when editing or has tags -->
      <div v-if="isEditingTags || displayTags.length > 0" class="test-tags-row">
        <template v-if="isEditingTags">
          <div class="tags-edit-wrapper" @click.stop>
            <div class="tags-edit-pills">
              <span
                v-for="(tag, idx) in editedTags"
                :key="idx"
                class="tag-pill"
              >
                {{ tag }}
                <button type="button" class="tag-remove" @click="removeTag(idx)">×</button>
              </span>
              <input
                ref="tagInputRef"
                v-model="tagInput"
                type="text"
                class="tag-input"
                placeholder="Add tag, press Enter"
                :disabled="editedTags.length >= 5"
                @keydown.enter.prevent="addTag"
                @keydown.,.prevent="addTag"
                @keydown.escape.prevent="cancelEditTags"
              />
            </div>
            <button type="button" class="tag-save-btn" @click="saveTags" title="Save tags">✓</button>
          </div>
        </template>
        <template v-else>
          <span
            v-for="tag in displayTags"
            :key="tag"
            class="tag-pill-display"
          >{{ tag }}</span>
          <button
            type="button"
            class="edit-tags-btn"
            @click="startEditTags"
            title="Edit tags"
            aria-label="Edit tags"
          >
            <Pencil :size="12" />
          </button>
        </template>
      </div>
    </div>
    <div class="test-header-right" ref="menuRootRef">
      <!-- 1. Schedule (Run Frequency) -->
      <div v-if="!isInfrastructureRun" class="relative">
        <button
          type="button"
          class="header-filter-trigger"
          aria-label="Run frequency"
          aria-haspopup="menu"
          :aria-expanded="activeMenu === 'schedule'"
          @click.stop="toggleMenu('schedule')"
        >
          <span>{{ scheduleLabel }}</span>
          <svg class="header-filter-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="m6 9 6 6 6-6"/>
          </svg>
        </button>

        <Transition name="fade">
          <div
            v-if="activeMenu === 'schedule'"
            class="user-dropdown action-menu-dropdown"
            @click.stop
          >
            <div class="action-menu-header">Run frequency</div>
            <button
              v-for="option in scheduleOptions"
              :key="option.value"
              type="button"
              class="dropdown-row action-menu-option"
              :class="{ selected: scheduleValue === option.value }"
              @click="selectSchedule(option.value)"
            >
              <span class="action-menu-option-label">{{ option.label }}</span>
              <span v-if="scheduleValue === option.value" class="action-menu-option-state">Current</span>
            </button>
          </div>
        </Transition>
      </div>

      <!-- 2. Alerts ON/OFF -->
      <div v-if="!isInfrastructureRun" class="relative">
        <button
          type="button"
          class="header-filter-trigger"
          :class="notifyEnabled ? 'alerts-on' : 'alerts-off'"
          aria-label="Alerts"
          aria-haspopup="menu"
          :aria-expanded="activeMenu === 'notify'"
          @click.stop="toggleMenu('notify')"
        >
          <span>{{ notifyLabel }}</span>
          <svg class="header-filter-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="m6 9 6 6 6-6"/>
          </svg>
        </button>

        <Transition name="fade">
          <div
            v-if="activeMenu === 'notify'"
            class="user-dropdown action-menu-dropdown"
            @click.stop
          >
            <div class="action-menu-header">E-mail alerts</div>
            <button
              v-for="option in notifyOptions"
              :key="option.label"
              type="button"
              class="dropdown-row action-menu-option"
              :class="[
                option.value ? 'alerts-on' : 'alerts-off',
                { selected: notifyValue === option.value }
              ]"
              @click="selectNotify(option.value)"
            >
              <span class="action-menu-option-label">{{ option.label }}</span>
              <span v-if="notifyValue === option.value" class="action-menu-option-state">Current</span>
            </button>
          </div>
        </Transition>
      </div>

      <!-- 3. Alert Threshold (CI or AC) - smooth collapse when alerts OFF -->
      <div
        v-if="!isInfrastructureRun && (selectedTest.testType === 'content_intelligence' || selectedTest.testType === 'ai_citations')"
        class="alert-threshold-wrapper"
        :class="{ collapsed: !notifyEnabled }"
      >
        <div class="relative">
          <button
            type="button"
            class="header-filter-trigger"
            aria-label="Alert threshold"
            aria-haspopup="menu"
            :aria-expanded="activeMenu === 'alert'"
            @click.stop="toggleMenu('alert')"
          >
            <span>{{ alertThresholdLabel }}</span>
            <svg class="header-filter-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="m6 9 6 6 6-6"/>
            </svg>
          </button>

          <Transition name="fade">
            <div
              v-if="activeMenu === 'alert'"
              class="user-dropdown action-menu-dropdown"
              @click.stop
            >
              <div class="action-menu-header">{{ alertThresholdHeader }}</div>
              <button
                v-for="option in currentAlertThresholdOptions"
                :key="option.value"
                type="button"
                class="dropdown-row action-menu-option"
                :class="{ selected: alertThresholdValue === option.value }"
                @click="selectAlertThreshold(option.value)"
              >
                <span class="action-menu-option-label">{{ option.label }}</span>
                <span v-if="alertThresholdValue === option.value" class="action-menu-option-state">Current</span>
              </button>
            </div>
          </Transition>
        </div>
      </div>

      <button
        v-if="!isInfrastructureRun"
        :class="['action-btn', 'run', { running: selectedTest.status === 'running' }]"
        :disabled="selectedTest.status === 'running' || isLocked"
        aria-label="Re-run test"
        @click="emit('runTest', selectedTest)"
        :title="isLocked ? 'No credits left. An administrator can grant more.' : 'Re-run test'"
      >
        <Clock3 v-if="selectedTest.status === 'running'" :size="14" />
        <RotateCw v-else :size="14" />
      </button>

      <!-- CI Export Dropdown -->
      <div v-if="selectedTest.testType === 'content_intelligence' && hasTestResult" class="relative">
        <button
          type="button"
          class="action-btn action-menu-trigger"
          aria-label="Export report"
          aria-haspopup="menu"
          :aria-expanded="activeMenu === 'export'"
          @click.stop="toggleMenu('export')"
          title="Export report"
        >
          <Download :size="14" />
        </button>

        <Transition name="fade">
          <div
            v-if="activeMenu === 'export'"
            class="user-dropdown action-menu-dropdown"
            @click.stop
          >
            <div class="action-menu-header">Export</div>
            <button
              type="button"
              class="dropdown-row action-menu-option"
              @click="handleCopyReport"
            >
              <span class="action-menu-option-label">Copy Report</span>
            </button>
            <button
              type="button"
              class="dropdown-row action-menu-option"
              @click="handleCopyMarkdown"
            >
              <span class="action-menu-option-label">Copy AI Markdown</span>
            </button>
            <button
              type="button"
              class="dropdown-row action-menu-option"
              @click="handleDownloadPDF"
            >
              <span class="action-menu-option-label">Download PDF</span>
            </button>
          </div>
        </Transition>
      </div>

      <!-- AC Export Dropdown -->
      <div v-else-if="selectedTest.testType === 'ai_citations' && hasAcResult" class="relative">
        <button
          type="button"
          class="action-btn action-menu-trigger"
          aria-label="Export report"
          aria-haspopup="menu"
          :aria-expanded="activeMenu === 'export'"
          @click.stop="toggleMenu('export')"
          title="Export report"
        >
          <Download :size="14" />
        </button>

        <Transition name="fade">
          <div
            v-if="activeMenu === 'export'"
            class="user-dropdown action-menu-dropdown"
            @click.stop
          >
            <div class="action-menu-header">Export</div>
            <button
              type="button"
              class="dropdown-row action-menu-option"
              @click="handleAcCopyReport"
            >
              <span class="action-menu-option-label">Copy Report</span>
            </button>
            <button
              type="button"
              class="dropdown-row action-menu-option"
              @click="handleAcCopyMarkdown"
            >
              <span class="action-menu-option-label">Copy AI Markdown</span>
            </button>
            <button
              type="button"
              class="dropdown-row action-menu-option"
              @click="handleAcDownloadPDF"
            >
              <span class="action-menu-option-label">Download PDF</span>
            </button>
          </div>
        </Transition>
      </div>

      <button
        class="action-btn delete"
        @click="emit('deleteTest', selectedTest.id)"
        title="Delete Test"
        aria-label="Delete test"
      >
        <Trash2 :size="14" />
      </button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch, nextTick } from 'vue'
import { Trash2, RotateCw, Clock3, Download, Pencil } from 'lucide-vue-next'
import { CI_ALERT_BANDS, canonicalAlertThreshold } from '@/lib/ciBands'
import { copyCIReport, copyCIMarkdown, downloadCIPDF, type TestResult } from '@/lib/ci-export'
import { copyACReport, copyACMarkdown, downloadACPDF, type ACTestResult } from '@/lib/ac-export'
import { formatMarketContext } from '@/lib/marketOptions'
import type { ITest } from '@/types/test/ITest'

const props = defineProps<{
  selectedTest: ITest
  testResult?: TestResult | null
  isLocked?: boolean
}>()

const emit = defineEmits<{
  (e: 'runTest', test: ITest): void
  (e: 'deleteTest', testId: string): void
  (e: 'updateSchedule', payload: { testId: string; schedule: 'single' | 'daily' | 'weekly' }): void
  (e: 'updateAlertThreshold', payload: { testId: string; alertThreshold: number }): void
  (e: 'updateNotify', enabled: boolean): void
  (e: 'updateTestName', payload: { testId: string; name: string }): void
  (e: 'updateTags', payload: { testId: string; tags: string[] }): void
  (e: 'showToast', message: string): void
}>()

// API/MCP/CLI infrastructure runs are read-only in Console: scheduling, rerun,
// and alert settings live on saved tests and would silently no-op here, so those
// controls are hidden for these runs.
const isInfrastructureRun = computed(() => String(props.selectedTest.id || '').startsWith('activity:'))

// --- Inline Name Editing ---
const isEditingName = ref(false)
const editedName = ref('')
const nameInputRef = ref<HTMLInputElement | null>(null)

function startEditName() {
  editedName.value = props.selectedTest.name
  isEditingName.value = true
  nextTick(() => {
    nameInputRef.value?.focus()
    nameInputRef.value?.select()
  })
}

function saveName() {
  const trimmed = editedName.value.trim()
  if (trimmed && trimmed !== props.selectedTest.name) {
    emit('updateTestName', { testId: props.selectedTest.id, name: trimmed })
  }
  isEditingName.value = false
}

function cancelEditName() {
  isEditingName.value = false
  editedName.value = ''
}

// --- Inline Tags Editing ---
const isEditingTags = ref(false)
const editedTags = ref<string[]>([])
const tagInput = ref('')
const tagInputRef = ref<HTMLInputElement | null>(null)

const displayTags = computed(() => props.selectedTest.tags ?? [])

function startEditTags() {
  editedTags.value = [...(props.selectedTest.tags ?? [])]
  tagInput.value = ''
  isEditingTags.value = true
  nextTick(() => {
    tagInputRef.value?.focus()
  })
}

function addTag() {
  const raw = tagInput.value.replace(/,/g, '').trim().toLowerCase()
  if (!raw || editedTags.value.length >= 5) {
    tagInput.value = ''
    return
  }
  if (!editedTags.value.includes(raw)) {
    editedTags.value.push(raw)
  }
  tagInput.value = ''
}

function removeTag(idx: number) {
  editedTags.value.splice(idx, 1)
}

function saveTags() {
  // Add any pending input before saving
  const raw = tagInput.value.replace(/,/g, '').trim().toLowerCase()
  if (raw && editedTags.value.length < 5 && !editedTags.value.includes(raw)) {
    editedTags.value.push(raw)
  }

  const currentTags = props.selectedTest.tags ?? []
  const newTags = [...editedTags.value]

  // Only emit if tags actually changed
  if (JSON.stringify(currentTags.sort()) !== JSON.stringify(newTags.sort())) {
    emit('updateTags', { testId: props.selectedTest.id, tags: newTags })
  }

  isEditingTags.value = false
  tagInput.value = ''
}

function cancelEditTags() {
  isEditingTags.value = false
  editedTags.value = []
  tagInput.value = ''
}

type ActionMenu = 'schedule' | 'alert' | 'notify' | 'export' | null

const hasTestResult = computed(() => !!props.testResult?.ca_result)
const hasAcResult = computed(() => !!(props.testResult?.ca_result as Record<string, unknown>)?.summary)

const testTypeLabel = computed(() => {
  switch (props.selectedTest.testType) {
    case 'content_intelligence': return 'Content Intelligence'
    case 'ai_citations': return 'AI Visibility Tracker'
    default: return 'Technical Monitoring'
  }
})

const fullUrl = computed(() => {
  return props.selectedTest.url.startsWith('http') ? props.selectedTest.url : `https://${props.selectedTest.url}`
})

const displayDomain = computed(() => {
  try {
    const url = new URL(fullUrl.value)
    return url.hostname.replace(/^www\./, '')
  } catch {
    return props.selectedTest.url
  }
})

const faviconUrl = computed(() => {
  return `https://www.google.com/s2/favicons?domain=${displayDomain.value}&sz=32`
})

const displayUrl = computed(() => {
  try {
    const url = new URL(props.selectedTest.url.startsWith('http') ? props.selectedTest.url : `https://${props.selectedTest.url}`)
    const path = url.pathname === '/' ? '' : url.pathname
    return url.hostname.replace(/^www\./, '') + path
  } catch {
    return props.selectedTest.url
  }
})

// Market context label (Language / Country): always shown
const marketContextLabel = computed(() => formatMarketContext(
  props.selectedTest.language,
  props.selectedTest.country,
))

function formatRelativeTime(dateStr: string): string {
  const date = new Date(dateStr)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMs / 3600000)
  const diffDays = Math.floor(diffMs / 86400000)

  if (diffMins < 1) return 'just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

const scheduleOptions = [
  { value: 'single' as const, label: 'Single' },
  { value: 'daily' as const, label: 'Daily' },
  { value: 'weekly' as const, label: 'Weekly' },
]

// CI alert thresholds: score-based (alert when score falls below threshold)
const ciAlertThresholdOptions = CI_ALERT_BANDS.map((band) => ({
  value: String(band.lowerBound),
  label: band.label,
}))

// AC alert thresholds: drop-based (alert when mention rate drops by X percentage points)
const acAlertThresholdOptions = [
  { value: '20', label: 'Moderate (20%)' },
  { value: '30', label: 'Significant (30%)' },
  { value: '50', label: 'Critical (50%)' },
]

const notifyOptions = [
  { value: true, label: 'ON' },
  { value: false, label: 'OFF' },
]

const activeMenu = ref<ActionMenu>(null)
const menuRootRef = ref<HTMLElement | null>(null)

const scheduleValue = computed(() => (
  props.selectedTest.schedule === 'daily' || props.selectedTest.schedule === 'weekly'
    ? props.selectedTest.schedule
    : 'single'
))

// Use correct default based on test type: CI = Weak (40), AC = Moderate (20)
const alertThresholdValue = computed(() => {
  const testType = props.selectedTest.testType
  if (testType === 'ai_citations') {
    // AC default: Moderate (20)
    const threshold = props.selectedTest.alertThreshold
    if (threshold === 20 || threshold === 30 || threshold === 50) {
      return String(threshold)
    }
    return '20' // Default to Moderate
  } else {
    // CI default: Weak (40) - last band in CI_ALERT_BANDS
    const weakest = CI_ALERT_BANDS[CI_ALERT_BANDS.length - 1]!.lowerBound
    return String(canonicalAlertThreshold(props.selectedTest.alertThreshold) ?? weakest)
  }
})

const notifyValue = computed(() => props.selectedTest.notify !== false)
const notifyEnabled = computed(() => notifyValue.value)

const scheduleLabel = computed(() => (
  scheduleOptions.find((option) => option.value === scheduleValue.value)?.label ?? 'Single'
))

// Return correct options based on test type
const currentAlertThresholdOptions = computed(() => (
  props.selectedTest.testType === 'ai_citations' ? acAlertThresholdOptions : ciAlertThresholdOptions
))

// Header text for the dropdown
const alertThresholdHeader = computed(() => (
  props.selectedTest.testType === 'ai_citations' ? 'Visibility drop by' : 'Alert threshold'
))

// Button label: for AC show just the name (Moderate/Significant/Critical), for CI show the band label
const alertThresholdLabel = computed(() => {
  const options = currentAlertThresholdOptions.value
  const match = options.find((option) => option.value === alertThresholdValue.value)
  if (props.selectedTest.testType === 'ai_citations' && match) {
    // Extract just the name before the parenthesis
    return match.label.split(' (')[0]
  }
  return match?.label ?? 'Alert'
})

const notifyLabel = computed(() => notifyEnabled.value ? 'Alerts ON' : 'Alerts OFF')

function closeMenus() {
  activeMenu.value = null
}

function toggleMenu(menu: Exclude<ActionMenu, null>) {
  activeMenu.value = activeMenu.value === menu ? null : menu
}

function handleClickOutside(event: MouseEvent) {
  if (menuRootRef.value && !menuRootRef.value.contains(event.target as Node)) {
    closeMenus()
  }
}

function selectSchedule(schedule: 'single' | 'daily' | 'weekly') {
  emit('updateSchedule', { testId: props.selectedTest.id, schedule })
  closeMenus()
}

function selectAlertThreshold(value: string) {
  emit('updateAlertThreshold', {
    testId: props.selectedTest.id,
    alertThreshold: Number(value),
  })
  closeMenus()
}

function selectNotify(enabled: boolean) {
  emit('updateNotify', enabled)
  closeMenus()
}

async function handleCopyReport() {
  if (!props.testResult) return
  const success = await copyCIReport(props.testResult)
  if (success) emit('showToast', '✓ Report copied to clipboard')
  closeMenus()
}

async function handleCopyMarkdown() {
  if (!props.testResult) return
  const success = await copyCIMarkdown(props.testResult)
  if (success) emit('showToast', '✓ Markdown copied to clipboard')
  closeMenus()
}

async function handleDownloadPDF() {
  if (!props.testResult) return
  await downloadCIPDF(props.testResult)
  closeMenus()
}

// AC Export Handlers
async function handleAcCopyReport() {
  if (!props.testResult) return
  const brandName = props.selectedTest.brandName || undefined
  const success = await copyACReport(props.testResult as ACTestResult, brandName)
  if (success) emit('showToast', '✓ Report copied to clipboard')
  closeMenus()
}

async function handleAcCopyMarkdown() {
  if (!props.testResult) return
  const brandName = props.selectedTest.brandName || undefined
  const success = await copyACMarkdown(props.testResult as ACTestResult, brandName)
  if (success) emit('showToast', '✓ Markdown copied to clipboard')
  closeMenus()
}

async function handleAcDownloadPDF() {
  if (!props.testResult) return
  const brandName = props.selectedTest.brandName || undefined
  await downloadACPDF(props.testResult as ACTestResult, brandName)
  closeMenus()
}

onMounted(() => document.addEventListener('click', handleClickOutside))
onUnmounted(() => document.removeEventListener('click', handleClickOutside))

watch(() => props.selectedTest.id, () => closeMenus())
watch(() => props.selectedTest.testType, () => closeMenus())

</script>

<style scoped>
/* Header filter trigger - matches domain-filter-trigger style */
.header-filter-trigger {
  display: flex;
  align-items: center;
  gap: 6px;
  background: transparent;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 12px;
  font-size: 13px;
  color: var(--text-primary);
  cursor: pointer;
  transition: background-color 0.15s ease, border-color 0.15s ease;
}

.header-filter-trigger:hover {
  background: var(--hover);
}

.header-filter-trigger[aria-expanded='true'] {
  background: var(--hover);
  border-color: var(--border);
}

.header-filter-trigger:focus-visible {
  outline: none;
  box-shadow: 0 0 0 1px var(--border), 0 0 0 3px var(--surface-5);
}

.header-filter-chevron {
  width: 12px;
  height: 12px;
  color: var(--text-muted);
  flex-shrink: 0;
}

.action-menu-trigger {
  appearance: none;
  border: none;
  color: var(--text-primary);
  display: inline-block;
  font: inherit;
  padding: 8px 12px;
}

.action-menu-trigger[aria-expanded='true'] {
  background: var(--hover);
}

.action-menu-trigger:focus-visible {
  outline: none;
  box-shadow: 0 0 0 1px var(--border), 0 0 0 3px var(--surface-5);
}

.action-menu-dropdown {
  left: auto; right: 0;
  top: calc(100% + 8px);
  min-width: 190px; padding: 4px 0;
}
.action-menu-header {
  color: var(--text-muted); font-size: 11px; font-weight: 600;
  letter-spacing: 0.08em; padding: 8px 12px; text-transform: uppercase;
}
.action-menu-option {
  background: transparent; border: none; cursor: pointer; width: 100%;
}
.action-menu-option:hover { background: var(--hover); }
.action-menu-option.selected { background: var(--surface-5); }
.action-menu-option-label { color: var(--text-primary); font-weight: 500; }
.action-menu-option-state { color: var(--text-secondary); font-size: 12px; }

.header-filter-trigger.alerts-on {
  color: #22c55e;
  border-color: rgba(34, 197, 94, 0.3);
}

.header-filter-trigger.alerts-off {
  color: var(--text-muted);
}

/* For dropdown options */
.action-menu-option.alerts-on .action-menu-option-label {
  color: #22c55e;
}

.action-menu-option.alerts-off .action-menu-option-label {
  color: var(--text-muted);
}

.action-btn:disabled,
.action-menu-trigger:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

/* Running state: keep the Re-run button fully visible and pulse the Clock3
   icon in orange, matching the sidebar's .running-icon treatment so the
   "in-flight" signal is consistent across the app. */
.action-btn.run.running:disabled {
  opacity: 1;
}
.action-btn.run.running svg {
  color: #f97316;
  animation: pulse-opacity 1.5s ease-in-out infinite;
}
@keyframes pulse-opacity {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

/* Test header left with meta line */
.test-header-left {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
  flex: 1 1 0;
  overflow: hidden;
}

/* Test header right - action buttons and dropdowns */
.test-header-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

/* Editable test name row */
.test-name-row {
  display: flex;
  align-items: center;
  gap: 10px;
}

.test-name-row h2 {
  margin: 0;
  cursor: pointer;
  border-radius: 4px;
  padding: 2px 4px;
  margin: -2px -4px;
  transition: background 0.15s ease;
}

.test-name-row h2:hover {
  background: var(--surface-5);
}

.edit-name-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  background: transparent;
  border: none;
  border-radius: 4px;
  color: var(--text-muted);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s ease, background 0.15s ease, color 0.15s ease;
}

.test-name-row:hover .edit-name-btn {
  opacity: 1;
}

.edit-name-btn:hover {
  background: var(--surface-8);
  color: var(--text-secondary);
}

.test-name-input {
  font-size: inherit;
  font-weight: inherit;
  font-family: inherit;
  line-height: inherit;
  padding: 2px 6px;
  margin: -2px 0;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: 4px;
  color: var(--text-primary);
  outline: none;
  min-width: 200px;
}

.test-name-input:focus {
  border-color: var(--accent, #22c55e);
  box-shadow: 0 0 0 2px var(--surface-5);
}
.test-meta-pills {
  display: flex;
  align-items: center;
  gap: 6px;
  min-width: 0;
  overflow: hidden;
}
.meta-pill {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 6px;
  background: var(--surface-6);
  border: 1px solid var(--surface-6);
  font-size: 12px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.meta-pill.meta-type {
  color: var(--text-secondary);
  font-weight: 500;
}
.meta-pill.meta-url {
  text-decoration: none;
  max-width: 300px;
  min-width: 100px;
  flex-shrink: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  gap: 6px;
}
.meta-pill.meta-url:hover {
  color: var(--text-secondary);
  background: var(--surface-8);
}
.meta-pill.meta-time {
  color: var(--text-muted);
}
.meta-pill.meta-market {
  color: var(--text-muted);
}
.meta-favicon {
  width: 14px;
  height: 14px;
  padding: 1px;
  background: #fff;
  border-radius: 2px;
  flex-shrink: 0;
}

/* Tags row (separate section below meta pills) */
.test-tags-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 6px;
  min-height: 24px;
}

/* Tags display pill (purple) */
.tag-pill-display {
  display: inline-flex;
  align-items: center;
  padding: 3px 10px;
  border-radius: 4px;
  background: rgba(168, 85, 247, 0.15);
  border: 1px solid rgba(168, 85, 247, 0.3);
  color: #a855f7;
  font-size: 12px;
  font-weight: 500;
}

.edit-tags-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  padding: 0;
  background: transparent;
  border: none;
  border-radius: 4px;
  color: var(--text-muted);
  cursor: pointer;
  opacity: 0;
  transition: opacity 0.15s ease, background 0.15s ease, color 0.15s ease;
}

.test-tags-row:hover .edit-tags-btn {
  opacity: 1;
}

.edit-tags-btn:hover {
  background: var(--surface-8);
  color: var(--text-secondary);
}

/* Tags edit inline */
.tags-edit-wrapper {
  display: flex;
  align-items: center;
  gap: 6px;
  background: var(--input-bg);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px 6px;
  min-height: 32px;
}

.tags-edit-wrapper:focus-within {
  border-color: var(--interactive-selected-border);
}

.tags-edit-pills {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  align-items: center;
}

.tag-pill {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  padding: 2px 6px 2px 8px;
  border-radius: 4px;
  background: rgba(168, 85, 247, 0.15);
  border: 1px solid rgba(168, 85, 247, 0.3);
  color: #a855f7;
  font-size: 11px;
  font-weight: 500;
}

.tag-remove {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: transparent;
  border: none;
  color: rgba(168, 85, 247, 0.6);
  font-size: 12px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s;
  line-height: 1;
}

.tag-remove:hover {
  background: rgba(168, 85, 247, 0.2);
  color: #a855f7;
}

.tag-input {
  flex: 1;
  min-width: 80px;
  background: transparent;
  border: none;
  color: var(--text-primary);
  font-size: 12px;
  outline: none;
  font-family: inherit;
  padding: 2px 0;
}

.tag-input::placeholder {
  color: var(--text-muted);
}

.tag-input:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.tag-save-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  background: rgba(34, 197, 94, 0.15);
  border: 1px solid rgba(34, 197, 94, 0.3);
  border-radius: 4px;
  color: #22c55e;
  font-size: 12px;
  cursor: pointer;
  transition: all 0.15s ease;
  flex-shrink: 0;
}

.tag-save-btn:hover {
  background: rgba(34, 197, 94, 0.25);
  border-color: rgba(34, 197, 94, 0.5);
}

/* Alert threshold wrapper - smooth collapse when alerts are OFF */
.alert-threshold-wrapper {
  display: flex;
  align-items: center;
  max-width: 120px; /* enough for "Significant" */
  opacity: 1;
  transition: max-width 0.2s ease, opacity 0.2s ease;
}

.alert-threshold-wrapper.collapsed {
  max-width: 0;
  opacity: 0;
  overflow: hidden; /* only clip when collapsed */
  pointer-events: none;
}

@media (max-width: 768px) {
  .test-header {
    align-items: center;
    gap: 16px;
    text-align: center;
  }

  .test-header-left {
    align-items: center;
    gap: 12px;
    width: 100%;
    overflow: visible;
  }

  .test-name-row {
    justify-content: center;
    width: 100%;
  }

  .test-name-row h2 {
    max-width: 100%;
    font-size: clamp(28px, 8vw, 34px);
    line-height: 1.12;
    overflow-wrap: anywhere;
    text-align: center;
  }

  .edit-name-btn,
  .edit-tags-btn {
    opacity: 1;
  }

  .test-meta-pills,
  .test-tags-row {
    justify-content: center;
    flex-wrap: wrap;
    width: 100%;
    overflow: visible;
  }

  .meta-pill {
    min-width: 0;
    min-height: 38px;
    justify-content: center;
    padding: 7px 12px;
    font-size: 13px;
    text-align: center;
  }

  .meta-pill.meta-url {
    max-width: min(100%, 230px);
    min-width: 0;
  }

  .test-header-right {
    display: flex;
    justify-content: center;
    align-items: center;
    flex-wrap: wrap;
    gap: 8px;
    width: 100%;
  }

  .test-header-right > .relative,
  .alert-threshold-wrapper {
    min-width: 0;
  }

  .header-filter-trigger {
    min-height: 42px;
    justify-content: center;
    padding: 9px 12px;
  }

  .action-btn,
  .action-menu-trigger {
    width: 42px;
    min-width: 42px;
    height: 42px;
    padding: 0;
  }

  .action-menu-dropdown {
    left: 50%;
    right: auto;
    transform: translateX(-50%);
    max-width: calc(100dvw - 32px);
  }
}
</style>
