<template>
  <div :class="['sidebar', isOpen ? 'open' : 'closed']">
    <div class="px-2 pt-2.5 pb-3.5">
      <!-- Domain groups -->
      <div v-for="group in domainGroups" :key="group.domain" class="mb-2.5">
        <!-- Domain header -->
        <div class="domain-header" @click="toggleDomain(group.domain)">
          <div class="flex items-center justify-center w-5 shrink-0">
            <Transition name="fade">
              <div
                v-if="!expandedDomains[group.domain] && domainAlertStatus(group.tests)"
                class="flex items-center justify-center w-5 h-5"
                :aria-label="`Domain has ${domainAlertStatus(group.tests)} tests`"
              >
                <ShieldX
                  v-if="domainAlertStatus(group.tests) === 'denied'"
                  :size="16"
                  class="text-denied"
                />
                <XCircle v-else :size="16" class="text-error" />
              </div>
            </Transition>
          </div>

          <div class="flex-1 min-w-0 flex items-center gap-2">
            <img
              :src="'https://www.google.com/s2/favicons?domain=' + group.domain + '&sz=32'"
              :alt="group.domain"
              class="domain-favicon"
              loading="lazy"
              @error="($event.target as HTMLImageElement).style.display = 'none'"
            />
            <div class="text-sm font-semibold text-text-primary truncate">{{ group.domain }}</div>
          </div>

          <div class="flex items-center gap-1 shrink-0">
            <div class="domain-action domain-delete" @click.stop="confirmDeleteDomain(group.domain)">
              <Trash2 :size="14" class="text-muted" />
            </div>
            <div
              :class="['domain-action', 'domain-add', 'add-menu-wrapper', { 'is-locked': props.isLocked }]"
              :title="props.isLocked ? 'No credits left. An administrator can grant more.' : ''"
              @click.stop="toggleAddMenu(group.domain)"
            >
              <PlusCircle :size="16" class="text-muted" />
              <!-- Add Test Dropdown -->
              <Transition name="dropdown">
                <div v-if="addMenuDomain === group.domain && !props.isLocked" class="add-menu" @click.stop>
                  <button class="add-menu-item ac-item" @click="addTestWithType(group.domain, 'ai_citations')">
                    <Radar :size="14" />
                    Track AI Visibility
                  </button>
                  <button class="add-menu-item ci-item" @click="addTestWithType(group.domain, 'content_intelligence')">
                    <BarChart3 :size="14" />
                    Analyze page
                  </button>
                </div>
              </Transition>
            </div>
          </div>

        </div>

        <!-- Group tests -->
          <div class="group-tests" :class="{ 'hidden': !expandedDomains[group.domain] }">
            <div class="flex flex-col gap-2 min-h-0 overflow-hidden">
            <div
              v-for="test in group.tests"
              :key="test.id"
              :class="['test-item', selectedTest?.id === test.id ? 'selected' : '']"
              @click.stop="selectTest(test)"
            >
              <div class="flex flex-col min-w-0 flex-1">
                <div class="text-sm text-text-primary truncate">{{ test.name }}</div>
                <div class="text-xs text-text-secondary">{{ test.testType === 'content_intelligence' ? 'Content Intelligence' : test.testType === 'ai_citations' ? 'AI Visibility' : getModeLabel(test.extractionMode) }}</div>
              </div>
              <!-- Running indicator (takes priority over score pill) -->
              <Clock3 v-if="test.status === 'running'" :size="16" class="running-icon" />
              <!-- Score pill on the right -->
              <span v-else-if="test.testType === 'content_intelligence' && getCiBand(test)"
                class="score-pill" :class="bandClass(getCiBand(test))">
                {{ bandLetter(getCiBand(test)) }}
              </span>
              <span v-else-if="test.testType === 'ai_citations' && test.lastMentionRate != null"
                class="score-pill" :class="bandClass(scoreToBand(test.lastMentionRate))">
                {{ Math.round(test.lastMentionRate) }}%
              </span>
            </div>
            </div>
          </div>
      </div>
    </div>

    <!-- Delete domain confirmation dialog -->
    <Teleport to="body">
      <Transition name="fade">
        <div v-if="deleteDomainConfirm" class="delete-dialog-overlay" @click.self="deleteDomainConfirm = null">
          <div class="delete-dialog">
            <button class="delete-dialog-close" @click="deleteDomainConfirm = null">
              <X :size="16" />
            </button>
            <div class="delete-dialog-content">
              <p>Are you sure you want to delete all tests for <strong>{{ deleteDomainConfirm }}</strong>?</p>
              <button class="delete-dialog-confirm" @click="executeDeleteDomain">
                Confirm
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { computed, ref, watch, onMounted, onUnmounted } from 'vue'
import type { ISidebarProps } from './ISidebar'
import type { ITest } from '@/types/test/ITest'
import { Clock3, CheckCircle, XCircle, ShieldX, AlertTriangle, Circle, PlusCircle, Trash2, X, BarChart3, Radar } from 'lucide-vue-next'
import { bandClass, bandLetter, normalizeBand, scoreToBand } from '@/lib/ciBands'
import { getDomainFromUrl } from '@/lib/url'

