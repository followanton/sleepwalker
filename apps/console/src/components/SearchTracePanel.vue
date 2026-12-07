<template>
  <div v-if="trace" class="search-trace">
    <template v-if="trace.status === 'reported'">
      <button
        type="button"
        class="search-trace-toggle"
        :aria-expanded="open ? 'true' : 'false'"
        :aria-controls="bodyId"
        @click="open = !open"
      >
        <span class="search-trace-label">Searches:</span> <span class="search-trace-summary">{{ summary }}</span>
        <span :class="['search-trace-chevron', { open }]" aria-hidden="true">▾</span>
      </button>
      <div v-if="open" :id="bodyId" class="search-trace-body">
        <section v-for="(search, si) in searches" :key="si" class="search-trace-search">
          <div v-if="searches.length > 1" class="search-trace-heading">Search {{ si + 1 }}</div>
          <ul v-if="search.queries.length" class="search-trace-queries" aria-label="Queries">
            <li v-for="(query, qi) in search.queries" :key="qi">
              <SearchIcon :size="12" class="search-trace-query-icon" aria-hidden="true" />
              <span>{{ query }}</span>
            </li>
          </ul>
          <ul v-if="search.pages.length" class="search-trace-pages" aria-label="Pages">
            <li v-for="(page, pi) in search.pages" :key="pi">
              <a :href="page.url" :title="page.url" target="_blank" rel="noopener noreferrer nofollow">
                <mark v-if="page.tracked" class="ac-highlight">{{ page.label }}</mark>
                <template v-else>{{ page.label }}</template>
              </a>
            </li>
          </ul>
        </section>
        <p v-if="!trace.sourcesReported" class="search-trace-note">{{ platformName }} did not report the pages its searches returned.</p>
        <section v-if="openedPages.length" class="search-trace-search">
          <div class="search-trace-heading">Pages opened</div>
          <ul class="search-trace-pages" aria-label="Pages opened">
            <li v-for="(page, pi) in openedPages" :key="pi">
              <a :href="page.url" :title="page.url" target="_blank" rel="noopener noreferrer nofollow">
                <mark v-if="page.tracked" class="ac-highlight">{{ page.label }}</mark>
                <template v-else>{{ page.label }}</template>
              </a>
            </li>
          </ul>
        </section>
        <p v-if="trace.truncated" class="search-trace-note">Some searches or pages are not shown. The counts include them.</p>
      </div>
    </template>
    <p v-else-if="trace.status === 'no_searches'" class="search-trace-muted">No web search for this answer.</p>
    <p v-else-if="trace.status === 'not_reported'" class="search-trace-muted">{{ platformName }} searched the web but did not report its searches.</p>
    <p v-else class="search-trace-muted">
      Gemini search details are off. To record them, read Google's
      <a :href="GEMINI_TERMS_URL" target="_blank" rel="noopener noreferrer">Gemini API terms</a>,
      then set <code>GEMINI_SEARCH_TRACE=true</code> for the engine.
    </p>
  </div>
</template>

<script setup lang="ts">
/**
 * The web searches an AI ran before it answered, shown under the answer's
 * citations. Everything comes from the untrusted `search_trace` and is
 * rendered as plain text; page links are http or https only.
 */
import { computed, ref, useId, watch } from 'vue'
import { Search as SearchIcon } from 'lucide-vue-next'
import {
  isTrackedSitePage,
  normalizeSearchTrace,
  searchTracePageLabel,
  searchTraceSummary,
  trackedSiteHosts,
  type SearchTracePage,
} from '@/lib/searchTrace'

// Recording Gemini's searches is off by default. The message links to
// Google's Gemini API terms, which the person running the engine should read
// before turning it on.
const GEMINI_TERMS_URL = 'https://ai.google.dev/gemini-api/terms'

