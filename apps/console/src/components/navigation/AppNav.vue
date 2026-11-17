<template>
  <nav class="app-nav" aria-label="Sleepwalker console navigation">
    <div class="app-nav-actions" aria-label="Quick runs">
      <button
        v-for="action in quickRunItems"
        :key="action.type"
        :class="['app-nav-action', { active: activeQuickRun === action.type }]"
        type="button"
        :disabled="locked"
        :aria-label="locked ? lockedMessage : action.label"
        :title="locked ? lockedMessage : action.label"
        @click="$emit('quickRun', action.type)"
      >
        <component :is="action.icon" :size="15" />
        <span>{{ action.label }}</span>
      </button>
    </div>

    <button
      v-for="item in navItems"
      :key="item.view"
      :class="['app-nav-item', { active: activeView === item.view && !activeQuickRun }]"
      type="button"
      :aria-label="item.label"
      @click="$emit('selectView', item.view)"
    >
      <component :is="item.icon" :size="15" />
      <span>{{ item.label }}</span>
    </button>
  </nav>
</template>

<script setup lang="ts">
import {
  Activity,
  BarChart3,
  BookOpen,
  Gauge,
  KeyRound,
  LayoutGrid,
  Plug,
  Radar,
  Terminal,
} from 'lucide-vue-next'

export type ConsoleView =
  | 'console'
  | 'activity_logs'
  | 'usage'
  | 'mcp_access'
  | 'api_access'
  | 'cli_access'
  | 'docs'
  | 'result'

defineProps<{
  activeView: ConsoleView
  activeQuickRun?: QuickRunType | null
  locked?: boolean
}>()

defineEmits<{
  (e: 'selectView', view: ConsoleView): void
  (e: 'quickRun', testType: QuickRunType): void
}>()

type QuickRunType = 'ai_citations' | 'content_intelligence'

const lockedMessage = 'No credits left. An administrator can grant more.'

const quickRunItems = [
  { type: 'ai_citations' as const, label: 'Track AI Visibility', icon: Radar },
  { type: 'content_intelligence' as const, label: 'Analyze content', icon: BarChart3 },
]

const navItems = [
  { view: 'console' as const, label: 'Console', icon: LayoutGrid },
  { view: 'activity_logs' as const, label: 'Activity logs', icon: Activity },
  { view: 'usage' as const, label: 'Usage', icon: Gauge },
  { view: 'mcp_access' as const, label: 'MCP', icon: Plug },
  { view: 'api_access' as const, label: 'API', icon: KeyRound },
  { view: 'cli_access' as const, label: 'CLI', icon: Terminal },
  { view: 'docs' as const, label: 'Docs', icon: BookOpen },
]
</script>

<style scoped>
.app-nav {
  width: 188px;
  flex: 0 0 188px;
  padding: 12px var(--app-edge-inset);
  background: var(--bg-primary);
  display: flex;
  flex-direction: column;
  gap: 4px;
  overflow-y: auto;
}

.app-nav-actions {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin-bottom: 14px;
}

.app-nav-item,
.app-nav-action {
  width: 100%;
  min-height: 34px;
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 8px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: 13px;
  font-weight: 500;
  line-height: 1;
  text-align: left;
  cursor: pointer;
  transition: background-color 0.14s ease, border-color 0.14s ease, color 0.14s ease;
}

.app-nav-item:hover,
.app-nav-action:hover {
  background: var(--interactive-hover);
  color: var(--text-primary);
}

.app-nav-item.active,
.app-nav-action.active {
  border-color: var(--interactive-selected-border);
  background: var(--interactive-selected);
  color: var(--text-primary);
}

.app-nav-action:disabled {
  color: var(--text-muted);
  opacity: 0.5;
  cursor: not-allowed;
}

.app-nav-action:disabled:hover {
  background: transparent;
  color: var(--text-muted);
}

.app-nav-item svg,
.app-nav-action svg {
  flex: 0 0 auto;
}

.app-nav-item span,
.app-nav-action span {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.app-nav-item small {
  margin-left: auto;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

@media (max-width: 768px) {
  .app-nav {
    position: fixed;
    left: 0;
    right: 0;
    bottom: calc(var(--mobile-footer-height, 56px) + env(safe-area-inset-bottom));
    z-index: 950;
    width: auto;
    height: var(--mobile-nav-height, 48px);
    flex-direction: row;
    align-items: center;
    justify-content: center;
    gap: 2px;
    padding: 6px var(--app-edge-inset);
    box-sizing: border-box;
    border-right: none;
    border-top: none;
    overflow-x: auto;
    overflow-y: hidden;
    overscroll-behavior-x: contain;
    scrollbar-width: none;
  }

  .app-nav::-webkit-scrollbar {
    display: none;
  }

  .app-nav-actions {
    flex-direction: row;
    flex: 0 0 auto;
    gap: 2px;
    margin-bottom: 0;
  }

  .app-nav-item,
  .app-nav-action {
    flex: 0 0 var(--mobile-nav-button-size, 36px);
    width: var(--mobile-nav-button-size, 36px);
    min-width: var(--mobile-nav-button-size, 36px);
    min-height: 36px;
    justify-content: center;
    padding: 7px 0;
  }

  .app-nav-item span,
  .app-nav-action span,
  .app-nav-item small {
    display: none;
  }
}

@media (max-width: 380px) {
  .app-nav {
    --mobile-nav-button-size: 34px;
  }
}
</style>