const props = defineProps<ISidebarProps>()
const emit = defineEmits(['selectTest', 'addTestToDomain', 'deleteAllTestsForDomain'])

// Expand/collapse state per domain
const expandedDomains = ref<Record<string, boolean>>({})

// Add menu dropdown state
const addMenuDomain = ref<string | null>(null)

function toggleAddMenu(domain: string) {
  // When the account is locked, the `+` is decorative and cannot open run
  // creation, matching the gated top-nav actions.
  if (props.isLocked) return
  addMenuDomain.value = addMenuDomain.value === domain ? null : domain
}

function addTestWithType(domain: string, testType: 'content_intelligence' | 'ai_citations') {
  addMenuDomain.value = null
  emit('addTestToDomain', domain, testType)
}

// Close menu on outside click
function handleOutsideClick(e: MouseEvent) {
  const target = e.target as HTMLElement
  if (!target.closest('.add-menu-wrapper')) {
    addMenuDomain.value = null
  }
}

onMounted(() => document.addEventListener('click', handleOutsideClick))
onUnmounted(() => document.removeEventListener('click', handleOutsideClick))

// Delete domain confirmation state
const deleteDomainConfirm = ref<string | null>(null)

function confirmDeleteDomain(domain: string) {
  deleteDomainConfirm.value = domain
}

function executeDeleteDomain() {
  if (deleteDomainConfirm.value) {
    emit('deleteAllTestsForDomain', deleteDomainConfirm.value)
    deleteDomainConfirm.value = null
  }
}

// Group tests by domain while preserving encounter order of domains
const domainGroups = computed(() => {
  const map = new Map<string, ITest[]>()
  for (const t of props.tests) {
    const d = getHostname(t.url)
    if (!map.has(d)) map.set(d, [])
    map.get(d)!.push(t)
  }
  return Array.from(map.entries()).map(([domain, tests]) => ({ domain, tests }))
})

// Auto-expand the domain of the currently selected test
watch(
  () => props.selectedTest,
  (sel) => {
    if (!sel) return
    const d = getHostname(sel.url)
    expandedDomains.value[d] = true
  },
  { immediate: true }
)

function toggleDomain(domain: string) {
  expandedDomains.value[domain] = !expandedDomains.value[domain]
}

function getHostname(url: string): string {
  // Preserve legacy fallback: if the URL is unparsable, return the raw string
  // so malformed entries still group consistently in the sidebar.
  return getDomainFromUrl(url) || url
}

function getModeLabel(mode: ITest['extractionMode']): string {
  switch (mode) {
    case 'ssr': return 'Server-Side Render'
    case 'csr': return 'Client-Side Render'
    case 'headers': return 'HTTP Headers'
    case 'full': return 'SSR + CSR'
    default: return 'Server-Side Render'
  }
}

function domainAlertStatus(list: ITest[]): 'denied' | 'fail' | null {
  if (list.some(t => t.status === 'denied')) return 'denied'
  if (list.some(t => t.status === 'fail')) return 'fail'
  return null
}

function selectTest(test: ITest) {
  emit('selectTest', test)
}

function getCiBand(test: ITest): string | null {
  return normalizeBand(test.lastBand ?? test.status) ?? scoreToBand(test.lastScore)
}
</script>

<style scoped>
/* Sidebar */
.sidebar {
  width: var(--sidebar-width);
  background-color: var(--bg-primary);
  display: flex;
  flex-shrink: 0;
  flex-direction: column;
  overflow-y: auto;
  overflow-x: hidden;
  transition: width 0.33s ease;
  border-radius: 0;
  box-shadow: none;
}
.sidebar > * {
  min-width: var(--sidebar-width);
  transition: opacity 0.12s ease;
}
.sidebar.closed {
  width: 0;
}
.sidebar.closed > * {
  opacity: 0;
  pointer-events: none;
}

/* Mobile: sidebar becomes overlay */
@media (max-width: 768px) {
  .sidebar {
    position: fixed;
    top: 56px;
    left: 0;
    bottom: 0;
    z-index: 900;
    border-right: 1px solid var(--border);
  }
}

/* Domain header */
.domain-header {
  display: flex; align-items: center; gap: 8px;
  padding: 8px 12px; cursor: pointer;
  min-height: 44px;
  border: 1px solid transparent;
  border-radius: 8px; user-select: none;
  background: transparent;
  transition: background-color 0.2s ease;
}
.domain-header:hover { background: var(--interactive-hover); }

/* Domain favicon */
.domain-favicon {
  width: 16px;
  height: 16px;
  padding: 1px;
  background: #fff;
  border-radius: 2px;
  flex-shrink: 0;
}