const props = defineProps<{
  /** The result's `search_trace`, as stored. Anything that is not a version 1 trace renders nothing. */
  trace?: unknown
  /** Platform name for the copy, such as "ChatGPT". */
  platformLabel?: string
  /** The tracked site. Pages on it are highlighted like citations are. */
  trackedUrl?: string | null
  trackedDomain?: string | null
}>()

interface PageLink {
  url: string
  label: string
  tracked: boolean
}

const open = ref(false)
const bodyId = useId()

const trace = computed(() => normalizeSearchTrace(props.trace))
const summary = computed(() => (trace.value ? searchTraceSummary(trace.value) : ''))
const platformName = computed(() => props.platformLabel?.trim() || 'The AI')
const trackedHosts = computed(() => trackedSiteHosts(props.trackedUrl, props.trackedDomain))

function toLink(page: SearchTracePage): PageLink {
  return {
    url: page.url,
    label: searchTracePageLabel(page),
    tracked: isTrackedSitePage(page.url, trackedHosts.value),
  }
}

const searches = computed(() =>
  (trace.value?.searches ?? []).map(search => ({ queries: search.queries, pages: search.pages.map(toLink) })),
)
const openedPages = computed(() => (trace.value?.openedPages ?? []).map(toLink))

// Result cards are keyed by position, so a card can be reused for another
// answer (another run, for example). Start that answer closed. Compare the
// content, not the object: reloading the same run must not close the panel.
watch(() => JSON.stringify(trace.value), () => {
  open.value = false
})
</script>

<style scoped>
/* Same separator and type scale as the citations block above it. */
.search-trace {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px dashed var(--border);
  font-size: 13px;
  line-height: 1.5;
}

.search-trace-toggle {
  display: inline-flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 0 6px;
  max-width: 100%;
  margin: 0;
  padding: 0;
  border: 0;
  border-radius: 4px;
  background: none;
  color: var(--text-secondary);
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.search-trace-toggle:hover .search-trace-summary { color: var(--text-primary); }
.search-trace-toggle:focus-visible {
  outline: 2px solid var(--interactive-selected-border);
  outline-offset: 2px;
}

/* Matches .ac-citations-label. */
.search-trace-label {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.search-trace-summary { color: var(--text-secondary); }
/* Matches .ac-result-chevron on the result card header. */
.search-trace-chevron {
  font-size: 13px;
  color: var(--text-muted);
  transition: transform 0.2s;
}
.search-trace-chevron.open { transform: rotate(180deg); }

.search-trace-body {
  display: grid;
  gap: 10px;
  margin-top: 8px;
}

.search-trace-search { min-width: 0; }
.search-trace-heading {
  margin-bottom: 2px;
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
}

.search-trace-queries {
  margin: 0 0 4px;
  padding: 0;
  list-style: none;
  color: var(--text-secondary);
}
.search-trace-queries li {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-bottom: 2px;
  overflow-wrap: anywhere;
}
.search-trace-query-icon {
  flex-shrink: 0;
  margin-top: 4px;
  color: var(--text-muted);
}

/* Matches the citations list. */
.search-trace-pages {
  margin: 0;
  padding-left: 16px;
  color: var(--text-muted);
}
.search-trace-pages li {
  margin-bottom: 4px;
  overflow-wrap: anywhere;
}
.search-trace-pages a { color: var(--text-secondary); text-decoration: underline; }
.search-trace-pages a:hover { color: var(--text-primary); }

/* Inside a result card the citations highlight rule adds the pulsing green. */
.search-trace mark.ac-highlight {
  background: none;
  color: var(--ac-primary);
  font-weight: 500;
}

.search-trace-note,
.search-trace-muted {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted);
}
.search-trace-muted a { color: var(--text-secondary); text-decoration: underline; }
.search-trace-muted a:hover { color: var(--text-primary); }
.search-trace-muted code {
  padding: 1px 4px;
  border-radius: 3px;
  background: var(--surface-6);
  font-size: 11px;
}

@media (prefers-reduced-motion: reduce) {
  .search-trace-chevron { transition: none; }
}
</style>
