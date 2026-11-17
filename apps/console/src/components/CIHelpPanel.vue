<template>
  <Teleport to="body">
    <div class="help-modal-backdrop" @click.self="$emit('close')">
      <div class="help-modal">
        <div class="flex items-start justify-between gap-2 mb-3">
          <div>
            <h3 class="m-0 text-base font-semibold text-text-primary">Content Intelligence</h3>
            <p class="m-0 mt-1 text-xs text-text-muted">Sleepwalker content analysis</p>
          </div>
          <button class="close-btn" @click="$emit('close')" title="Close">
            <X :size="18" />
          </button>
        </div>

    <div class="flex flex-col gap-4 mt-2">
      <section class="help-section">
        <h4>What is it?</h4>
        <p>Content Intelligence analyses your page's content depth, freshness, and trend alignment - giving you an objective score and actionable insights.</p>
      </section>

      <section class="help-section">
        <h4>How it works</h4>
        <ol class="flex flex-col gap-2 m-0 p-0 list-none">
          <li class="flex items-center gap-2 text-xs text-text-secondary"><span class="step-num">1</span> Enter your page URL</li>
          <li class="flex items-center gap-2 text-xs text-text-secondary"><span class="step-num">2</span> Sleepwalker extracts and analyses your content</li>
          <li class="flex items-center gap-2 text-xs text-text-secondary"><span class="step-num">3</span> You receive a score from Strong to Critical</li>
          <li class="flex items-center gap-2 text-xs text-text-secondary"><span class="step-num">4</span> Get recommendations to improve</li>
        </ol>
      </section>

      <section class="help-section">
        <h4>Score bands</h4>
        <div class="flex flex-col gap-2">
          <div class="flex items-center gap-2 text-xs text-text-secondary"><span class="band-badge strong">S</span> Strong</div>
          <div class="flex items-center gap-2 text-xs text-text-secondary"><span class="band-badge good">G</span> Good</div>
          <div class="flex items-center gap-2 text-xs text-text-secondary"><span class="band-badge average">A</span> Average</div>
          <div class="flex items-center gap-2 text-xs text-text-secondary"><span class="band-badge weak">W</span> Weak</div>
          <div class="flex items-center gap-2 text-xs text-text-secondary"><span class="band-badge critical">C</span> Critical</div>
        </div>
      </section>

      <section class="help-section">
        <h4>Alerts</h4>
        <p>Set a threshold band and get notified when your content score drops below it. Perfect for monitoring content quality over time.</p>
      </section>
    </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { X } from 'lucide-vue-next'

defineEmits<{
  close: []
}>()
</script>

<style scoped>
/* Modal backdrop */
.help-modal-backdrop {
  position: fixed; inset: 0; z-index: 1000;
  background: transparent;
  display: flex; align-items: flex-start; justify-content: flex-end;
  padding: 48px 24px 72px;
}
.help-modal {
  width: 460px; max-height: calc(100vh - 120px);
  background: var(--bg-primary); border-radius: 12px;
  border: 1px solid var(--border);
  box-shadow: 0 16px 48px rgba(0, 0, 0, 0.2);
  padding: 24px; overflow-y: auto;
  display: flex; flex-direction: column; gap: 3px;
}

/* Close button */
.close-btn {
  display: flex; align-items: center; justify-content: center;
  width: 28px; height: 28px; padding: 0;
  background: transparent; border: none; border-radius: 50%;
  color: var(--text-muted); cursor: pointer; transition: color 0.2s ease;
}
.close-btn:hover { color: var(--text-primary); }

/* Section typography */
.help-section h4 { margin: 0 0 8px 0; font-size: 13px; font-weight: 600; color: var(--text-primary); }
.help-section p { margin: 0; font-size: 12px; line-height: 1.5; color: var(--text-secondary); }

/* Step number circle */
.step-num {
  width: 20px; height: 20px; display: flex; align-items: center; justify-content: center;
  background: var(--interactive-surface); border-radius: 50%;
  font-size: 11px; font-weight: 600; color: var(--text-primary); flex-shrink: 0;
}

/* Band badges */
.band-badge {
  display: inline-block; padding: 2px 8px; border-radius: 4px;
  font-size: 11px; font-weight: 600; min-width: 36px; text-align: center;
}
.band-badge.strong { background: rgba(34, 197, 94, 0.15); color: #22c55e; }
.band-badge.good { background: rgba(59, 130, 246, 0.15); color: #3b82f6; }
.band-badge.average { background: rgba(245, 158, 11, 0.15); color: #f59e0b; }
.band-badge.weak { background: rgba(239, 68, 68, 0.15); color: #ef4444; }
.band-badge.critical { background: rgba(127, 29, 29, 0.15); color: #dc2626; }
</style>