/* Action buttons - visible on hover */
.domain-action {
  display: flex; align-items: center; justify-content: center;
  width: 20px; height: 20px; cursor: pointer;
  opacity: 0; pointer-events: none; transition: opacity 0.2s ease;
}
.domain-action:hover svg { color: var(--text-primary); }
.domain-header:hover .domain-action { opacity: 1; pointer-events: auto; }
.domain-delete:hover svg { color: #ef4444; }

/* Locked state: `+` remains visible on hover but is visually muted and
   inert. The @click handler short-circuits so no dropdown appears. */
.domain-action.domain-add.is-locked { cursor: not-allowed; opacity: 0.35; }
.domain-header:hover .domain-action.domain-add.is-locked { opacity: 0.35; }
.domain-action.domain-add.is-locked:hover svg { color: var(--text-muted); }

/* Add menu dropdown */
.add-menu-wrapper {
  position: relative;
}
.add-menu {
  position: absolute;
  top: 100%;
  right: 0;
  margin-top: 4px;
  background: var(--bg-secondary, #1a1a1a);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 4px;
  min-width: 160px;
  z-index: 100;
  box-shadow: 0 4px 12px rgba(0, 0, 0, 0.3);
}
.add-menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 8px 12px;
  border: none;
  border-radius: 6px;
  background: transparent;
  color: var(--text-primary);
  font-size: 13px;
  cursor: pointer;
  transition: background 0.15s ease;
  text-align: left;
}
.add-menu-item:hover {
  background: var(--interactive-hover);
}
.add-menu-item.ci-item svg { color: #a78bfa; }
.add-menu-item.ac-item svg { color: #22c55e; }

/* Dropdown transition */
.dropdown-enter-active, .dropdown-leave-active {
  transition: opacity 0.15s ease, transform 0.15s ease;
}
.dropdown-enter-from, .dropdown-leave-to {
  opacity: 0;
  transform: translateY(-4px);
}

/* Collapsible group tests */
.group-tests {
  display: grid; grid-template-rows: 1fr;
  padding: 8px 12px 4px 12px; min-height: 0; overflow: hidden;
  transition: grid-template-rows 0.33s ease, padding-top 0.33s ease, padding-bottom 0.33s ease;
}
.group-tests.hidden { grid-template-rows: 0fr; padding-top: 0; padding-bottom: 0; }

/* Test items */
.test-item {
  display: flex; align-items: center; gap: 12px;
  padding: 8px 12px 8px 52px; border: 1px solid transparent; border-radius: 8px; cursor: pointer;
  background: transparent; transition: background-color 0.14s ease, border-color 0.14s ease;
}
.test-item:hover { background: var(--interactive-hover); }
.test-item.selected { border-color: var(--interactive-selected-border); background: var(--interactive-selected); }
.group-tests.hidden .test-item { transition-duration: 0.01s; }
.group-tests.hidden .test-item.selected { border-color: transparent; background: transparent; }

/* Score pill: right-aligned badge */
.score-pill {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 2px 6px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 600;
  line-height: 1;
  flex-shrink: 0;
  margin-left: auto;
}
.score-pill.band-strong { color: #22c55e; background: rgba(34, 197, 94, 0.12); }
.score-pill.band-good { color: #3b82f6; background: rgba(59, 130, 246, 0.12); }
.score-pill.band-average { color: #f59e0b; background: rgba(245, 158, 11, 0.12); }
.score-pill.band-weak { color: #f97316; background: rgba(249, 115, 22, 0.12); }
.score-pill.band-critical { color: #ef4444; background: rgba(239, 68, 68, 0.12); }

/* Running indicator */
.running-icon {
  color: #f97316;
  flex-shrink: 0;
  animation: pulse-opacity 1.5s ease-in-out infinite;
}
@keyframes pulse-opacity {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.5; }
}

/* Delete domain confirmation dialog */
.delete-dialog-overlay {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
}
.delete-dialog {
  position: relative;
  background: var(--bg-primary);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 24px;
  min-width: 320px;
  max-width: 90vw;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
}
.delete-dialog-close {
  position: absolute;
  top: 12px;
  right: 12px;
  background: none;
  border: none;
  cursor: pointer;
  color: var(--text-muted);
  padding: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 4px;
  transition: color 0.2s ease, background 0.2s ease;
}
.delete-dialog-close:hover {
  color: var(--text-primary);
  background: var(--interactive-hover);
}
.delete-dialog-content {
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.delete-dialog-content p {
  color: var(--text-primary);
  font-size: 14px;
  line-height: 1.5;
  margin: 0;
  padding-right: 24px;
}
.delete-dialog-content strong {
  color: var(--text-primary);
  font-weight: 600;
}
.delete-dialog-confirm {
  align-self: flex-end;
  background: #ef4444;
  color: #fff;
  border: none;
  padding: 8px 20px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.2s ease;
}
.delete-dialog-confirm:hover {
  background: #dc2626;
}

/* Fade transition for dialog */
.fade-enter-active, .fade-leave-active {
  transition: opacity 0.2s ease;
}
.fade-enter-from, .fade-leave-to {
  opacity: 0;
}

</style>
