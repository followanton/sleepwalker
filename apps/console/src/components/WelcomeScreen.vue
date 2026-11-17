<template>
  <!-- Empty state: welcome + two product cards -->
  <div v-if="showConsoleEmptyState" class="flex flex-col gap-6 max-w-[var(--width-content-max)] empty-state-page">
    <div class="empty-state-cta">
      <picture class="empty-state-logo">
        <source srcset="/brand/sw_new_full_black.svg" media="(prefers-color-scheme: light)" />
        <img class="empty-state-logo-img empty-state-logo-dark" src="/brand/sw_new_full_white.svg" alt="Sleepwalker" />
        <img class="empty-state-logo-img empty-state-logo-light" src="/brand/sw_new_full_black.svg" alt="Sleepwalker" />
      </picture>
      <p class="empty-state-sub">
        Check if your content and brand show up in AI answers.<br />
        Pick one to start. The other is a click away.
      </p>

      <div class="empty-state-cards">
        <!-- AI Citations card (left) -->
        <div class="product-card product-card-ac" role="button" tabindex="0" @click="handleStartAC" @keyup.enter="handleStartAC">
          <div class="product-visual product-visual-ac" aria-hidden="true">
            <div class="ac-prompt">Who makes the best running shoes?</div>
            <div class="ac-llms">
              <img src="/logos/openai.svg" alt="" class="ac-llm" />
              <img src="/logos/perplexity.svg" alt="" class="ac-llm" />
              <img src="/logos/gemini.svg" alt="" class="ac-llm" />
              <img src="/logos/grok.svg" alt="" class="ac-llm" />
            </div>
            <div class="ac-response">
              <span class="ac-response-text">…</span><span class="ac-brand">Acme Outdoor</span><span class="ac-response-text"> leads the pack, with…</span>
            </div>
            <span class="ac-trend ac-trend-1">#Mentions</span>
            <span class="ac-trend ac-trend-2">#Competitors</span>
            <span class="ac-trend ac-trend-3">#Cited Domains</span>
          </div>
          <h3 class="product-card-title">AI Citations</h3>
          <p class="product-card-body">Track how often you or your competitors show up when real users ask ChatGPT, Perplexity, Gemini, or Grok about your industry.</p>
          <button type="button" class="product-card-cta cta-ac" @click.stop="handleStartAC">Track AI Visibility</button>
        </div>

        <!-- Connector between the two halves -->
        <div class="product-connector" aria-hidden="true">
          <div class="connector-line"></div>
          <div class="connector-label">Your presence in AI search</div>
          <div class="connector-line"></div>
        </div>

        <!-- Content Intelligence card (right) -->
        <div class="product-card product-card-ci" role="button" tabindex="0" @click="handleStartCI" @keyup.enter="handleStartCI">
          <div class="product-visual product-visual-ci" aria-hidden="true">
            <svg class="ci-doc" viewBox="0 0 120 80" fill="none" xmlns="http://www.w3.org/2000/svg">
              <rect x="4" y="4" width="112" height="72" rx="6" fill="rgba(167,139,250,0.08)" stroke="rgba(167,139,250,0.4)" stroke-width="1"/>
              <rect x="14" y="16" width="56" height="4" rx="2" fill="rgba(255,255,255,0.45)"/>
              <rect x="14" y="26" width="92" height="3" rx="1.5" fill="rgba(255,255,255,0.15)"/>
              <rect x="14" y="34" width="86" height="3" rx="1.5" fill="rgba(255,255,255,0.15)"/>
              <rect x="14" y="42" width="74" height="3" rx="1.5" fill="rgba(255,255,255,0.15)"/>
              <rect x="14" y="50" width="80" height="3" rx="1.5" fill="rgba(255,255,255,0.15)"/>
              <rect x="14" y="58" width="46" height="3" rx="1.5" fill="rgba(255,255,255,0.15)"/>
            </svg>
            <span class="ci-trend ci-trend-1">#Content Analysis</span>
            <span class="ci-trend ci-trend-2">#Trends</span>
            <span class="ci-trend ci-trend-3">#Suggested Prompts</span>
            <div class="ci-bands">
              <span class="ci-band ci-band-critical">Critical</span>
              <span class="ci-band ci-band-weak">Weak</span>
              <span class="ci-band ci-band-average">Average</span>
              <span class="ci-band ci-band-good">Good</span>
              <span class="ci-band ci-band-strong">Strong</span>
            </div>
          </div>
          <h3 class="product-card-title">Content Intelligence</h3>
          <p class="product-card-body">See how to improve your content and your pages stack up against what's actually trending in your industry right now.</p>
          <button type="button" class="product-card-cta cta-ci" @click.stop="handleStartCI">Analyze content</button>
        </div>
      </div>
    </div>
  </div>

  <!-- Normal populated dashboard -->
  <div v-else class="flex flex-col gap-6 max-w-[var(--width-content-max)]">
    <!-- Header -->
    <div class="flex justify-between items-start max-md:flex-col max-md:gap-3">
      <!-- Dashboard View Toggle -->
      <div class="dashboard-view-toggle">
        <button
          type="button"
          class="view-toggle-btn"
          :class="{ 'active-ac': dashboardView === 'ac' }"
          @click="dashboardView = 'ac'"
        >Page AI Visibility</button>
        <button
          type="button"
          class="view-toggle-btn"
          :class="{ 'active-prompts': dashboardView === 'prompts' }"
          @click="dashboardView = 'prompts'"
        >Prompt performance</button>
        <button
          type="button"
          class="view-toggle-btn"
          :class="{ 'active-ci': dashboardView === 'ci' }"
          @click="dashboardView = 'ci'"
        >Content analysis</button>
      </div>
      <div class="dashboard-filter-row flex items-center gap-2">
        <!-- Tags filter dropdown -->
        <div class="domain-filter-menu" ref="tagMenuRef">
          <button
            type="button"
            class="domain-filter-trigger"
            :class="{ 'has-selection': selectedTag }"
            aria-label="Filter by tag"
            aria-haspopup="menu"
            :aria-expanded="tagMenuOpen"
            @click.stop="toggleTagMenu"
          >
            <span v-if="selectedTag" class="tag-filter-pill">{{ selectedTag }}</span>
            <span v-else class="domain-filter-label">All tags</span>
            <svg class="domain-filter-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="m6 9 6 6 6-6"/>
            </svg>
          </button>

          <Transition name="fade">
            <div v-if="tagMenuOpen" class="user-dropdown action-menu-dropdown domain-dropdown" @click.stop>
              <div class="action-menu-header">Filter by tag</div>
              <button
                type="button"
                class="action-menu-option"
                :class="{ selected: !selectedTag }"
                @click="selectTagFilter('')"
              >
                <span class="action-menu-option-label">All tags</span>
              </button>
              <button
                v-for="tag in availableTagsFiltered"
                :key="tag"
                type="button"
                class="action-menu-option tag-option"
                :class="{ selected: selectedTag === tag }"
                @click="selectTagFilter(tag)"
              >
                <span class="tag-option-pill">{{ tag }}</span>
                <span
                  class="tag-option-delete"
                  :title="`Remove tag '${tag}' from all tests`"
                  aria-label="Remove tag from all tests"
                  role="button"
                  @click.stop="confirmDeleteTag(tag)"
                >
                  <Trash2 :size="12" />
                </span>
              </button>
            </div>
          </Transition>
        </div>

        <!-- Domain filter dropdown -->
        <div class="domain-filter-menu" ref="domainMenuRef">
          <button
            type="button"
            class="domain-filter-trigger"
            :class="{ 'has-selection': selectedDomain }"
            aria-label="Filter by domain"
            aria-haspopup="menu"
            :aria-expanded="domainMenuOpen"
            @click.stop="toggleDomainMenu"
          >
            <template v-if="selectedDomain">
              <img
                :src="'https://www.google.com/s2/favicons?domain=' + selectedDomain + '&sz=32'"
                :alt="selectedDomain"
                class="domain-filter-favicon"
                @error="($event.target as HTMLImageElement).style.display = 'none'"
              />
              <span class="domain-filter-label">{{ selectedDomain }}</span>
            </template>
            <template v-else>
              <span class="domain-filter-label">All Domains</span>
            </template>
            <svg class="domain-filter-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="m6 9 6 6 6-6"/>
            </svg>
          </button>

          <Transition name="fade">
            <div v-if="domainMenuOpen" class="user-dropdown action-menu-dropdown domain-dropdown" @click.stop>
              <div class="action-menu-header">Filter by domain</div>
              <button
                type="button"
                class="action-menu-option"
                :class="{ selected: !selectedDomain }"
                @click="selectDomainFilter('')"
              >
                <span class="action-menu-option-label">All Domains</span>
              </button>
              <button
                v-for="domain in availableDomainsFiltered"
                :key="domain"
                type="button"
                class="action-menu-option domain-option"
                :class="{ selected: selectedDomain === domain }"
                @click="selectDomainFilter(domain)"
              >
                <img
                  :src="'https://www.google.com/s2/favicons?domain=' + domain + '&sz=32'"
                  :alt="domain"
                  class="domain-option-favicon"
                />
                <span class="action-menu-option-label">{{ domain }}</span>
              </button>
            </div>
          </Transition>
        </div>

        <!-- LLM filter (AC only) - uses CSS width transition for smooth collapse -->
        <div class="llm-selector-wrapper" :class="{ 'collapsed': dashboardView === 'ci' }">
          <div class="llm-selector">
            <button
              type="button"
              class="llm-selector-btn"
              :class="{ active: !selectedLlm }"
              @click="selectLlmFilter('')"
            >All</button>
            <button
              type="button"
              class="llm-selector-btn"
              :class="{ active: selectedLlm === 'perplexity' }"
              @click="selectLlmFilter('perplexity')"
            >
              <svg class="llm-selector-icon" viewBox="0 0 28 36" fill="none" stroke="currentColor" stroke-miterlimit="10">
                <path d="M23.566,1.398l-9.495,9.504h9.495V1.398v2.602V1.398Zm-9.496,9.504L4.574,1.398v9.504h9.496Zm-.021-10.902v36m9.517-15.596l-9.495-9.504v13.625l9.495,9.504v-13.625Zm-18.991,0l9.496-9.504v13.625l-9.496,9.504v-13.625ZM.5,10.9v13.57h4.074v-4.066l9.496-9.504H.5Zm13.57,0l9.495,9.504v4.066h4.075v-13.57h-13.57Z"/>
              </svg>
            </button>
            <button
              type="button"
              class="llm-selector-btn"
              :class="{ active: selectedLlm === 'openai' }"
              @click="selectLlmFilter('openai')"
            >
              <svg class="llm-selector-icon" viewBox="0 0 320 320" fill="currentColor">
                <path d="m297.06 130.97c7.26-21.79 4.76-45.66-6.85-65.48-17.46-30.4-52.56-46.04-86.84-38.68-15.25-17.18-37.16-26.95-60.13-26.81-35.04-.08-66.13 22.48-76.91 55.82-22.51 4.61-41.94 18.7-53.31 38.67-17.59 30.32-13.58 68.54 9.92 94.54-7.26 21.79-4.76 45.66 6.85 65.48 17.46 30.4 52.56 46.04 86.84 38.68 15.24 17.18 37.16 26.95 60.13 26.8 35.06.09 66.16-22.49 76.94-55.86 22.51-4.61 41.94-18.7 53.31-38.67 17.57-30.32 13.55-68.51-9.94-94.51zm-120.28 168.11c-14.03.02-27.62-4.89-38.39-13.88.49-.26 1.34-.73 1.89-1.07l63.72-36.8c3.26-1.85 5.26-5.32 5.24-9.07v-89.83l26.93 15.55c.29.14.48.42.52.74v74.39c-.04 33.08-26.83 59.9-59.91 59.97zm-128.84-55.03c-7.03-12.14-9.56-26.37-7.15-40.18.47.28 1.3.79 1.89 1.13l63.72 36.8c3.23 1.89 7.23 1.89 10.47 0l77.79-44.92v31.1c.02.32-.13.63-.38.83l-64.41 37.19c-28.69 16.52-65.33 6.7-81.92-21.95zm-16.77-139.09c7-12.16 18.05-21.46 31.21-26.29 0 .55-.03 1.52-.03 2.2v73.61c-.02 3.74 1.98 7.21 5.23 9.06l77.79 44.91-26.93 15.55c-.27.18-.61.21-.91.08l-64.42-37.22c-28.63-16.58-38.45-53.21-21.95-81.89zm221.26 51.49-77.79-44.92 26.93-15.54c.27-.18.61-.21.91-.08l64.42 37.19c28.68 16.57 38.51 53.26 21.94 81.94-7.01 12.14-18.05 21.44-31.2 26.28v-75.81c.03-3.74-1.96-7.2-5.2-9.06zm26.8-40.34c-.47-.29-1.3-.79-1.89-1.13l-63.72-36.8c-3.23-1.89-7.23-1.89-10.47 0l-77.79 44.92v-31.1c-.02-.32.13-.63.38-.83l64.41-37.16c28.69-16.55 65.37-6.7 81.91 22 6.99 12.12 9.52 26.31 7.15 40.1zm-168.51 55.43-26.94-15.55c-.29-.14-.48-.42-.52-.74v-74.39c.02-33.12 26.89-59.96 60.01-59.94 14.01 0 27.57 4.92 38.34 13.88-.49.26-1.33.73-1.89 1.07l-63.72 36.8c-3.26 1.85-5.26 5.31-5.24 9.06l-.04 89.79zm14.63-31.54 34.65-20.01 34.65 20v40.01l-34.65 20-34.65-20z"/>
              </svg>
            </button>
            <button
              type="button"
              class="llm-selector-btn"
              :class="{ active: selectedLlm === 'grok' }"
              @click="selectLlmFilter('grok')"
            >
              <svg class="llm-selector-icon" viewBox="0 0 34 33" fill="currentColor">
                <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436"/>
                <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341"/>
              </svg>
            </button>
            <button
              type="button"
              class="llm-selector-btn"
              :class="{ active: selectedLlm === 'gemini' }"
              @click="selectLlmFilter('gemini')"
            >
              <svg class="llm-selector-icon" viewBox="0 0 65 65" fill="currentColor">
                <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
              </svg>
            </button>
          </div>
        </div>

        <!-- Time range selector (hidden during initial load to prevent flicker) -->
        <div v-if="!isDashboardLoading" class="time-range-selector">
          <button
            type="button"
            class="time-range-btn"
            :class="{ active: selectedTimeRange === 7 }"
            :disabled="!rangeAvailability[7]"
            :title="rangeAvailability[7] ? '' : 'No data in the last 7 days'"
            @click="selectTimeRange(7)"
          >7d</button>
          <button
            type="button"
            class="time-range-btn"
            :class="{ active: selectedTimeRange === 30 }"
            :disabled="!rangeAvailability[30]"
            :title="rangeAvailability[30] ? '' : 'No data in the last 30 days'"
            @click="selectTimeRange(30)"
          >30d</button>
          <button
            type="button"
            class="time-range-btn"
            :class="{ active: selectedTimeRange === 90 }"
            :disabled="!rangeAvailability[90]"
            :title="rangeAvailability[90] ? '' : 'No data in the last 90 days'"
            @click="selectTimeRange(90)"
          >90d</button>
        </div>
      </div>
    </div>

    <!-- ═══════════════════════════════════════════════════════════════════════ -->
    <!-- AC BLOCK: Stats + Chart + Recent Tests                                  -->
    <!-- ═══════════════════════════════════════════════════════════════════════ -->
    <div v-show="dashboardView === 'ac'" class="dashboard-block">
      <!-- Stats Row -->
      <div class="ac-score-grid">
        <div class="ac-score-card ac-score-card-total">
          <div class="ac-score-eyebrow">Total pages</div>
          <div class="ac-score-main">
            <span v-if="isDashboardLoading" class="kpi-skeleton"></span>
            <template v-else>
              <span class="ac-score-value"><AnimatedNumber :value="acTotalPagesTracked" :replay-key="dashboardNumberAnimationKey" /></span>
              <span class="ac-score-unit">tracked</span>
            </template>
          </div>
          <div class="ac-score-label">Across selected filters</div>
        </div>
        <div class="ac-score-card ac-score-card-mentioned">
          <div class="ac-score-eyebrow">Mentioned</div>
          <div class="ac-score-main">
            <span v-if="isDashboardLoading" class="kpi-skeleton"></span>
            <template v-else>
              <span class="ac-score-value"><AnimatedNumber :value="acMentionedPages" :replay-key="dashboardNumberAnimationKey" /></span>
              <span class="ac-score-unit"><AnimatedNumber :value="acMentionedPagesPercent" :replay-key="dashboardNumberAnimationKey" />%</span>
            </template>
          </div>
          <div class="ac-score-meter" aria-hidden="true">
            <span class="ac-score-meter-fill" :style="{ width: acMentionedPagesPercent + '%' }"></span>
          </div>
          <div class="ac-score-label">Pages surfacing your brand</div>
        </div>
        <div class="ac-score-card ac-score-card-not-mentioned">
          <div class="ac-score-eyebrow">Not mentioned</div>
          <div class="ac-score-main">
            <span v-if="isDashboardLoading" class="kpi-skeleton"></span>
            <template v-else>
              <span class="ac-score-value"><AnimatedNumber :value="acNotMentionedPages" :replay-key="dashboardNumberAnimationKey" /></span>
              <span class="ac-score-unit"><AnimatedNumber :value="acNotMentionedPagesPercent" :replay-key="dashboardNumberAnimationKey" />%</span>
            </template>
          </div>
          <div class="ac-score-meter" aria-hidden="true">
            <span class="ac-score-meter-fill" :style="{ width: acNotMentionedPagesPercent + '%' }"></span>
          </div>
          <div class="ac-score-label">Pages with no brand mention</div>
        </div>
      </div>

      <!-- Mention Rate Line Chart (only render when visible to avoid ECharts DOM error) -->
      <div v-if="visible && !isDashboardLoading && hasAcMentionRateData" class="chart-container chart-wide mention-rate-chart">
        <div class="mention-rate-chart-header">
          <div>
            <h4 class="chart-title">Mention rate development</h4>
            <p v-if="selectedDomain" class="mention-rate-chart-context">Filtered to {{ selectedDomain }}</p>
          </div>
          <div v-if="availableChartCompetitors.length > 0" class="domain-filter-menu competitor-chart-menu" ref="competitorChartMenuRef">
            <button
              type="button"
              class="domain-filter-trigger competitor-chart-trigger"
              :class="{ 'has-selection': selectedChartCompetitors.length > 0 }"
              aria-label="Add competitors to mention rate chart"
              aria-haspopup="menu"
              :aria-expanded="competitorChartMenuOpen"
              @click.stop="toggleCompetitorChartMenu"
            >
              <span class="competitor-chart-plus">+</span>
              <span class="domain-filter-label">{{ selectedChartCompetitors.length ? `${selectedChartCompetitors.length} Competitor${selectedChartCompetitors.length > 1 ? 's' : ''}` : 'Add Competitor' }}</span>
              <svg class="domain-filter-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                <path d="m6 9 6 6 6-6"/>
              </svg>
            </button>

            <Transition name="fade">
              <div v-if="competitorChartMenuOpen" class="user-dropdown action-menu-dropdown domain-dropdown competitor-chart-dropdown" @click.stop>
                <div class="action-menu-header">Plot competitors · {{ selectedChartCompetitors.length }}/5</div>
                <button
                  v-for="competitor in availableChartCompetitors"
                  :key="competitor.name"
                  type="button"
                  class="action-menu-option competitor-chart-option"
                  :class="{ selected: selectedChartCompetitors.includes(competitor.name), disabled: !selectedChartCompetitors.includes(competitor.name) && selectedChartCompetitors.length >= 5 }"
                  :disabled="!selectedChartCompetitors.includes(competitor.name) && selectedChartCompetitors.length >= 5"
                  @click="toggleChartCompetitor(competitor.name)"
                >
                  <span class="action-menu-option-label">{{ competitor.name }}</span>
                </button>
                <button
                  v-if="selectedChartCompetitors.length"
                  type="button"
                  class="action-menu-option competitor-chart-clear"
                  @click="clearChartCompetitors"
                >Clear competitors</button>
              </div>
            </Transition>
          </div>
        </div>
        <v-chart :key="'ac-rate-' + chartAnimationKey" class="chart" :option="acMentionRateLineOption" :init-options="chartInitOptions" autoresize />
      </div>

      <div v-if="!isDashboardLoading && acPlatformPerformance.length > 0" class="prompt-platform-card prompt-animated-section">
        <div class="prompt-platform-header">
          <h4 class="chart-title">Platform performance</h4>
          <span class="prompt-platform-subtitle">AI Visibility outcomes by AI platform</span>
        </div>
        <div class="prompt-platform-list">
          <div v-for="platform in acPlatformPerformance" :key="platform.key" class="prompt-platform-row">
            <div class="prompt-platform-identity">
              <span class="prompt-platform-logo-wrap">
                <svg v-if="platform.key === 'perplexity'" class="prompt-platform-logo" viewBox="0 0 28 36" fill="none" stroke="currentColor" stroke-miterlimit="10">
                  <path d="M23.566,1.398l-9.495,9.504h9.495V1.398v2.602V1.398Zm-9.496,9.504L4.574,1.398v9.504h9.496Zm-.021-10.902v36m9.517-15.596l-9.495-9.504v13.625l9.495,9.504v-13.625Zm-18.991,0l9.496-9.504v13.625l-9.496,9.504v-13.625ZM.5,10.9v13.57h4.074v-4.066l9.496-9.504H.5Zm13.57,0l9.495,9.504v4.066h4.075v-13.57h-13.57Z"/>
                </svg>
                <svg v-else-if="platform.key === 'openai'" class="prompt-platform-logo" viewBox="0 0 320 320" fill="currentColor">
                  <path d="m297.06 130.97c7.26-21.79 4.76-45.66-6.85-65.48-17.46-30.4-52.56-46.04-86.84-38.68-15.25-17.18-37.16-26.95-60.13-26.81-35.04-.08-66.13 22.48-76.91 55.82-22.51 4.61-41.94 18.7-53.31 38.67-17.59 30.32-13.58 68.54 9.92 94.54-7.26 21.79-4.76 45.66 6.85 65.48 17.46 30.4 52.56 46.04 86.84 38.68 15.24 17.18 37.16 26.95 60.13 26.8 35.06.09 66.16-22.49 76.94-55.86 22.51-4.61 41.94-18.7 53.31-38.67 17.57-30.32 13.55-68.51-9.94-94.51zm-120.28 168.11c-14.03.02-27.62-4.89-38.39-13.88.49-.26 1.34-.73 1.89-1.07l63.72-36.8c3.26-1.85 5.26-5.32 5.24-9.07v-89.83l26.93 15.55c.29.14.48.42.52.74v74.39c-.04 33.08-26.83 59.9-59.91 59.97zm-128.84-55.03c-7.03-12.14-9.56-26.37-7.15-40.18.47.28 1.3.79 1.89 1.13l63.72 36.8c3.23 1.89 7.23 1.89 10.47 0l77.79-44.92v31.1c.02.32-.13.63-.38.83l-64.41 37.19c-28.69 16.52-65.33 6.7-81.92-21.95zm-16.77-139.09c7-12.16 18.05-21.46 31.21-26.29 0 .55-.03 1.52-.03 2.2v73.61c-.02 3.74 1.98 7.21 5.23 9.06l77.79 44.91-26.93 15.55c-.27.18-.61.21-.91.08l-64.42-37.22c-28.63-16.58-38.45-53.21-21.95-81.89zm221.26 51.49-77.79-44.92 26.93-15.54c.27-.18.61-.21.91-.08l64.42 37.19c28.68 16.57 38.51 53.26 21.94 81.94-7.01 12.14-18.05 21.44-31.2 26.28v-75.81c.03-3.74-1.96-7.2-5.2-9.06zm26.8-40.34c-.47-.29-1.3-.79-1.89-1.13l-63.72-36.8c-3.23-1.89-7.23-1.89-10.47 0l-77.79 44.92v-31.1c-.02-.32.13-.63.38-.83l64.41-37.16c28.69-16.55 65.37-6.7 81.91 22 6.99 12.12 9.52 26.31 7.15 40.1zm-168.51 55.43-26.94-15.55c-.29-.14-.48-.42-.52-.74v-74.39c.02-33.12 26.89-59.96 60.01-59.94 14.01 0 27.57 4.92 38.34 13.88-.49.26-1.33.73-1.89 1.07l-63.72 36.8c-3.26 1.85-5.26 5.31-5.24 9.06l-.04 89.79zm14.63-31.54 34.65-20.01 34.65 20v40.01l-34.65 20-34.65-20z"/>
                </svg>
                <svg v-else-if="platform.key === 'grok'" class="prompt-platform-logo" viewBox="0 0 34 33" fill="currentColor">
                  <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436"/>
                  <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341"/>
                </svg>
                <svg v-else class="prompt-platform-logo" viewBox="0 0 65 65" fill="currentColor">
                  <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
                </svg>
              </span>
              <span>{{ platform.label }}</span>
            </div>
            <div class="prompt-platform-rate">
              <span><AnimatedNumber :value="platform.mentionRate" :replay-key="dashboardNumberAnimationKey" />%</span>
              <div class="prompt-platform-bar" aria-hidden="true">
                <span :style="{ width: platform.mentionRate + '%', background: platform.color }"></span>
              </div>
            </div>
            <div class="prompt-platform-metrics">
              <span><AnimatedNumber :value="platform.pageCount" :replay-key="dashboardNumberAnimationKey" /> pages</span>
              <span><AnimatedNumber :value="platform.mentionedCount" :replay-key="dashboardNumberAnimationKey" />/{{ platform.totalPrompts }} prompts</span>
            </div>
          </div>
        </div>
      </div>

      <!-- AC Cards Row: Cited Domains + Competitors (matching App.vue UI) -->
      <div v-if="!isDashboardLoading && hasAcMentionRateData" class="ac-dashboard-cards-row">
        <!-- Cited Domains Card -->
        <div v-if="hasAcCitedDomainsData" class="ac-cited-domains-card">
          <div class="ac-cited-domains-header">
            <svg class="ac-cited-domains-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <circle cx="12" cy="12" r="10"/>
              <path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>
            </svg>
            <span>Top 10 Domains</span>
          </div>
          <!-- Column headers (aligned with competitors: 208px total right-side) -->
          <div class="ac-table-header ac-domains-table-header">
            <span class="ac-table-header-spacer"></span>
            <span class="ac-table-header-label ac-table-col-citations-wide">Citations</span>
          </div>
          <div class="ac-cited-domains-list">
            <div v-for="(item, idx) in acPaginatedCitedDomains" :key="item.domain" class="ac-cited-domain-row">
              <span class="ac-cited-domain-rank">{{ acDashboardDomainsPage * AC_DASHBOARD_DOMAINS_PER_PAGE + idx + 1 }}</span>
              <img
                :src="`https://www.google.com/s2/favicons?domain=${item.domain}&sz=32`"
                :alt="item.domain"
                class="ac-cited-domain-favicon"
              />
              <span class="ac-cited-domain-name">{{ item.domain }}</span>
              <div class="ac-cited-domain-stats">
                <span class="ac-cited-domain-count">{{ item.count }}</span>
              </div>
            </div>
          </div>
          <!-- Pagination controls -->
          <div v-if="acDashboardDomainsTotalPages > 1" class="ac-cited-domains-pagination">
            <button
              class="ac-domains-page-btn"
              :disabled="acDashboardDomainsPage === 0"
              @click="acDashboardDomainsPage--"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="ac-domains-page-info">{{ acDashboardDomainsPage + 1 }} / {{ acDashboardDomainsTotalPages }}</span>
            <button
              class="ac-domains-page-btn"
              :disabled="acDashboardDomainsPage >= acDashboardDomainsTotalPages - 1"
              @click="acDashboardDomainsPage++"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </div>

        <!-- Competitors Card (or empty-state CTA when none tracked) -->
        <div v-if="!hasAcCompetitorsData" class="ac-result-empty-card ac-result-competitor-empty">
          <svg class="ac-result-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
            <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
            <circle cx="9" cy="7" r="4"/>
            <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>
          </svg>
          <div class="ac-result-empty-copy">
            <div class="ac-result-empty-title">No competitors tracked yet</div>
            <p>Add competitors in your next AI Visibility test to see how often they appear in responses and citations alongside your brand.</p>
          </div>
        </div>
        <div v-else class="ac-competitor-card">
          <div class="ac-competitor-header">
            <svg class="ac-competitor-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
              <circle cx="9" cy="7" r="4"/>
              <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>
            </svg>
            <span>Top 10 Competitors</span>
          </div>
          <!-- Column headers -->
          <div class="ac-table-header ac-competitor-table-header">
            <span class="ac-table-header-spacer"></span>
            <span class="ac-table-header-label ac-table-col-rate">Rate</span>
            <span class="ac-table-header-label ac-table-col-response">Responses</span>
            <span class="ac-table-header-label ac-table-col-citations">Citations</span>
          </div>
          <div class="ac-competitor-list">
            <div v-for="(comp, idx) in acPaginatedCompetitors" :key="comp.name" class="ac-competitor-row">
              <span class="ac-competitor-rank">{{ acDashboardCompetitorsPage * AC_DASHBOARD_COMPETITORS_PER_PAGE + idx + 1 }}</span>
              <span class="ac-competitor-name">{{ comp.name }}</span>
              <div class="ac-competitor-stats">
                <span class="recent-status-pill" :class="'pill-ci-' + getMentionRateBand(comp.mentionRate)">
                  {{ comp.mentionRate }}%
                </span>
                <span class="ac-competitor-stat" :class="{ 'has-mentions-green': comp.inBody > 0 }">
                  {{ comp.inBody }}
                </span>
                <span class="ac-competitor-stat" :class="{ 'has-mentions-blue': comp.inCitations > 0 }">
                  {{ comp.inCitations }}
                </span>
              </div>
            </div>
          </div>
          <!-- Pagination controls -->
          <div v-if="acDashboardCompetitorsTotalPages > 1" class="ac-competitor-pagination">
            <button
              class="ac-domains-page-btn"
              :disabled="acDashboardCompetitorsPage === 0"
              @click="acDashboardCompetitorsPage--"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="ac-domains-page-info">{{ acDashboardCompetitorsPage + 1 }} / {{ acDashboardCompetitorsTotalPages }}</span>
            <button
              class="ac-domains-page-btn"
              :disabled="acDashboardCompetitorsPage >= acDashboardCompetitorsTotalPages - 1"
              @click="acDashboardCompetitorsPage++"
            >
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </div>
      </div>

      <!-- Top AI Visibility pages (time-filtered) -->
      <div class="recent-tests-section">
        <div v-if="isDashboardLoading" class="tests-loading-placeholder"></div>
        <template v-else-if="topAcPages.length > 0">
          <div class="pages-list-heading">
            <h4 class="chart-title top-pages-title">Top 5 pages by mention rate</h4>
          </div>
          <div class="ac-page-table-header" aria-hidden="true">
            <span class="ac-page-heading-page">Page</span>
            <span class="ac-page-heading-runs">Last 5 Runs</span>
          </div>
          <div class="tests-list ac-page-list">
            <button
              v-for="page in paginatedTopAcPages"
              :key="page.test.id"
              type="button"
              class="recent-test-item ac-page-item prompt-clickable-row"
              :title="`Open result for: ${page.test.name}`"
              @click="selectAcPageRow(page)"
            >
              <div class="recent-test-header ac-page-row">
                <div class="recent-test-info ac-page-info">
                  <span class="recent-test-name">{{ page.test.name }}</span>
                  <span class="recent-test-sub">
                    {{ formatPromptPerformanceUrl(page.test.url) }}<template v-if="getMarketContextLabel(page.test)"> · {{ getMarketContextLabel(page.test) }}</template>
                  </span>
                </div>
                <div class="recent-test-actions ac-page-actions flex items-center gap-2 shrink-0">
                  <span class="ac-page-history-pill" :aria-label="getAcPageHistoryLabel(page)">
                    <template v-for="(slot, idx) in page.historySlots" :key="idx">
                      <span v-if="idx > 0" class="prompt-history-separator" aria-hidden="true"></span>
                      <span
                        class="ac-page-history-mark"
                        :class="[slot.mentionRate == null ? 'empty' : getMentionRatePillClass(slot.mentionRate)]"
                        :title="getAcPageSlotTitle(slot)"
                      >{{ slot.mentionRate == null ? '·' : `${slot.mentionRate}%` }}</span>
                    </template>
                  </span>
                </div>
              </div>
            </button>
          </div>
          <div v-if="topAcPagesTotalPages > 1" class="tests-pagination">
            <button class="tests-page-btn" :disabled="topAcPagesPage === 0" @click="topAcPagesPage--">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="tests-page-info">{{ topAcPagesPage + 1 }} / {{ topAcPagesTotalPages }}</span>
            <button class="tests-page-btn" :disabled="topAcPagesPage >= topAcPagesTotalPages - 1" @click="topAcPagesPage++">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </template>
        <div v-else class="tests-empty-state">
          No pages with a positive mention rate in the last {{ selectedTimeRange }} days for the selected filters.
        </div>
      </div>

      <!-- Lowest AI Visibility pages (time-filtered) -->
      <div class="recent-tests-section lowest-pages-section">
        <div v-if="isDashboardLoading" class="tests-loading-placeholder"></div>
        <template v-else-if="lowestAcPages.length > 0">
          <div class="pages-list-heading">
            <h4 class="chart-title top-pages-title">Pages with lowest mention rate</h4>
          </div>
          <div class="ac-page-table-header" aria-hidden="true">
            <span class="ac-page-heading-page">Page</span>
            <span class="ac-page-heading-runs">Last 5 Runs</span>
          </div>
          <div class="tests-list ac-page-list">
            <button
              v-for="page in paginatedLowestAcPages"
              :key="page.test.id"
              type="button"
              class="recent-test-item ac-page-item prompt-clickable-row"
              :title="`Open result for: ${page.test.name}`"
              @click="selectAcPageRow(page)"
            >
              <div class="recent-test-header ac-page-row">
                <div class="recent-test-info ac-page-info">
                  <span class="recent-test-name">{{ page.test.name }}</span>
                  <span class="recent-test-sub">
                    {{ formatPromptPerformanceUrl(page.test.url) }}<template v-if="getMarketContextLabel(page.test)"> · {{ getMarketContextLabel(page.test) }}</template>
                  </span>
                </div>
                <div class="recent-test-actions ac-page-actions flex items-center gap-2 shrink-0">
                  <span class="ac-page-history-pill" :aria-label="getAcPageHistoryLabel(page)">
                    <template v-for="(slot, idx) in page.historySlots" :key="idx">
                      <span v-if="idx > 0" class="prompt-history-separator" aria-hidden="true"></span>
                      <span
                        class="ac-page-history-mark"
                        :class="[slot.mentionRate == null ? 'empty' : getMentionRatePillClass(slot.mentionRate)]"
                        :title="getAcPageSlotTitle(slot)"
                      >{{ slot.mentionRate == null ? '·' : `${slot.mentionRate}%` }}</span>
                    </template>
                  </span>
                </div>
              </div>
            </button>
          </div>
          <div v-if="lowestAcPagesTotalPages > 1" class="tests-pagination">
            <button class="tests-page-btn" :disabled="lowestAcPagesPage === 0" @click="lowestAcPagesPage--">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="tests-page-info">{{ lowestAcPagesPage + 1 }} / {{ lowestAcPagesTotalPages }}</span>
            <button class="tests-page-btn" :disabled="lowestAcPagesPage >= lowestAcPagesTotalPages - 1" @click="lowestAcPagesPage++">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </template>
        <div v-else class="tests-empty-state">
          No lower-performing pages remain after the top pages are excluded for the selected filters.
        </div>
      </div>

      <div class="recent-tests-section ac-run-log-section">
        <div v-if="activityRunsLoading && recentAcRuns.length === 0" class="tests-loading-placeholder"></div>
        <template v-else-if="recentAcRuns.length > 0">
          <div class="pages-list-heading">
            <h4 class="chart-title top-pages-title">Recent AI Visibility runs</h4>
          </div>
          <div class="ac-page-table-header" aria-hidden="true">
            <span class="ac-page-heading-page">Run</span>
            <span class="ac-page-heading-runs">Result</span>
          </div>
          <div class="tests-list ac-page-list">
            <button
              v-for="run in paginatedRecentAcRuns"
              :key="run.activity_id"
              type="button"
              class="recent-test-item ac-page-item prompt-clickable-row"
              :class="{ 'activity-run-row-disabled': !activityRunCanOpen(run) }"
              :aria-disabled="!activityRunCanOpen(run)"
              :title="activityRunCanOpen(run) ? `Open result for: ${activityRunTitle(run)}` : activityRunTitle(run)"
              @click="selectActivityRun(run)"
            >
              <div class="recent-test-header ac-page-row">
                <div class="recent-test-info ac-page-info">
                  <span class="recent-test-name">{{ activityRunTitle(run) }}</span>
                  <span class="recent-test-sub">
                    {{ activityRunSubtitle(run, 'AI Visibility') }}
                  </span>
                </div>
                <div class="recent-test-actions ac-page-actions flex items-center gap-2 shrink-0">
                  <span class="activity-source-pill" :class="activitySourcePillClass(run.source)">
                    {{ sourceLabel(run.source) }}
                  </span>
                  <span class="recent-status-pill" :class="activityRunPillClass(run, 'ac')">
                    {{ activityRunSignalLabel(run, 'ac') }}
                  </span>
                </div>
              </div>
            </button>
          </div>
          <div v-if="recentAcRunsTotalPages > 1" class="tests-pagination">
            <button class="tests-page-btn" :disabled="recentAcRunsPage === 0" @click="recentAcRunsPage--">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="tests-page-info">{{ recentAcRunsPage + 1 }} / {{ recentAcRunsTotalPages }}</span>
            <button class="tests-page-btn" :disabled="recentAcRunsPage >= recentAcRunsTotalPages - 1" @click="recentAcRunsPage++">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </template>
        <div v-else-if="activityRunsError" class="tests-empty-state">{{ activityRunsError }}</div>
        <div v-else class="tests-empty-state">No recent AI Visibility runs for the selected filters.</div>
      </div>
    </div>

    <!-- ═══════════════════════════════════════════════════════════════════════ -->
    <!-- CI BLOCK: Stats + Chart + Recent Tests                                  -->
    <!-- ═══════════════════════════════════════════════════════════════════════ -->
    <div v-show="dashboardView === 'ci'" class="dashboard-block">
      <!-- Stats Row -->
      <div class="prompt-score-grid ci-score-grid">
        <div class="prompt-score-card prompt-score-card-total ci-score-card-total">
          <div class="prompt-score-card-eyebrow">Pages Analysed</div>
          <div class="prompt-score-main">
            <span v-if="isDashboardLoading" class="kpi-skeleton"></span>
            <template v-else>
              <span class="prompt-score-value"><AnimatedNumber :value="ciTotal" :replay-key="dashboardNumberAnimationKey" /></span>
              <span class="prompt-score-unit">tracked</span>
            </template>
          </div>
          <div class="prompt-score-label">Across selected filters</div>
        </div>
        <div class="prompt-score-card prompt-score-card-mentioned ci-score-card-strong">
          <div class="prompt-score-card-eyebrow">Strong</div>
          <div class="prompt-score-main">
            <span v-if="isDashboardLoading" class="kpi-skeleton"></span>
            <template v-else>
              <span class="prompt-score-value"><AnimatedNumber :value="ciStrong" :replay-key="dashboardNumberAnimationKey" /></span>
              <span class="prompt-score-unit"><AnimatedNumber :value="ciStrongPercent" :replay-key="dashboardNumberAnimationKey" />%</span>
            </template>
          </div>
          <div class="prompt-score-meter" aria-hidden="true">
            <span class="prompt-score-meter-fill" :style="{ width: ciStrongPercent + '%' }"></span>
          </div>
          <div class="prompt-score-label">Pages passing content checks</div>
        </div>
        <div class="prompt-score-card prompt-score-card-not-mentioned ci-score-card-needs-work">
          <div class="prompt-score-card-eyebrow">Needs Improvement</div>
          <div class="prompt-score-main">
            <span v-if="isDashboardLoading" class="kpi-skeleton"></span>
            <template v-else>
              <span class="prompt-score-value"><AnimatedNumber :value="ciGoodAndBelow" :replay-key="dashboardNumberAnimationKey" /></span>
              <span class="prompt-score-unit"><AnimatedNumber :value="ciNeedsImprovementPercent" :replay-key="dashboardNumberAnimationKey" />%</span>
            </template>
          </div>
          <div class="prompt-score-meter" aria-hidden="true">
            <span class="prompt-score-meter-fill" :style="{ width: ciNeedsImprovementPercent + '%' }"></span>
          </div>
          <div class="prompt-score-label">Pages needing attention</div>
        </div>
      </div>

      <!-- Stacked Bar Chart -->
      <div
        v-if="!isDashboardLoading && ciTotal > 0"
        :key="'ci-stacked-' + chartAnimationKey"
        class="stacked-bar-container"
      >
        <div class="stacked-bar">
          <div
            class="stacked-segment segment-pass"
            :style="{ width: ciStrongPercent + '%' }"
            :title="`Strong: ${ciStrong} (${ciStrongPercent}%)`"
          ></div>
          <div
            class="stacked-segment segment-warn"
            :style="{ width: ciNeedsImprovementPercent + '%' }"
            :title="`Needs Improvement: ${ciGoodAndBelow} (${ciNeedsImprovementPercent}%)`"
          ></div>
        </div>
        <div class="stacked-bar-legend">
          <span class="legend-item"><span class="legend-dot dot-pass"></span> Strong {{ ciStrongPercent }}%</span>
          <span class="legend-item"><span class="legend-dot dot-warn"></span> Needs Improvement {{ ciNeedsImprovementPercent }}%</span>
        </div>
      </div>

      <!-- CI Charts: Nightingale + Area (only render when visible) -->
      <div v-if="isDashboardLoading" class="charts-loading-placeholder"></div>
      <div v-else-if="visible && hasCiChartData" class="charts-row">
        <div class="chart-container">
          <h4 class="chart-title">Content score spread</h4>
          <v-chart :key="'ci-nightingale-' + chartAnimationKey" class="chart" :option="ciNightingaleOption" :init-options="chartInitOptions" autoresize />
        </div>
        <div class="chart-container chart-wide">
          <h4 class="chart-title">{{ selectedTimeRange }}-Day Development</h4>
          <v-chart :key="'ci-area-' + chartAnimationKey" class="chart" :option="ciAreaOption" :init-options="chartInitOptions" autoresize />
        </div>
      </div>
      <!-- Empty state for CI charts -->
      <div v-else class="charts-empty-state">
        No content analysis data in the last {{ selectedTimeRange }} days
      </div>

      <div class="prompt-insight-cards-row ci-insight-cards-row">
        <div v-if="latestContentTrends.length > 0" class="ac-competitor-card prompt-insight-card ci-insight-card">
          <div class="ac-competitor-header">
            <svg class="ac-competitor-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M3 17l6-6 4 4 8-8"/>
              <path d="M14 7h7v7"/>
            </svg>
            <span>Latest Content Trends</span>
          </div>
          <div class="ci-insight-table-header"><span>Trend</span></div>
          <div class="ac-competitor-list">
            <button
              v-for="row in paginatedLatestContentTrends"
              :key="row.id"
              type="button"
              class="ac-competitor-row prompt-insight-row ci-insight-row prompt-clickable-row"
              :title="`Open trend: ${row.topic}`"
              @click="selectCiTrendRow(row)"
            >
              <span class="ci-insight-main">
                <span class="ci-insight-title-line">
                  <span class="ci-insight-title">{{ row.label || row.topic }}</span>
                </span>
                <span class="recent-test-sub ci-insight-page">{{ getHostname(row.test.url) }}</span>
              </span>
            </button>
          </div>
          <div v-if="latestContentTrendsTotalPages > 1" class="ac-competitor-pagination">
            <button class="ac-domains-page-btn" :disabled="ciTrendsPage === 0" @click="ciTrendsPage--">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="ac-domains-page-info">{{ ciTrendsPage + 1 }} / {{ latestContentTrendsTotalPages }}</span>
            <button class="ac-domains-page-btn" :disabled="ciTrendsPage >= latestContentTrendsTotalPages - 1" @click="ciTrendsPage++">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </div>
        <div v-else class="ac-result-empty-card">
          <svg class="ac-result-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 17l6-6 4 4 8-8"/><path d="M14 7h7v7"/></svg>
          <div class="ac-result-empty-copy"><div class="ac-result-empty-title">No content trends yet</div><p>No trend data matches the selected filters.</p></div>
        </div>

        <div v-if="latestContentGaps.length > 0" class="ac-competitor-card prompt-insight-card ci-insight-card">
          <div class="ac-competitor-header">
            <svg class="ac-competitor-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
              <path d="M4 6h10"/>
              <path d="M4 12h7"/>
              <path d="M4 18h9"/>
              <path d="M17 10v8"/>
              <path d="M13 14h8"/>
            </svg>
            <span>Content Gaps</span>
          </div>
          <div class="ci-insight-table-header"><span>Recommendation</span></div>
          <div class="ac-competitor-list">
            <button
              v-for="row in paginatedLatestContentGaps"
              :key="row.id"
              type="button"
              class="ac-competitor-row prompt-insight-row ci-insight-row prompt-clickable-row"
              :title="`Open recommendation: ${row.recommendation}`"
              @click="selectCiGapRow(row)"
            >
              <span class="ci-insight-main">
                <span class="ci-insight-title-line">
                  <span class="ci-insight-title">{{ row.label }}</span>
                </span>
                <span class="recent-test-sub ci-insight-page">{{ getHostname(row.test.url) }}</span>
              </span>
            </button>
          </div>
          <div v-if="latestContentGapsTotalPages > 1" class="ac-competitor-pagination">
            <button class="ac-domains-page-btn" :disabled="ciGapsPage === 0" @click="ciGapsPage--">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="ac-domains-page-info">{{ ciGapsPage + 1 }} / {{ latestContentGapsTotalPages }}</span>
            <button class="ac-domains-page-btn" :disabled="ciGapsPage >= latestContentGapsTotalPages - 1" @click="ciGapsPage++">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </div>
        <div v-else class="ac-result-empty-card">
          <svg class="ac-result-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/></svg>
          <div class="ac-result-empty-copy"><div class="ac-result-empty-title">No content gaps yet</div><p>No recommendations match the selected filters.</p></div>
        </div>
      </div>

      <div v-if="ciPagesByScore.length > 0" class="ci-score-tables-row">
        <div class="recent-tests-section ci-tests-section ci-score-table-section">
          <div class="pages-list-heading"><h4 class="chart-title top-pages-title">Pages with highest content score</h4></div>
          <div class="ci-test-table-header" aria-hidden="true"><span class="ci-test-heading-page">Page</span><span class="ci-test-heading-status">Last 5 Runs</span></div>
          <div class="tests-list ci-test-list">
            <button v-for="row in paginatedTopCiPages" :key="row.test.id" type="button" class="recent-test-item ci-test-item prompt-clickable-row" @click="selectCiScoreRow(row)">
              <div class="recent-test-header ci-test-row"><div class="recent-test-info ci-test-info"><span class="recent-test-name">{{ row.test.name }}</span><span class="recent-test-sub">{{ getHostname(row.test.url) }} · Content Intelligence</span></div><div class="recent-test-actions ci-test-actions flex items-center gap-2 shrink-0"><span class="ci-history-pill" :aria-label="getCiPageHistoryLabel(row)"><template v-for="(slot, idx) in row.historySlots" :key="idx"><span v-if="idx > 0" class="prompt-history-separator" aria-hidden="true"></span><span class="ci-history-mark" :class="getCiBandPillClass(slot.band)">{{ getCompactBandLabel(slot.band) }}</span></template></span></div></div>
            </button>
          </div>
          <div v-if="topCiPagesTotalPages > 1" class="tests-pagination"><button class="tests-page-btn" :disabled="topCiPagesPage === 0" @click="topCiPagesPage--"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg></button><span class="tests-page-info">{{ topCiPagesPage + 1 }} / {{ topCiPagesTotalPages }}</span><button class="tests-page-btn" :disabled="topCiPagesPage >= topCiPagesTotalPages - 1" @click="topCiPagesPage++"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg></button></div>
        </div>

        <div class="recent-tests-section ci-tests-section ci-score-table-section">
          <div class="pages-list-heading"><h4 class="chart-title top-pages-title">Pages with lowest content score</h4></div>
          <div class="ci-test-table-header" aria-hidden="true"><span class="ci-test-heading-page">Page</span><span class="ci-test-heading-status">Last 5 Runs</span></div>
          <div class="tests-list ci-test-list">
            <button v-for="row in paginatedLowestCiPages" :key="row.test.id" type="button" class="recent-test-item ci-test-item prompt-clickable-row" @click="selectCiScoreRow(row)">
              <div class="recent-test-header ci-test-row"><div class="recent-test-info ci-test-info"><span class="recent-test-name">{{ row.test.name }}</span><span class="recent-test-sub">{{ getHostname(row.test.url) }} · Content Intelligence</span></div><div class="recent-test-actions ci-test-actions flex items-center gap-2 shrink-0"><span class="ci-history-pill" :aria-label="getCiPageHistoryLabel(row)"><template v-for="(slot, idx) in row.historySlots" :key="idx"><span v-if="idx > 0" class="prompt-history-separator" aria-hidden="true"></span><span class="ci-history-mark" :class="getCiBandPillClass(slot.band)">{{ getCompactBandLabel(slot.band) }}</span></template></span></div></div>
            </button>
          </div>
          <div v-if="lowestCiPagesTotalPages > 1" class="tests-pagination"><button class="tests-page-btn" :disabled="lowestCiPagesPage === 0" @click="lowestCiPagesPage--"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg></button><span class="tests-page-info">{{ lowestCiPagesPage + 1 }} / {{ lowestCiPagesTotalPages }}</span><button class="tests-page-btn" :disabled="lowestCiPagesPage >= lowestCiPagesTotalPages - 1" @click="lowestCiPagesPage++"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg></button></div>
        </div>
      </div>

      <div class="recent-tests-section ci-tests-section ci-run-log-section">
        <div v-if="activityRunsLoading && recentCiRuns.length === 0" class="tests-loading-placeholder"></div>
        <template v-else-if="recentCiRuns.length > 0">
          <div class="pages-list-heading"><h4 class="chart-title top-pages-title">Recent Content Intelligence runs</h4></div>
          <div class="ci-test-table-header" aria-hidden="true">
            <span class="ci-test-heading-page">Run</span>
            <span class="ci-test-heading-status">Result</span>
          </div>
          <div class="tests-list ci-test-list">
            <button
              v-for="run in paginatedRecentCiRuns"
              :key="run.activity_id"
              type="button"
              class="recent-test-item ci-test-item prompt-clickable-row"
              :class="{ 'activity-run-row-disabled': !activityRunCanOpen(run) }"
              :aria-disabled="!activityRunCanOpen(run)"
              :title="activityRunCanOpen(run) ? `Open result for: ${activityRunTitle(run)}` : activityRunTitle(run)"
              @click="selectActivityRun(run)"
            >
              <div class="recent-test-header ci-test-row">
                <div class="recent-test-info ci-test-info">
                  <span class="recent-test-name">{{ activityRunTitle(run) }}</span>
                  <span class="recent-test-sub">{{ activityRunSubtitle(run, 'Content Intelligence') }}</span>
                </div>
                <div class="recent-test-actions ci-test-actions flex items-center gap-2 shrink-0">
                  <span class="activity-source-pill" :class="activitySourcePillClass(run.source)">
                    {{ sourceLabel(run.source) }}
                  </span>
                  <span class="recent-status-pill" :class="activityRunPillClass(run, 'ci')">
                    {{ activityRunSignalLabel(run, 'ci') }}
                  </span>
                </div>
              </div>
            </button>
          </div>
          <div v-if="recentCiRunsTotalPages > 1" class="tests-pagination">
            <button class="tests-page-btn" :disabled="recentCiRunsPage === 0" @click="recentCiRunsPage--">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
            </button>
            <span class="tests-page-info">{{ recentCiRunsPage + 1 }} / {{ recentCiRunsTotalPages }}</span>
            <button class="tests-page-btn" :disabled="recentCiRunsPage >= recentCiRunsTotalPages - 1" @click="recentCiRunsPage++">
              <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
            </button>
          </div>
        </template>
        <div v-else-if="activityRunsError" class="tests-empty-state">{{ activityRunsError }}</div>
        <div v-else class="tests-empty-state">No recent Content Intelligence runs for the selected filters.</div>
      </div>

    </div>

    <!-- ═══════════════════════════════════════════════════════════════════════ -->
    <!-- PROMPT PERFORMANCE BLOCK: Prompt-level AC aggregation                    -->
    <!-- ═══════════════════════════════════════════════════════════════════════ -->
    <div v-show="dashboardView === 'prompts'" class="dashboard-block prompt-performance-block">
      <div class="recent-tests-section prompt-performance-section">
        <div v-if="isDashboardLoading" class="tests-loading-placeholder"></div>
        <template v-else>
          <div class="prompt-score-grid prompt-animated-section">
            <div class="prompt-score-card prompt-score-card-total">
              <div class="prompt-score-card-eyebrow">Total prompts</div>
              <div class="prompt-score-main">
                <span class="prompt-score-value"><AnimatedNumber :value="promptPerformanceTotalPrompts" :replay-key="dashboardNumberAnimationKey" /></span>
                <span class="prompt-score-unit">tracked</span>
              </div>
              <div class="prompt-score-label">Across selected filters</div>
            </div>
            <div class="prompt-score-card prompt-score-card-mentioned">
              <div class="prompt-score-card-eyebrow">Mentioned</div>
              <div class="prompt-score-main">
                <span class="prompt-score-value"><AnimatedNumber :value="promptPerformanceMentionedPrompts" :replay-key="dashboardNumberAnimationKey" /></span>
                <span class="prompt-score-unit"><AnimatedNumber :value="promptPerformanceMentionedPercent" :replay-key="dashboardNumberAnimationKey" />%</span>
              </div>
              <div class="prompt-score-meter" aria-hidden="true">
                <span class="prompt-score-meter-fill" :style="{ width: promptPerformanceMentionedPercent + '%' }"></span>
              </div>
              <div class="prompt-score-label">Prompts surfacing your brand</div>
            </div>
            <div class="prompt-score-card prompt-score-card-not-mentioned">
              <div class="prompt-score-card-eyebrow">Not mentioned</div>
              <div class="prompt-score-main">
                <span class="prompt-score-value"><AnimatedNumber :value="promptPerformanceNotMentionedPrompts" :replay-key="dashboardNumberAnimationKey" /></span>
                <span class="prompt-score-unit"><AnimatedNumber :value="promptPerformanceNotMentionedPercent" :replay-key="dashboardNumberAnimationKey" />%</span>
              </div>
              <div class="prompt-score-meter" aria-hidden="true">
                <span class="prompt-score-meter-fill" :style="{ width: promptPerformanceNotMentionedPercent + '%' }"></span>
              </div>
              <div class="prompt-score-label">Prompts with no brand mention</div>
            </div>
          </div>

          <div v-if="promptPerformanceBaseRows.length > 0" class="prompt-signal-filter-grid prompt-animated-section" aria-label="Filter prompt performance by AI Visibility signal">
            <button
              v-for="signal in PROMPT_SIGNAL_DEFS"
              :key="signal.key"
              type="button"
              :class="[
                'ac-stat-card',
                signal.cardClass,
                { 'ac-stat-clickable': promptSignalStats[signal.key] > 0 },
                { 'ac-stat-selected': promptSignalFilter === signal.key },
                { 'ac-stat-empty': promptSignalStats[signal.key] === 0 }
              ]"
              :disabled="promptSignalStats[signal.key] === 0"
              @click="togglePromptSignalFilter(signal.key)"
            >
              <div class="ac-stat-value"><AnimatedNumber :value="promptSignalStats[signal.key]" :replay-key="dashboardNumberAnimationKey" /></div>
              <div class="ac-stat-label">{{ signal.label }}</div>
            </button>
          </div>

          <div v-if="visible && hasPromptChartData" :key="'prompt-charts-' + chartAnimationKey" class="charts-row prompt-animated-section">
            <div class="chart-container">
              <h4 class="chart-title">Mention types spread</h4>
              <v-chart :key="'prompt-nightingale-' + chartAnimationKey" class="chart" :option="promptNightingaleOption" :init-options="chartInitOptions" autoresize />
            </div>
            <div class="chart-container chart-wide">
              <h4 class="chart-title">{{ selectedTimeRange }}-Day Development</h4>
              <v-chart :key="'prompt-area-' + chartAnimationKey" class="chart" :option="promptAreaOption" :init-options="chartInitOptions" autoresize />
            </div>
          </div>
          <div v-else-if="promptPerformanceRows.length > 0" class="charts-empty-state prompt-animated-section">
            No prompt-level mention type data for the selected filters.
          </div>

          <template v-if="promptPerformanceRows.length > 0">
            <div class="prompt-insight-cards-row prompt-animated-section">
              <div v-if="bestPerformingPrompts.length > 0" class="ac-competitor-card prompt-insight-card">
                <div class="ac-competitor-header">
                  <svg class="ac-competitor-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <path d="M3 17l6-6 4 4 8-8"/>
                    <path d="M14 7h7v7"/>
                  </svg>
                  <span>Best Performing Prompts</span>
                </div>
                <div class="ac-table-header ac-competitor-table-header prompt-insight-table-header">
                  <span class="ac-table-header-spacer"></span>
                  <span class="ac-table-header-label ac-table-col-rate">Rate</span>
                  <span class="ac-table-header-label ac-table-col-response">Responses</span>
                  <span class="ac-table-header-label ac-table-col-citations">Citations</span>
                </div>
                <div class="ac-competitor-list">
                  <button
                    v-for="(row, idx) in paginatedBestPerformingPrompts"
                    :key="row.id"
                    type="button"
                    class="ac-competitor-row prompt-insight-row prompt-clickable-row"
                    :title="`Open result for: ${row.prompt}`"
                    @click="selectPromptPerformanceRow(row)"
                  >
                    <span class="ac-competitor-rank">{{ bestPromptsPage * PROMPT_INSIGHTS_PER_PAGE + idx + 1 }}</span>
                    <span class="ac-competitor-name prompt-insight-name">{{ row.prompt }}</span>
                    <div class="ac-competitor-stats">
                      <span class="recent-status-pill" :class="getMentionRatePillClass(row.mentionRate)">{{ row.mentionRate }}%</span>
                      <span class="ac-competitor-stat" :class="{ 'has-mentions-green': row.brandInBodyCount > 0 }">{{ row.brandInBodyCount }}</span>
                      <span class="ac-competitor-stat" :class="{ 'has-mentions-blue': row.brandInCitationsCount > 0 }">{{ row.brandInCitationsCount }}</span>
                    </div>
                  </button>
                </div>
                <div v-if="bestPerformingPromptsTotalPages > 1" class="ac-competitor-pagination">
                  <button class="ac-domains-page-btn" :disabled="bestPromptsPage === 0" @click="bestPromptsPage--">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
                  </button>
                  <span class="ac-domains-page-info">{{ bestPromptsPage + 1 }} / {{ bestPerformingPromptsTotalPages }}</span>
                  <button class="ac-domains-page-btn" :disabled="bestPromptsPage >= bestPerformingPromptsTotalPages - 1" @click="bestPromptsPage++">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
                  </button>
                </div>
              </div>
              <div v-else class="ac-result-empty-card">
                <svg class="ac-result-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M3 17l6-6 4 4 8-8"/>
                  <path d="M14 7h7v7"/>
                </svg>
                <div class="ac-result-empty-copy">
                  <div class="ac-result-empty-title">No best-performing prompts yet</div>
                  <p>No prompts have a positive mention rate for the selected filters.</p>
                </div>
              </div>

              <div v-if="topCompetitorPrompts.length > 0" class="ac-competitor-card prompt-insight-card">
                <div class="ac-competitor-header">
                  <svg class="ac-competitor-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                    <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
                    <circle cx="9" cy="7" r="4"/>
                    <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>
                  </svg>
                  <span>Top Competitor Prompts</span>
                </div>
                <div class="ac-table-header ac-competitor-table-header prompt-insight-table-header">
                  <span class="ac-table-header-spacer"></span>
                  <span class="ac-table-header-label ac-table-col-rate">Rate</span>
                  <span class="ac-table-header-label ac-table-col-response">Responses</span>
                  <span class="ac-table-header-label ac-table-col-citations">Citations</span>
                </div>
                <div class="ac-competitor-list">
                  <button
                    v-for="(row, idx) in paginatedTopCompetitorPrompts"
                    :key="row.id"
                    type="button"
                    class="ac-competitor-row prompt-insight-row prompt-clickable-row"
                    :title="`Open result for: ${row.prompt}`"
                    @click="selectPromptPerformanceRow(row)"
                  >
                    <span class="ac-competitor-rank">{{ competitorPromptsPage * PROMPT_INSIGHTS_PER_PAGE + idx + 1 }}</span>
                    <span class="ac-competitor-name prompt-insight-name">{{ row.prompt }}</span>
                    <div class="ac-competitor-stats">
                      <span class="recent-status-pill" :class="getMentionRatePillClass(row.competitorMentionRate)">{{ row.competitorMentionRate }}%</span>
                      <span class="ac-competitor-stat" :class="{ 'has-mentions-green': row.competitorInBodyCount > 0 }">{{ row.competitorInBodyCount }}</span>
                      <span class="ac-competitor-stat" :class="{ 'has-mentions-blue': row.competitorInCitationsCount > 0 }">{{ row.competitorInCitationsCount }}</span>
                    </div>
                  </button>
                </div>
                <div v-if="topCompetitorPromptsTotalPages > 1" class="ac-competitor-pagination">
                  <button class="ac-domains-page-btn" :disabled="competitorPromptsPage === 0" @click="competitorPromptsPage--">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
                  </button>
                  <span class="ac-domains-page-info">{{ competitorPromptsPage + 1 }} / {{ topCompetitorPromptsTotalPages }}</span>
                  <button class="ac-domains-page-btn" :disabled="competitorPromptsPage >= topCompetitorPromptsTotalPages - 1" @click="competitorPromptsPage++">
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
                  </button>
                </div>
              </div>
              <div v-else class="ac-result-empty-card ac-result-competitor-empty">
                <svg class="ac-result-empty-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                  <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
                  <circle cx="9" cy="7" r="4"/>
                  <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>
                </svg>
                <div class="ac-result-empty-copy">
                  <div class="ac-result-empty-title">No competitor prompts yet</div>
                  <p>Add competitors in your next AI Visibility test to see which prompts surface them most often.</p>
                </div>
              </div>
            </div>

            <div class="prompt-performance-table-wrap prompt-animated-section">
            <div class="prompt-performance-table-heading">
              <h4 class="chart-title">MOST RECENT PROMPTS</h4>
            </div>
            <div class="prompt-performance-table-header" aria-hidden="true">
              <span class="prompt-table-heading-prompt">Prompt</span>
              <span class="prompt-table-heading-types">Mention Types</span>
              <span class="prompt-table-heading-runs">Last 5 Runs</span>
            </div>
            <div class="tests-list prompt-performance-list">
              <button
                v-for="row in paginatedPromptPerformanceRows"
                :key="row.id"
                type="button"
                class="recent-test-item prompt-performance-item prompt-clickable-row"
                :title="`Open result for: ${row.prompt}`"
                @click="selectPromptPerformanceRow(row)"
              >
                <div class="recent-test-header prompt-performance-row">
                  <div class="recent-test-info prompt-performance-info">
                    <span class="recent-test-name prompt-performance-prompt">{{ row.prompt }}</span>
                    <span class="recent-test-sub">
                      {{ row.test.name }} · {{ formatPromptPerformanceUrl(row.url) }}
                    </span>
                  </div>

                  <div class="prompt-performance-meta">
                    <span class="prompt-signal-matrix" aria-label="AI Visibility signal matches">
                      <span
                        v-for="signal in PROMPT_SIGNAL_DEFS"
                        :key="signal.key"
                        class="prompt-signal-chip"
                        :class="[
                          signal.chipClass,
                          {
                            'is-active': row.signalMatches[signal.key],
                            'is-muted': !row.signalMatches[signal.key],
                            'is-selected': promptSignalFilter === signal.key && row.signalMatches[signal.key]
                          }
                        ]"
                      >{{ signal.label }}</span>
                    </span>
                  </div>

                  <div class="recent-test-actions prompt-performance-actions flex items-center gap-2 shrink-0">
                    <span class="prompt-history-pill" :aria-label="getPromptHistoryLabel(row)">
                      <template v-for="(slot, idx) in row.historySlots" :key="idx">
                        <span v-if="idx > 0" class="prompt-history-separator" aria-hidden="true"></span>
                        <span
                          class="prompt-history-mark"
                          :class="`status-${slot.status}`"
                          :title="getPromptSlotTitle(slot)"
                        >{{ getPromptSlotSymbol(slot.status) }}</span>
                      </template>
                    </span>
                  </div>
                </div>
              </button>
            </div>
            </div>
            <div v-if="promptPerformanceTotalPages > 1" class="tests-pagination">
              <button
                class="tests-page-btn"
                :disabled="promptPerformancePage === 0"
                @click="promptPerformancePage--"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
              </button>
              <span class="tests-page-info">{{ promptPerformancePage + 1 }} / {{ promptPerformanceTotalPages }}</span>
              <button
                class="tests-page-btn"
                :disabled="promptPerformancePage >= promptPerformanceTotalPages - 1"
                @click="promptPerformancePage++"
              >
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
              </button>
            </div>
          </template>
          <div v-else class="tests-empty-state">
            {{ promptPerformanceBaseRows.length > 0 ? 'No prompts match the selected AI Visibility signal' : `No prompt results in the last ${selectedTimeRange} days` }}
          </div>
        </template>
      </div>
    </div>

    <!-- Delete tag confirmation dialog (global purge across all tests) -->
    <Teleport to="body">
      <Transition name="fade">
        <div v-if="deleteTagConfirm" class="delete-dialog-overlay" @click.self="deleteTagConfirm = null">
          <div class="delete-dialog">
            <button class="delete-dialog-close" @click="deleteTagConfirm = null" aria-label="Close">
              <X :size="16" />
            </button>
            <div class="delete-dialog-content">
              <p>
                Remove the tag <strong>"{{ deleteTagConfirm }}"</strong> from
                <strong>{{ testsWithTag(deleteTagConfirm) }}</strong>
                test{{ testsWithTag(deleteTagConfirm) === 1 ? '' : 's' }}? This action cannot be undone.
              </p>
              <button class="delete-dialog-confirm" @click="executeDeleteTag">
                Remove tag
              </button>
            </div>
          </div>
        </div>
      </Transition>
    </Teleport>

  </div>
</template>

<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { Trash2, X } from 'lucide-vue-next'
import type { ITest } from '@/types/test/ITest'
import { normalizeBand, scoreToBand, statusDisplayLabel, visibilityRateToBand } from '@/lib/ciBands'
import { getDomainFromUrl } from '@/lib/url'
import { formatMarketContext } from '@/lib/marketOptions'
import type { TestTemplate } from '@/lib/testTemplates'
import { supabaseDb } from '@/lib/supabase'
import { fetchEngineJson } from '@/lib/engineApi'
import { use } from 'echarts/core'
import { PieChart, LineChart, BarChart, ScatterChart } from 'echarts/charts'
import { TitleComponent, TooltipComponent, LegendComponent, GridComponent } from 'echarts/components'
import { SVGRenderer } from 'echarts/renderers'
import VChart from 'vue-echarts'
import AnimatedNumber from '@/components/AnimatedNumber.vue'

// Register ECharts components
use([PieChart, LineChart, BarChart, ScatterChart, TitleComponent, TooltipComponent, LegendComponent, GridComponent, SVGRenderer])

const chartInitOptions = { renderer: 'svg' as const }
const COMPETITOR_LINE_COLORS = ['#0ea5e9', '#a78bfa', '#f59e0b', '#f43f5e', '#14b8a6']

function resultMentionsCompetitor(result: any, competitor: string): boolean {
  const mentions = result?.competitor_mentions || {}
  const inBody = Array.isArray(mentions.in_body) ? mentions.in_body : []
  const inCitations = Array.isArray(mentions.in_citations) ? mentions.in_citations : []
  return inBody.includes(competitor) || inCitations.includes(competitor)
}

function getCompetitorRatesForRun(results: any[], competitors: string[]): Record<string, number | null> {
  const successfulResults = results.filter(result => !acResultIsErrored(result))
  const totalPrompts = successfulResults.length
  const rates: Record<string, number | null> = Object.fromEntries(competitors.map(name => [name, null]))
  if (totalPrompts === 0) return rates

  for (const competitor of competitors) {
    const mentionedPrompts = successfulResults.filter(result => resultMentionsCompetitor(result, competitor)).length
    rates[competitor] = mentionedPrompts > 0 ? (mentionedPrompts / totalPrompts) * 100 : null
  }
  return rates
}

interface Props {
  tests: ITest[]
  visible?: boolean  // When dashboard becomes visible, trigger chart animations
}

interface NextScheduled {
  test: ITest
  time: Date
}

interface PromptPerformanceFocus {
  testId: string
  platform?: string
  prompt?: string
  runCreatedAt: string
}

interface CiDashboardFocus {
  type: 'ci_trend' | 'ci_recommendations'
  testId: string
  runCreatedAt: string
  trendIndex?: number
}

type DashboardView = 'ac' | 'ci' | 'prompts'
type PromptHistoryStatus = 'mentioned' | 'not_mentioned' | 'error' | 'empty'
type PromptSignalKey = 'brand_in_body' | 'brand_in_citations' | 'domain_in_citations' | 'url_in_citations'
type PromptSignalFilter = 'none' | PromptSignalKey
type PromptPlatformKey = 'perplexity' | 'openai' | 'grok' | 'gemini'

const PROMPT_SIGNAL_DEFS: Array<{ key: PromptSignalKey; label: string; cardClass: string; chipClass: string }> = [
  { key: 'brand_in_body', label: 'Brand in Body', cardClass: 'ac-stat-brand-body', chipClass: 'signal-brand-body' },
  { key: 'brand_in_citations', label: 'Brand in Citations', cardClass: 'ac-stat-brand-citations', chipClass: 'signal-brand-citations' },
  { key: 'domain_in_citations', label: 'Domain in Citations', cardClass: 'ac-stat-domain-citations', chipClass: 'signal-domain-citations' },
  { key: 'url_in_citations', label: 'Exact URL in Citations', cardClass: 'ac-stat-url-citations', chipClass: 'signal-url-citations' },
]

const PROMPT_PLATFORM_DEFS: Array<{ key: PromptPlatformKey; label: string; color: string }> = [
  { key: 'perplexity', label: 'Perplexity', color: '#22c55e' },
  { key: 'openai', label: 'ChatGPT', color: '#10b981' },
  { key: 'grok', label: 'Grok', color: '#16a34a' },
  { key: 'gemini', label: 'Gemini', color: '#0ea5e9' },
]

interface PromptHistorySlot {
  status: PromptHistoryStatus
  date: string
  runCreatedAt: string
}

interface PromptPerformanceRow {
  id: string
  test: DashboardTest
  domain: string
  url: string
  focusPlatform: string
  platforms: string[]
  prompt: string
  mentionRate: number | null
  mentionedCount: number
  brandInBodyCount: number
  brandInCitationsCount: number
  successfulCount: number
  errorCount: number
  competitorMentionedCount: number
  competitorInBodyCount: number
  competitorInCitationsCount: number
  competitorMentionRate: number | null
  competitorNames: string[]
  latestRunCreatedAt: string
  signalMatches: Record<PromptSignalKey, boolean>
  historySlots: PromptHistorySlot[]
}

const props = defineProps<Props>()

const emit = defineEmits<{
  startNew: []
  selectTest: [test: ITest, focus?: PromptPerformanceFocus | CiDashboardFocus]
  selectRun: [run: ActivityRunItem]
  deleteTest: [testId: string]
  selectTemplate: [template: TestTemplate]
  deleteTag: [tag: string]
}>()

// Chart animation key: increments when dashboard becomes visible to re-trigger animations
const chartAnimationKey = ref(0)
const dashboardNumberAnimationKey = ref(0)

function animatePromptPerformanceContent() {
  nextTick(() => {
    dashboardNumberAnimationKey.value++
    if (dashboardView.value === 'prompts') chartAnimationKey.value++
  })
}

// Watch visibility prop to trigger chart animations when dashboard becomes visible
watch(() => props.visible, (isVisible, wasVisible) => {
  if (isVisible && !wasVisible) {
    void loadActivityRuns()
    // Dashboard just became visible: trigger chart re-animation
    nextTick(() => {
      chartAnimationKey.value++
      dashboardNumberAnimationKey.value++
    })
  }
})

// Dashboard view toggle state
const dashboardView = ref<DashboardView>('ac')
const promptSignalFilter = ref<PromptSignalFilter>('none')

// Re-animate charts when the user flips between dashboard views so the newly
// revealed view gets the same entrance animation as the "just became
// visible" path above. The hidden view is `v-show`-ed, so simply bumping
// the shared key re-mounts its v-charts and replays their animations.
watch(dashboardView, () => {
  nextTick(() => {
    chartAnimationKey.value++
    dashboardNumberAnimationKey.value++
  })
})

// Domain filter state
const selectedDomain = ref<string>('')
const domainMenuOpen = ref(false)
const domainMenuRef = ref<HTMLElement | null>(null)

function toggleDomainMenu() {
  llmMenuOpen.value = false
  tagMenuOpen.value = false
  competitorChartMenuOpen.value = false
  domainMenuOpen.value = !domainMenuOpen.value
}

function selectDomainFilter(domain: string) {
  selectedDomain.value = domain
  domainMenuOpen.value = false
}

function handleClickOutsideDomain(e: MouseEvent) {
  if (domainMenuRef.value && !domainMenuRef.value.contains(e.target as Node)) {
    domainMenuOpen.value = false
  }
}

// Tag filter state
const selectedTag = ref<string>('')
const tagMenuOpen = ref(false)
const tagMenuRef = ref<HTMLElement | null>(null)

function toggleTagMenu() {
  llmMenuOpen.value = false
  domainMenuOpen.value = false
  competitorChartMenuOpen.value = false
  tagMenuOpen.value = !tagMenuOpen.value
}

function selectTagFilter(tag: string) {
  selectedTag.value = tag
  tagMenuOpen.value = false
}

function handleClickOutsideTag(e: MouseEvent) {
  if (tagMenuRef.value && !tagMenuRef.value.contains(e.target as Node)) {
    tagMenuOpen.value = false
  }
}

// --- Global tag deletion ---
// Two-step flow: hover reveals trash icon, click opens confirm dialog,
// confirm emits `deleteTag` so App.vue can purge the string from every
// test's `tags` array. Local state (selectedTag) resets if it targeted
// the tag being removed: otherwise the filter would reference a
// value that no longer exists in any test.
const deleteTagConfirm = ref<string | null>(null)

function confirmDeleteTag(tag: string) {
  deleteTagConfirm.value = tag
  tagMenuOpen.value = false
}

function executeDeleteTag() {
  if (!deleteTagConfirm.value) return
  const tag = deleteTagConfirm.value
  if (selectedTag.value === tag) selectedTag.value = ''
  emit('deleteTag', tag)
  deleteTagConfirm.value = null
}

// Count of tests currently carrying a tag: surfaced in the confirm
// dialog so the user knows the blast radius before committing.
function testsWithTag(tag: string): number {
  return props.tests.filter(t => t.tags?.includes(tag)).length
}

// Time range filter state (7, 30, or 90 days)
type TimeRange = 7 | 30 | 90
const selectedTimeRange = ref<TimeRange>(7)

function selectTimeRange(range: TimeRange) {
  selectedTimeRange.value = range
}

// LLM filter state
const selectedLlm = ref<string>('')
const llmMenuOpen = ref(false)
const llmMenuRef = ref<HTMLElement | null>(null)

function toggleLlmMenu() {
  domainMenuOpen.value = false // Close domain menu when opening LLM menu
  tagMenuOpen.value = false
  competitorChartMenuOpen.value = false
  llmMenuOpen.value = !llmMenuOpen.value
}

function selectLlmFilter(llm: string) {
  selectedLlm.value = llm
  llmMenuOpen.value = false
}

function handleClickOutsideLlm(e: MouseEvent) {
  if (llmMenuRef.value && !llmMenuRef.value.contains(e.target as Node)) {
    llmMenuOpen.value = false
  }
}

const RECENT_ACTIVITY_PER_PAGE = 5
const activityRuns = ref<ActivityRunItem[]>([])
const activityDashboardRuns = ref<Record<string, HistoricalRun>>({})
const activityRunsLoading = ref(false)
const activityRunsError = ref('')
const showConsoleEmptyState = computed(() => props.tests.length === 0)
let activityRequestSeq = 0
let activityRefreshTimer: number | null = null

async function loadActivityRuns() {
  const requestSeq = ++activityRequestSeq
  activityRunsLoading.value = true
  activityRunsError.value = ''
  try {
    const response = await fetchEngineJson<ActivityRunResponse>('/v1/activity?limit=100&kind=all')
    if (requestSeq !== activityRequestSeq) return
    const items = Array.isArray(response.items) ? response.items : []
    activityRuns.value = items
    const visibleActivityIds = new Set(items.map(item => item.activity_id))
    activityDashboardRuns.value = Object.fromEntries(
      Object.entries(activityDashboardRuns.value).filter(([activityId]) => visibleActivityIds.has(activityId))
    )
    void hydrateActivityDashboardRuns(items, requestSeq)
  } catch (err) {
    if (requestSeq !== activityRequestSeq) return
    activityRuns.value = []
    activityRunsError.value = err instanceof Error ? err.message : 'Recent runs are unavailable.'
  } finally {
    if (requestSeq === activityRequestSeq) activityRunsLoading.value = false
  }
}

function activityRunResultEndpoint(item: ActivityRunItem): string | null {
  if (item.result_endpoint) return item.result_endpoint
  if (!item.run_id) return null
  if (item.kind === 'visibility_run') return `/v1/visibility/runs/${item.run_id}?include_probes=true&include_results=true`
  if (item.kind === 'content_run') return `/v1/content-intelligence/runs/${item.run_id}?include_result=true`
  return null
}

function activityRunIsTerminal(item: ActivityRunItem): boolean {
  const status = String(item.status || '').toLowerCase()
  return Boolean(status && status !== 'queued' && status !== 'running')
}

function activitySurfaceId(testType: 'ai_citations' | 'content_intelligence', url: string): string {
  const normalizedUrl = (url || '').trim().toLowerCase().replace(/\/$/, '')
  return `activity-surface:${testType}:${normalizedUrl || 'unknown'}`
}

function activityRunTimestamp(item: ActivityRunItem, payload: { completed_at?: string | null; created_at?: string | null }): string {
  return payload.completed_at || item.completed_at || payload.created_at || item.created_at || new Date().toISOString()
}

async function activityRunToHistoricalRun(item: ActivityRunItem): Promise<HistoricalRun | null> {
  const endpoint = activityRunResultEndpoint(item)
  if (!endpoint || !activityRunIsTerminal(item)) return null

  if (item.kind === 'visibility_run') {
    const payload = await fetchEngineJson<VisibilityActivityResult>(endpoint)
    const url = payload.url || item.url || ''
    const caResult = {
      ...(payload.ca_result || {}),
      url: (payload.ca_result as any)?.url || url,
      brand_name: (payload.ca_result as any)?.brand_name || payload.target_entity || item.brand_name || '',
    }
    return {
      test_id: activitySurfaceId('ai_citations', url),
      test_type: 'ai_citations',
      created_at: activityRunTimestamp(item, payload),
      ca_result: caResult,
      overall_score: null,
      overall_band: null,
      activity_id: item.activity_id,
      activity_run: item,
    }
  }

  if (item.kind === 'content_run') {
    const payload = await fetchEngineJson<ContentActivityResult>(endpoint)
    const url = payload.url || item.url || ''
    return {
      test_id: activitySurfaceId('content_intelligence', url),
      test_type: 'content_intelligence',
      created_at: activityRunTimestamp(item, payload),
      ca_result: payload.ca_result || null,
      overall_score: numberOrNull(payload.overall_score),
      overall_band: normalizeBand(payload.overall_band || null) ?? payload.overall_band ?? null,
      activity_id: item.activity_id,
      activity_run: item,
    }
  }

  return null
}

async function hydrateActivityDashboardRuns(items: ActivityRunItem[], requestSeq: number) {
  const candidates = items.filter(item =>
    (item.kind === 'visibility_run' || item.kind === 'content_run') &&
    activityRunIsTerminal(item) &&
    Boolean(activityRunResultEndpoint(item))
  )
  const uncached = candidates.filter(item => !activityDashboardRuns.value[item.activity_id])
  if (!uncached.length) return

  const settled = await Promise.allSettled(uncached.map(async item => ({
    activityId: item.activity_id,
    run: await activityRunToHistoricalRun(item),
  })))
  if (requestSeq !== activityRequestSeq) return

  const next = { ...activityDashboardRuns.value }
  for (const entry of settled) {
    if (entry.status !== 'fulfilled' || !entry.value.run) continue
    next[entry.value.activityId] = entry.value.run
  }
  activityDashboardRuns.value = next
}

function activityLinkedTest(item: ActivityRunItem): ITest | null {
  if (!item.test_id) return null
  return props.tests.find(test => test.id === item.test_id) || null
}

function activityRunUrl(item: ActivityRunItem): string {
  return item.url || activityLinkedTest(item)?.url || ''
}

function activityRunTitle(item: ActivityRunItem): string {
  return item.test_name || item.brand_name || getHostname(activityRunUrl(item)) || 'Untitled run'
}

function activityRunSubtitle(item: ActivityRunItem, fallbackType: string): string {
  const url = activityRunUrl(item)
  const parts = [
    url ? formatPromptPerformanceUrl(url) : fallbackType,
    formatActivityDate(item.created_at),
  ].filter(Boolean)
  return parts.join(' · ')
}

function activityRunSignalLabel(item: ActivityRunItem, type: 'ac' | 'ci'): string {
  const status = String(item.status || '').toLowerCase()
  if (status === 'queued') return 'Queued'
  if (status === 'running') return 'Running'
  if (status === 'failed' || status === 'errored' || status === 'timed_out') return 'Failed'
  if (status === 'cancelled') return 'Cancelled'

  const summary = item.summary || {}
  if (type === 'ac') {
    const rate = numberOrNull(summary.mention_rate)
    if (rate !== null) return `${Math.round(rate)}%`
    const requested = numberOrNull(summary.requested_probe_count ?? summary.total_prompts)
    const succeeded = numberOrNull(summary.succeeded_probe_count ?? summary.mentioned_count)
    if (requested !== null) return `${succeeded ?? 0}/${requested}`
    return 'Completed'
  }

  const score = numberOrNull(summary.overall_score)
  const band = summary.overall_band
  if (band) return String(band)
  if (score !== null) return scoreToBand(score) || 'Completed'
  return status === 'completed' ? 'Completed' : statusDisplayLabel(status as any)
}

function activityRunPillClass(item: ActivityRunItem, type: 'ac' | 'ci'): string {
  const status = String(item.status || '').toLowerCase()
  if (status === 'queued' || status === 'running') return 'pill-running'
  if (status === 'failed' || status === 'errored' || status === 'timed_out' || status === 'cancelled') return 'pill-site_error'

  const summary = item.summary || {}
  if (type === 'ac') {
    const rate = numberOrNull(summary.mention_rate)
    return rate === null ? 'pill-idle' : getMentionRatePillClass(rate)
  }

  const score = numberOrNull(summary.overall_score)
  const band = normalizeBand(typeof summary.overall_band === 'string' ? summary.overall_band : null) ?? scoreToBand(score)
  return getCiBandPillClass(band)
}

function activityRunMatchesFilters(item: ActivityRunItem, testType: 'ai_citations' | 'content_intelligence'): boolean {
  if (item.test_type !== testType) return false
  const linkedTest = activityLinkedTest(item)
  if (selectedTag.value && !linkedTest?.tags?.includes(selectedTag.value)) return false
  if (selectedDomain.value && getHostname(activityRunUrl(item)) !== selectedDomain.value) return false
  const createdAt = item.created_at || ''
  if (!createdAt) return false

  const startDate = new Date()
  startDate.setUTCDate(startDate.getUTCDate() - (selectedTimeRange.value - 1))
  startDate.setUTCHours(0, 0, 0, 0)
  return createdAt >= startDate.toISOString()
}

function sourceLabel(source?: string | null): string {
  const normalized = String(source || '').toLowerCase()
  if (normalized === 'api') return 'API'
  if (normalized === 'mcp') return 'MCP'
  if (normalized === 'cli') return 'CLI'
  if (normalized === 'scheduler') return 'Scheduled'
  return 'Console'
}

function activitySourcePillClass(source?: string | null): string {
  const normalized = String(source || '').toLowerCase()
  if (normalized === 'api') return 'activity-source-api'
  if (normalized === 'mcp') return 'activity-source-mcp'
  if (normalized === 'cli') return 'activity-source-cli'
  if (normalized === 'scheduler') return 'activity-source-scheduler'
  return 'activity-source-console'
}

function formatActivityDate(value?: string | null): string {
  if (!value) return ''
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' })
}

function activityRunCanOpen(item: ActivityRunItem): boolean {
  if (item.kind === 'saved_test_run') return Boolean(activityLinkedTest(item))
  const status = String(item.status || '').toLowerCase()
  if (status === 'queued' || status === 'running') return false
  return Boolean(activityRunResultEndpoint(item))
}

function selectActivityRun(item: ActivityRunItem) {
  if (!activityRunCanOpen(item)) return
  if (item.kind !== 'saved_test_run') {
    emit('selectRun', item)
    return
  }

  const linkedTest = activityLinkedTest(item)
  if (linkedTest) {
    if (item.created_at && linkedTest.testType === 'ai_citations') {
      emit('selectTest', linkedTest, {
        testId: linkedTest.id,
        runCreatedAt: item.created_at,
      })
      return
    }
    if (item.created_at && linkedTest.testType === 'content_intelligence') {
      emit('selectTest', linkedTest, {
        type: 'ci_recommendations',
        testId: linkedTest.id,
        runCreatedAt: item.created_at,
      })
      return
    }
    emit('selectTest', linkedTest)
    return
  }
}

function numberOrNull(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

function uniqueStrings(values: unknown[]): string[] {
  const seen = new Set<string>()
  const out: string[] = []
  for (const value of values) {
    const text = String(value || '').trim()
    if (!text || seen.has(text)) continue
    seen.add(text)
    out.push(text)
  }
  return out
}

const activityDashboardHistoricalRuns = computed<HistoricalRun[]>(() => Object.values(activityDashboardRuns.value))

const activityDashboardTests = computed<DashboardTest[]>(() => {
  const latestBySurface = new Map<string, HistoricalRun>()
  for (const run of activityDashboardHistoricalRuns.value) {
    const previous = latestBySurface.get(run.test_id)
    if (!previous || new Date(run.created_at).getTime() > new Date(previous.created_at).getTime()) {
      latestBySurface.set(run.test_id, run)
    }
  }

  return Array.from(latestBySurface.values()).map(run => {
    const activityRun = run.activity_run || null
    const url = String((run.ca_result as any)?.url || activityRun?.url || '')
    const host = getHostname(url)
    const testType = run.test_type === 'content_intelligence' ? 'content_intelligence' : 'ai_citations'
    const base: DashboardTest = {
      id: run.test_id,
      name: activityRun?.test_name || activityRun?.brand_name || host || activityRun?.test_type_label || 'Sleepwalker run',
      rule: null,
      url,
      extractionMode: 'full',
      created: activityRun?.created_at || run.created_at,
      lastRun: run.created_at,
      status: activityRun?.status || 'completed',
      testType,
      language: 'en',
      country: 'US',
      activityRun,
      isActivitySurface: true,
    }

    if (testType === 'content_intelligence') {
      base.lastScore = run.overall_score
      base.lastBand = normalizeBand(run.overall_band || null) ?? run.overall_band ?? null
      return base
    }

    const results = Array.isArray((run.ca_result as any)?.results) ? (run.ca_result as any).results : []
    const rate = getAcRunMentionRate(run, '')
    base.brandName = String((run.ca_result as any)?.brand_name || activityRun?.brand_name || '') || null
    base.prompts = uniqueStrings(results.map((item: any) => item?.prompt))
    base.aiPlatforms = uniqueStrings(results.map((item: any) => item?.platform)).join(',') || null
    base.lastMentionRate = rate
    base.lastTotalPrompts = results.filter((item: any) => !acResultIsErrored(item)).length
    base.lastMentionedCount = results.filter((item: any) => !acResultIsErrored(item) && acResultIsMentioned(item)).length
    return base
  })
})

const dashboardTests = computed<DashboardTest[]>(() => [
  ...(props.tests as DashboardTest[]),
  ...activityDashboardTests.value,
])

const competitorChartMenuOpen = ref(false)
const competitorChartMenuRef = ref<HTMLElement | null>(null)
const selectedChartCompetitors = ref<string[]>([])

function toggleCompetitorChartMenu() {
  domainMenuOpen.value = false
  tagMenuOpen.value = false
  llmMenuOpen.value = false
  competitorChartMenuOpen.value = !competitorChartMenuOpen.value
}

function toggleChartCompetitor(name: string) {
  if (selectedChartCompetitors.value.includes(name)) {
    selectedChartCompetitors.value = selectedChartCompetitors.value.filter(c => c !== name)
    return
  }
  if (selectedChartCompetitors.value.length >= 5) return
  selectedChartCompetitors.value = [...selectedChartCompetitors.value, name]
}

function clearChartCompetitors() {
  selectedChartCompetitors.value = []
  competitorChartMenuOpen.value = false
}

function handleClickOutsideCompetitorChart(e: MouseEvent) {
  if (competitorChartMenuRef.value && !competitorChartMenuRef.value.contains(e.target as Node)) {
    competitorChartMenuOpen.value = false
  }
}

onMounted(() => {
  document.addEventListener('click', handleClickOutsideDomain)
  document.addEventListener('click', handleClickOutsideLlm)
  document.addEventListener('click', handleClickOutsideTag)
  document.addEventListener('click', handleClickOutsideCompetitorChart)
  activityRefreshTimer = window.setInterval(() => {
    if (props.visible !== false) void loadActivityRuns()
  }, 30000)
})
onUnmounted(() => {
  document.removeEventListener('click', handleClickOutsideDomain)
  document.removeEventListener('click', handleClickOutsideLlm)
  document.removeEventListener('click', handleClickOutsideTag)
  document.removeEventListener('click', handleClickOutsideCompetitorChart)
  if (activityRefreshTimer) window.clearInterval(activityRefreshTimer)
})

// Available domains: base list. Ordered by first-encounter in `props.tests`
// to match the sidebar's ordering (Sidebar.vue groups domains via a Map
// iterated in insertion order). `Set` preserves insertion order in JS.
const availableDomains = computed(() => {
  const domains = new Set<string>()
  for (const t of dashboardTests.value) {
    domains.add(getHostname(t.url))
  }
  return Array.from(domains)
})

// Available tags (unique, sorted): base list
const availableTags = computed(() => {
  const tags = new Set<string>()
  for (const t of props.tests) {
    if (t.tags && t.tags.length > 0) {
      for (const tag of t.tags) {
        tags.add(tag)
      }
    }
  }
  return Array.from(tags).sort()
})

// Filtered tags: if domain selected, only show tags that exist on tests in that domain
const availableTagsFiltered = computed(() => {
  if (!selectedDomain.value) return availableTags.value
  const tags = new Set<string>()
  for (const t of dashboardTests.value) {
    if (getHostname(t.url) === selectedDomain.value && t.tags?.length) {
      for (const tag of t.tags) tags.add(tag)
    }
  }
  return Array.from(tags).sort()
})

// Filtered domains: if tag selected, only show domains that have tests with that tag.
// Encounter order preserved (matches sidebar + base `availableDomains`).
const availableDomainsFiltered = computed(() => {
  if (!selectedTag.value) return availableDomains.value
  const domains = new Set<string>()
  for (const t of dashboardTests.value) {
    if (t.tags?.includes(selectedTag.value)) {
      domains.add(getHostname(t.url))
    }
  }
  return Array.from(domains)
})

// Available LLMs (unique, sorted): from AI Citations tests.
// `aiPlatforms` is a CSV (e.g. `'perplexity,grok'`); legacy `'all'` expands to
// the historical pair (perplexity + openai).
const availableLlms = computed(() => {
  const llms = new Set<string>()
  for (const t of dashboardTests.value) {
    if (t.testType === 'ai_citations' && t.aiPlatforms) {
      if (t.aiPlatforms === 'all') {
        llms.add('perplexity')
        llms.add('openai')
      } else {
        for (const id of t.aiPlatforms.split(',').map((s: string) => s.trim()).filter(Boolean)) {
          llms.add(id)
        }
      }
    }
  }
  return Array.from(llms).sort()
})

// LLM display labels
const llmLabels: Record<string, string> = {
  perplexity: 'Perplexity',
  openai: 'ChatGPT',
  grok: 'Grok',
  gemini: 'Gemini',
}

// Filtered tests based on selected domain AND tag (both can be active)
const filteredTests = computed(() => {
  let tests = dashboardTests.value

  // Filter by tag (if selected)
  if (selectedTag.value) {
    tests = tests.filter(t => t.tags?.includes(selectedTag.value))
  }

  // Filter by domain (if selected): AND logic
  if (selectedDomain.value) {
    tests = tests.filter(t => getHostname(t.url) === selectedDomain.value)
  }

  // Filter by LLM (AC tests only). `aiPlatforms` is a CSV; legacy `'all'`
  // matches perplexity/openai but not Grok.
  if (selectedLlm.value) {
    tests = tests.filter(t => {
      if (t.testType !== 'ai_citations') return true // Don't filter non-AC tests by LLM
      if (!t.aiPlatforms) return false
      if (t.aiPlatforms === 'all') {
        return selectedLlm.value === 'perplexity' || selectedLlm.value === 'openai'
      }
      const ids = t.aiPlatforms.split(',').map((s: string) => s.trim())
      return ids.includes(selectedLlm.value)
    })
  }
  return tests
})

// AC Mention Rate Line Chart - Shows mention rate % over time (same logic as N-Day Development)
const acMentionRateLineOption = computed(() => {
  const acTestIds = new Set(filteredTests.value.filter(t => t.testType === 'ai_citations').map(t => t.id))
  const llmFilter = selectedLlm.value
  const days = lastDays.value
  const selectedCompetitors = selectedChartCompetitors.value
  const brandSeriesName = selectedDomain.value ? `Brand · ${selectedDomain.value}` : 'Brand'

  // Group runs by day and calculate mention rate per day
  const dayData = days.map(day => {
    const runsOnDay = historicalRuns.value.filter(r =>
      acTestIds.has(r.test_id) && r.created_at.startsWith(day.date)
    )
    let totalPrompts = 0
    let mentionedPrompts = 0
    const competitorRunRates: Record<string, number[]> = Object.fromEntries(selectedCompetitors.map(name => [name, []]))
    for (const run of runsOnDay) {
      const results = run.ca_result?.results || []
      const filteredResults = llmFilter
        ? results.filter((r: any) => r.platform && r.platform === llmFilter)
        : results
      const runCompetitorRates = getCompetitorRatesForRun(filteredResults, selectedCompetitors)
      for (const competitor of selectedCompetitors) {
        const rate = runCompetitorRates[competitor]
        if (rate != null) (competitorRunRates[competitor] ??= []).push(rate)
      }
      const successfulResults = filteredResults.filter((r: any) => !acResultIsErrored(r))
      for (const r of successfulResults) {
        totalPrompts++
        if (acResultIsMentioned(r)) mentionedPrompts++
      }
    }
    // Ceil to match the rounding rule applied on the result page.
    const mentionRate = totalPrompts > 0 ? Math.ceil((mentionedPrompts / totalPrompts) * 100) : null
    const competitorRates = Object.fromEntries(
      selectedCompetitors.map(name => {
        const rates = competitorRunRates[name] ?? []
        const avgRate = rates.length ? rates.reduce((sum, rate) => sum + rate, 0) / rates.length : null
        return [name, avgRate == null ? null : Math.ceil(avgRate)]
      })
    )
    return { day: day.label, mentionRate, competitorRates }
  })

  const labelInterval = selectedTimeRange.value <= 7 ? 0 : selectedTimeRange.value <= 30 ? 6 : 13
  const series: any[] = [{
    name: brandSeriesName,
    type: 'line',
    data: dayData.map(d => d.mentionRate),
    smooth: true,
    symbol: 'circle',
    symbolSize: 6,
    lineStyle: { color: '#22c55e', width: 2.5 },
    itemStyle: { color: '#22c55e' },
    areaStyle: { color: 'rgba(34, 197, 94, 0.12)' },
    connectNulls: false
  }]

  selectedCompetitors.forEach((competitor, idx) => {
    const color = COMPETITOR_LINE_COLORS[idx % COMPETITOR_LINE_COLORS.length]
    series.push({
      name: competitor,
      type: 'line',
      data: dayData.map(d => d.competitorRates[competitor]),
      smooth: true,
      symbol: 'circle',
      symbolSize: 5,
      lineStyle: { color, width: 2 },
      itemStyle: { color },
      connectNulls: false
    })
  })

  return {
    color: ['#22c55e', ...COMPETITOR_LINE_COLORS],
    legend: {
      show: selectedCompetitors.length > 0,
      top: 0,
      right: 0,
      textStyle: { color: '#a1a1aa', fontSize: 10 },
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8
    },
    tooltip: {
      trigger: 'axis',
      confine: true,
      appendToBody: true,
      formatter: (params: any) => {
        const list = Array.isArray(params) ? params : [params]
        const title = list[0]?.name || ''
        const rows = list
          .filter((p: any) => p.value !== null && p.value !== undefined)
          .map((p: any) => `${p.marker}${p.seriesName}: ${p.value}%`)
        return rows.length ? `${title}<br/>${rows.join('<br/>')}` : `${title}: No data`
      }
    },
    grid: { left: 40, right: 16, top: selectedCompetitors.length > 0 ? 34 : 16, bottom: 30 },
    xAxis: {
      type: 'category',
      data: dayData.map(d => d.day),
      axisLine: { lineStyle: { color: '#3f3f46' } },
      axisLabel: { color: '#a1a1aa', fontSize: 10, interval: labelInterval, rotate: selectedTimeRange.value > 7 ? 45 : 0 }
    },
    yAxis: {
      type: 'value',
      min: 0,
      max: 100,
      axisLine: { show: false },
      splitLine: { lineStyle: { color: '#27272a' } },
      axisLabel: { color: '#a1a1aa', fontSize: 10, formatter: '{value}%' }
    },
    series
  }
})

// Check if mention rate line chart has data (at least one non-null value)
const hasAcMentionRateData = computed(() => {
  const option = acMentionRateLineOption.value
  const data = (option.series[0]?.data ?? []) as (number | null)[]
  return data.some(d => d !== null)
})

// ═══════════════════════════════════════════════════════════════════════════
// CI KPIs: Time-filtered, aggregated from historicalRuns
// ═══════════════════════════════════════════════════════════════════════════
const ciTotal = computed(() => {
  // Count CI tests that have runs in the time range
  const ciRuns = historicalRuns.value.filter(r => {
    const test = filteredTests.value.find(t => t.id === r.test_id)
    return test?.testType === 'content_intelligence'
  })
  // Get unique test IDs
  const uniqueTestIds = new Set(ciRuns.map(r => r.test_id))
  return uniqueTestIds.size
})

const ciStrong = computed(() => {
  const ciRuns = historicalRuns.value.filter(r => {
    const test = filteredTests.value.find(t => t.id === r.test_id)
    return test?.testType === 'content_intelligence'
  })
  // Get latest run per test
  const latestByTest = new Map<string, typeof ciRuns[0]>()
  for (const run of ciRuns) {
    const existing = latestByTest.get(run.test_id)
    if (!existing || new Date(run.created_at) > new Date(existing.created_at)) {
      latestByTest.set(run.test_id, run)
    }
  }
  // Count tests with "strong" band from their latest run
  let count = 0
  for (const run of latestByTest.values()) {
    const band = (run.overall_band || '').toLowerCase()
    if (band === 'strong') count++
  }
  return count
})

const ciGoodAndBelow = computed(() => {
  // "Needs Improvement" = total tests minus strong tests
  // This ensures the stacked bar always adds up to 100%
  return ciTotal.value - ciStrong.value
})

// CI percentages for stacked bar
const ciStrongPercent = computed(() => {
  if (ciTotal.value === 0) return 0
  return Math.round((ciStrong.value / ciTotal.value) * 100)
})
const ciNeedsImprovementPercent = computed(() => {
  if (ciTotal.value === 0) return 0
  return 100 - ciStrongPercent.value
})

function getCiBand(test: ITest): string | null {
  return normalizeBand(test.lastBand ?? test.status) ?? scoreToBand(test.lastScore)
}

function getRecentPillClass(test: ITest): string {
  // Check for error states first
  if (test.status === 'denied') return 'pill-denied'
  if (test.status === 'site_error') return 'pill-site_error'

  const band = getCiBand(test)
  if (band) return `pill-ci-${band.toLowerCase()}`
  return 'pill-idle'
}

function getRecentPillLabel(test: ITest): string {
  // Check for error states first
  if (test.status === 'denied') return 'Denied'
  if (test.status === 'site_error') return 'Site Error'

  const band = getCiBand(test)
  return band ?? statusDisplayLabel(test.status)
}

function getCiRunBand(run: any): string | null {
  return normalizeBand(run?.overall_band) ?? scoreToBand(run?.overall_score)
}

function getCiBandPillClass(band: string | null): string {
  if (!band) return 'pill-idle'
  const normalized = band.toLowerCase()
  if (normalized === 'denied') return 'pill-denied'
  if (normalized === 'site_error') return 'pill-site_error'
  return `pill-ci-${normalized}`
}

function getCompactBandLabel(band: string | null): string {
  if (!band) return '-'
  const normalized = band.toLowerCase()
  const labels: Record<string, string> = {
    strong: 'S',
    good: 'G',
    average: 'A',
    weak: 'W',
    critical: 'C',
    denied: 'D',
    site_error: 'E',
  }
  return labels[normalized] || normalized.charAt(0).toUpperCase()
}

function getAcPillClass(test: ITest): string {
  // Check for error states first
  if (test.status === 'denied') return 'pill-denied'
  if (test.status === 'site_error') return 'pill-site_error'
  if (test.status === 'running') return 'pill-running'

  // Use LLM-filtered rate if filter is active, otherwise use overall rate
  const llmFilter = selectedLlm.value
  const rate = llmFilter ? getAcMentionRateForLlm(test, llmFilter) : test.lastMentionRate
  if (rate == null) return 'pill-idle'

  const band = visibilityRateToBand(rate)
  return band ? `pill-ci-${band.toLowerCase()}` : 'pill-idle'
}

function getAcPillLabel(test: ITest): string {
  // Check for error states first
  if (test.status === 'denied') return 'Denied'
  if (test.status === 'site_error') return 'Site Error'
  if (test.status === 'running') return 'Running'

  // Use LLM-filtered rate if filter is active, otherwise use overall rate
  const llmFilter = selectedLlm.value
  const rate = llmFilter ? getAcMentionRateForLlm(test, llmFilter) : test.lastMentionRate
  if (rate == null) return statusDisplayLabel(test.status)

  // Ceil for consistency: even 6.1% should read as 7%.
  return `${Math.ceil(rate)}%`
}

function getHostname(url: string): string {
  // Preserve legacy fallback: if the URL is unparsable, return the raw string
  // so malformed entries still render consistently.
  return getDomainFromUrl(url) || url
}

function formatPromptPerformanceUrl(url: string): string {
  try {
    const parsed = new URL(url)
    const path = parsed.pathname && parsed.pathname !== '/' ? parsed.pathname.replace(/\/$/, '') : ''
    return `${parsed.hostname}${path}${parsed.search}`
  } catch {
    return url || 'Unknown URL'
  }
}

const CI_LABEL_MIN_WORDS = 4
const CI_LABEL_MAX_WORDS = 8

function getCompactCiLabelSource(value: unknown, fallback: string): string {
  const cleaned = String(value || '').replace(/\s+/g, ' ').trim()
  if (!cleaned) return fallback
  const compact = cleaned.split(/\s+/).slice(0, CI_LABEL_MAX_WORDS).join(' ').replace(/[.,;:!?]$/, '').trim()
  return compact || fallback
}

function getCiInsightLabel(primary: unknown, fallback: unknown, generic: string): string {
  const primaryText = String(primary || '').replace(/\s+/g, ' ').trim()
  const fallbackText = String(fallback || '').replace(/\s+/g, ' ').trim()
  const primaryWordCount = primaryText ? primaryText.split(/\s+/).length : 0

  if (primaryWordCount >= CI_LABEL_MIN_WORDS) return getCompactCiLabelSource(primaryText, generic)
  if (fallbackText && fallbackText !== primaryText) return getCompactCiLabelSource(fallbackText, generic)
  if (primaryText) return getCompactCiLabelSource(primaryText, generic)
  return generic
}

function getMarketContextLabel(test: ITest): string {
  return formatMarketContext(test.language, test.country)
}

// Helper: Get mention rate for a specific LLM from historical runs.
// Mirrors `deriveAcRate` (App.vue) and backend `_build_summary`: errored
// prompts are excluded from the denominator so a single platform 5xx doesn't
// fake a visibility drop on the per-LLM widget.
function getAcMentionRateForLlm(test: ITest, llmFilter: string): number | null {
  // Find the latest run for this test
  const testRuns = historicalRuns.value
    .filter(r => r.test_id === test.id)
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())

  const latestRun = testRuns[0]
  if (!latestRun?.ca_result?.results) return null

  const results = latestRun.ca_result.results as Array<{
    platform?: string
    response_text?: string
    error?: string | null
    body_mentions?: { brand_mentioned?: boolean }
    citation_mentions?: { brand_mentioned?: boolean; url_mentioned?: boolean; domain_mentioned?: boolean }
  }>

  // Filter results by platform
  const platformResults = llmFilter
    ? results.filter(r => r.platform === llmFilter)
    : results

  // Exclude errored prompts (provider 5xx, timeout, missing response).
  const successful = platformResults.filter(r => !acResultIsErrored(r))

  if (successful.length === 0) return null

  // Count mentions among successful prompts only
  let mentioned = 0
  for (const r of successful) {
    const isMentioned = r.body_mentions?.brand_mentioned ||
      r.citation_mentions?.brand_mentioned ||
      r.citation_mentions?.url_mentioned ||
      r.citation_mentions?.domain_mentioned
    if (isMentioned) mentioned++
  }

  // Match the product rule: ceil so even 6.1% reads as 7%, never 0%.
  return Math.ceil((mentioned / successful.length) * 100)
}

// Helper: Check if test has any runs in the current time range
function testHasRunsInRange(test: ITest): boolean {
  return historicalRuns.value.some(r => r.test_id === test.id)
}

// Helper: Check if test has any results for the selected LLM (within time range)
function testHasLlmResults(test: ITest, llmFilter: string): boolean {
  const testRuns = historicalRuns.value
    .filter(r => r.test_id === test.id)
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())

  const latestRun = testRuns[0]
  if (!latestRun?.ca_result?.results) return false // No runs in range = no results

  // If no LLM filter, just check that runs exist
  if (!llmFilter) return true

  const results = latestRun.ca_result.results as Array<{ platform?: string }>
  return results.some(r => r.platform === llmFilter)
}

// ═══════════════════════════════════════════════════════════════════════════
// Test Lists: Time-filtered with Pagination
// ═══════════════════════════════════════════════════════════════════════════
const TESTS_PER_PAGE = 5
const PROMPTS_PER_PAGE = 5

// All AC tests with runs in the selected time range (filtered by domain/tag/LLM)
const allAcTests = computed(() => {
  const llmFilter = selectedLlm.value
  return [...filteredTests.value]
    .filter(t => t.testType === 'ai_citations' && testHasRunsInRange(t) && testHasLlmResults(t, llmFilter))
    .sort((a, b) => {
      const aDate = a.lastRun ? new Date(a.lastRun).getTime() : 0
      const bDate = b.lastRun ? new Date(b.lastRun).getTime() : 0
      return bDate - aDate
    })
})

function getLatestAcRunInRange(testId: string) {
  return historicalRuns.value
    .filter(run => run.test_id === testId)
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())[0]
}

function getAcRunMentionRate(run: any, llmFilter: string): number | null {
  const results = Array.isArray(run?.ca_result?.results) ? run.ca_result.results : []
  const filteredResults = llmFilter
    ? results.filter((result: any) => result?.platform === llmFilter)
    : results
  const successfulResults = filteredResults.filter((result: any) => !acResultIsErrored(result))
  if (!successfulResults.length) return null
  const mentioned = successfulResults.filter(acResultIsMentioned).length
  return Math.ceil((mentioned / successfulResults.length) * 100)
}

type AcPageMentionRateSlot = { mentionRate: number | null; date: string; runCreatedAt: string }
type AcPageMentionRate = { test: DashboardTest; mentionRate: number; latestRunAt: string; historySlots: AcPageMentionRateSlot[] }
type CiScoreSlot = { band: string | null; score: number | null; date: string; runCreatedAt: string }
type CiPageScore = { test: DashboardTest; score: number; band: string | null; latestRunAt: string; historySlots: CiScoreSlot[] }
type CiTrendRow = { id: string; test: DashboardTest; topic: string; label: string; detail: string; isNew: boolean; trendIndex: number; runCreatedAt: string; latestRunAt: string }
type CiGapRow = { id: string; test: DashboardTest; recommendation: string; label: string; context: string; isImportant: boolean; trendIndex: number | null; runCreatedAt: string; latestRunAt: string }
type ActivityRunKind = 'saved_test_run' | 'visibility_run' | 'content_run'

interface ActivityRunItem {
  activity_id: string
  kind: ActivityRunKind
  run_id?: string | null
  status?: string | null
  source?: string | null
  created_at?: string | null
  started_at?: string | null
  completed_at?: string | null
  url?: string | null
  test_id?: string | null
  test_name?: string | null
  test_type?: string | null
  test_type_label?: string | null
  brand_name?: string | null
  summary?: Record<string, any> | null
  detail_endpoint?: string | null
  result_endpoint?: string | null
}

interface ActivityRunResponse {
  items: ActivityRunItem[]
}

interface VisibilityActivityResult {
  run_id: string
  status?: string | null
  created_at?: string | null
  completed_at?: string | null
  url?: string | null
  target_entity?: string | null
  language?: string | null
  country?: string | null
  ca_result?: Record<string, any> | null
}

interface ContentActivityResult {
  run_id: string
  status?: string | null
  created_at?: string | null
  completed_at?: string | null
  url?: string | null
  language?: string | null
  country?: string | null
  overall_score?: number | null
  overall_band?: string | null
  explanation?: string | null
  ca_result?: Record<string, any> | null
}

type DashboardTest = ITest & {
  activityRun?: ActivityRunItem | null
  isActivitySurface?: boolean
}

const acPagesByMentionRate = computed<AcPageMentionRate[]>(() => {
  const llmFilter = selectedLlm.value
  return filteredTests.value
    .filter(test => test.testType === 'ai_citations')
    .map(test => {
      const testRuns = historicalRuns.value
        .filter(run => run.test_id === test.id)
        .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
      const latestRun = testRuns[testRuns.length - 1]
      const mentionRate = latestRun ? getAcRunMentionRate(latestRun, llmFilter) : null
      const latestFive = testRuns.slice(-5).map(run => ({
        mentionRate: getAcRunMentionRate(run, llmFilter),
        date: run.created_at,
        runCreatedAt: run.created_at,
      }))
      const historySlots: AcPageMentionRateSlot[] = [
        ...Array.from({ length: Math.max(0, 5 - latestFive.length) }, () => ({ mentionRate: null, date: '', runCreatedAt: '' })),
        ...latestFive,
      ]
      return { test, mentionRate, latestRunAt: latestRun?.created_at || '', historySlots }
    })
    .filter((page): page is AcPageMentionRate => page.mentionRate != null)
    .sort((a, b) => {
      if (b.mentionRate !== a.mentionRate) return b.mentionRate - a.mentionRate
      return new Date(b.latestRunAt).getTime() - new Date(a.latestRunAt).getTime()
    })
})

const TOP_AC_PAGES_MAX = 5

const topAcPages = computed(() => {
  return acPagesByMentionRate.value
    .filter(page => page.mentionRate > 0)
    .slice(0, TOP_AC_PAGES_MAX)
})

const lowestAcPages = computed(() => {
  const topPageIds = new Set(topAcPages.value.map(page => page.test.id))
  return acPagesByMentionRate.value
    .filter(page => !topPageIds.has(page.test.id))
    .sort((a, b) => {
      if (a.mentionRate !== b.mentionRate) return a.mentionRate - b.mentionRate
      return new Date(b.latestRunAt).getTime() - new Date(a.latestRunAt).getTime()
    })
})

const ciPagesByScore = computed<CiPageScore[]>(() => {
  return filteredTests.value
    .filter(test => test.testType === 'content_intelligence')
    .map(test => {
      const testRuns = historicalRuns.value
        .filter(run => run.test_id === test.id)
        .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
      const latestScoredRun = [...testRuns].reverse().find(run => typeof run.overall_score === 'number')
      if (!latestScoredRun || typeof latestScoredRun.overall_score !== 'number') return null
      const latestFive = testRuns.slice(-5).map(run => ({
        band: getCiRunBand(run),
        score: typeof run.overall_score === 'number' ? run.overall_score : null,
        date: run.created_at,
        runCreatedAt: run.created_at,
      }))
      const historySlots: CiScoreSlot[] = [
        ...Array.from({ length: Math.max(0, 5 - latestFive.length) }, () => ({ band: null, score: null, date: '', runCreatedAt: '' })),
        ...latestFive,
      ]
      return {
        test,
        score: latestScoredRun.overall_score,
        band: getCiRunBand(latestScoredRun),
        latestRunAt: latestScoredRun.created_at,
        historySlots,
      }
    })
    .filter((page): page is CiPageScore => Boolean(page))
    .sort((a, b) => {
      if (b.score !== a.score) return b.score - a.score
      return new Date(b.latestRunAt).getTime() - new Date(a.latestRunAt).getTime()
    })
})

const TOP_CI_PAGES_MAX = 5

const topCiPagesCount = computed(() => {
  const total = ciPagesByScore.value.length
  if (total <= 1) return total
  if (total <= TOP_CI_PAGES_MAX) return Math.min(total - 1, Math.ceil(total * 0.6))
  return TOP_CI_PAGES_MAX
})

const topCiPages = computed(() => ciPagesByScore.value.slice(0, topCiPagesCount.value))
const lowestCiPages = computed(() => {
  const topPageIds = new Set(topCiPages.value.map(page => page.test.id))
  return [...ciPagesByScore.value]
    .filter(page => !topPageIds.has(page.test.id))
    .sort((a, b) => {
      if (a.score !== b.score) return a.score - b.score
      return new Date(b.latestRunAt).getTime() - new Date(a.latestRunAt).getTime()
    })
})

function trendIsNewInRun(run: any, trend: any): boolean {
  const canonicalId = trend?.canonical_id
  if (!canonicalId) return false
  const newlyMeaningful = run?.ca_result?.delta?.new_meaningful_trends
  return Array.isArray(newlyMeaningful) && newlyMeaningful.some((item: any) => item?.canonical_id === canonicalId)
}

const latestContentTrends = computed<CiTrendRow[]>(() => {
  const ciTestsById = new Map(filteredTests.value.filter(t => t.testType === 'content_intelligence').map(t => [t.id, t] as const))
  return historicalRuns.value
    .flatMap(run => {
      const test = ciTestsById.get(run.test_id)
      const trends = Array.isArray(run.ca_result?.scores?.trend_scores) ? run.ca_result.scores.trend_scores : []
      if (!test || !trends.length) return []
      return trends.map((trend: any, trendIndex: number) => ({
        id: `${run.test_id}-${run.created_at}-trend-${trendIndex}`,
        test,
        topic: String(trend?.topic || 'Untitled trend'),
        label: getCiInsightLabel(trend?.topic_label, trend?.topic, 'Content trend'),
        detail: String(trend?.gap || trend?.recommendation || ''),
        isNew: trendIsNewInRun(run, trend),
        trendIndex,
        runCreatedAt: run.created_at,
        latestRunAt: run.created_at,
      }))
    })
    .sort((a, b) => new Date(b.latestRunAt).getTime() - new Date(a.latestRunAt).getTime())
})

const latestContentGaps = computed<CiGapRow[]>(() => {
  const ciTestsById = new Map(filteredTests.value.filter(t => t.testType === 'content_intelligence').map(t => [t.id, t] as const))
  return historicalRuns.value
    .flatMap(run => {
      const test = ciTestsById.get(run.test_id)
      if (!test) return []
      const rows: CiGapRow[] = []
      const trends = Array.isArray(run.ca_result?.scores?.trend_scores) ? run.ca_result.scores.trend_scores : []
      trends.forEach((trend: any, trendIndex: number) => {
        const recommendation = String(trend?.recommendation || trend?.gap || '').trim()
        if (!recommendation) return
        rows.push({
          id: `${run.test_id}-${run.created_at}-gap-trend-${trendIndex}`,
          test,
          recommendation,
          label: getCiInsightLabel(trend?.recommendation_label || trend?.topic_label, trend?.topic, 'Content gap'),
          context: String(trend?.topic || getHostname(test.url)),
          isImportant: rows.length === 0,
          trendIndex,
          runCreatedAt: run.created_at,
          latestRunAt: run.created_at,
        })
      })
      const recs = Array.isArray(run.ca_result?.scores?.top_recommendations) ? run.ca_result.scores.top_recommendations : []
      const recLabels = Array.isArray(run.ca_result?.scores?.top_recommendation_labels) ? run.ca_result.scores.top_recommendation_labels : []
      recs.forEach((rec: any, recIndex: number) => {
        const recommendation = String(typeof rec === 'object' && rec !== null ? rec.recommendation || rec.text || '' : rec || '').trim()
        if (!recommendation) return
        rows.push({
          id: `${run.test_id}-${run.created_at}-gap-rec-${recIndex}`,
          test,
          recommendation,
          label: getCiInsightLabel(
            (typeof rec === 'object' && rec !== null ? rec.label || rec.recommendation_label : '') || recLabels[recIndex],
            recommendation,
            'Content recommendation',
          ),
          context: getHostname(test.url),
          isImportant: rows.length === 0,
          trendIndex: null,
          runCreatedAt: run.created_at,
          latestRunAt: run.created_at,
        })
      })
      return rows
    })
    .sort((a, b) => new Date(b.latestRunAt).getTime() - new Date(a.latestRunAt).getTime())
})

const acTotalPagesTracked = computed(() => acPagesByMentionRate.value.length)
const acMentionedPages = computed(() => acPagesByMentionRate.value.filter(page => page.mentionRate > 0).length)
const acNotMentionedPages = computed(() => acPagesByMentionRate.value.filter(page => page.mentionRate === 0).length)
const acMentionedPagesPercent = computed(() => acTotalPagesTracked.value > 0
  ? Math.ceil((acMentionedPages.value / acTotalPagesTracked.value) * 100)
  : 0)
const acNotMentionedPagesPercent = computed(() => acTotalPagesTracked.value > 0
  ? Math.ceil((acNotMentionedPages.value / acTotalPagesTracked.value) * 100)
  : 0)

function getMentionRatePillClass(rate: number | null): string {
  if (rate == null) return 'pill-idle'
  const band = visibilityRateToBand(rate)
  return band ? `pill-ci-${band.toLowerCase()}` : 'pill-idle'
}

// All CI tests with runs in the selected time range (filtered by domain/tag)
const allCiTests = computed(() => {
  return [...filteredTests.value]
    .filter(t => t.testType === 'content_intelligence' && testHasRunsInRange(t))
    .sort((a, b) => {
      const aDate = a.lastRun ? new Date(a.lastRun).getTime() : 0
      const bDate = b.lastRun ? new Date(b.lastRun).getTime() : 0
      return bDate - aDate
    })
})

function acResultIsErrored(result: any): boolean {
  const err = typeof result?.error === 'string' ? result.error.trim() : ''
  if (err.length > 0) return true
  if (typeof result?.__has_response === 'boolean') return !result.__has_response
  const text = typeof result?.response_text === 'string' ? result.response_text : ''
  return text.length === 0
}

function acResultIsMentioned(result: any): boolean {
  return Boolean(
    result?.mentioned ||
    result?.body_mentions?.brand_mentioned ||
    result?.citation_mentions?.brand_mentioned ||
    result?.citation_mentions?.url_mentioned ||
    result?.citation_mentions?.domain_mentioned
  )
}

function normalizePromptKey(prompt: string): string {
  return prompt.trim().replace(/\s+/g, ' ').toLowerCase()
}

function platformSortRank(platform: string): number {
  const order = ['perplexity', 'openai', 'grok', 'gemini']
  const idx = order.indexOf(platform)
  return idx >= 0 ? idx : order.length
}

function pickFocusResult(results: any[]): any | null {
  return results.find(r => !acResultIsErrored(r) && acResultIsMentioned(r)) ||
    results.find(r => !acResultIsErrored(r)) ||
    results[0] || null
}

function getPromptSignalMatches(results: any[]): Record<PromptSignalKey, boolean> {
  const successful = results.filter(r => !acResultIsErrored(r))
  return {
    brand_in_body: successful.some(r => r?.body_mentions?.brand_mentioned),
    brand_in_citations: successful.some(r => r?.citation_mentions?.brand_mentioned),
    domain_in_citations: successful.some(r => r?.citation_mentions?.domain_mentioned),
    url_in_citations: successful.some(r => r?.citation_mentions?.url_mentioned),
  }
}

function getResultSignalMatches(result: any): Record<PromptSignalKey, boolean> {
  if (acResultIsErrored(result)) return emptyPromptSignalMatches()
  return {
    brand_in_body: Boolean(result?.body_mentions?.brand_mentioned),
    brand_in_citations: Boolean(result?.citation_mentions?.brand_mentioned),
    domain_in_citations: Boolean(result?.citation_mentions?.domain_mentioned),
    url_in_citations: Boolean(result?.citation_mentions?.url_mentioned),
  }
}

function groupResultsByPrompt(results: any[], llmFilter = ''): Array<{ prompt: string; results: any[] }> {
  const groups = new Map<string, { prompt: string; results: any[] }>()
  for (const result of results) {
    const platform = typeof result?.platform === 'string' ? result.platform : ''
    if (llmFilter && platform !== llmFilter) continue
    const prompt = typeof result?.prompt === 'string' && result.prompt.trim()
      ? result.prompt.trim()
      : 'Untitled prompt'
    const key = normalizePromptKey(prompt)
    if (!groups.has(key)) groups.set(key, { prompt, results: [] })
    groups.get(key)!.results.push(result)
  }
  return Array.from(groups.values())
}

function getResultCompetitorMentions(result: any): { names: string[]; inBody: number; inCitations: number } {
  const mentions = result?.competitor_mentions || {}
  const inBody = Array.isArray(mentions.in_body) ? mentions.in_body.filter(Boolean) : []
  const inCitations = Array.isArray(mentions.in_citations) ? mentions.in_citations.filter(Boolean) : []
  return {
    names: Array.from(new Set([...inBody, ...inCitations])),
    inBody: inBody.length,
    inCitations: inCitations.length,
  }
}

const emptyPromptSignalMatches = (): Record<PromptSignalKey, boolean> => ({
  brand_in_body: false,
  brand_in_citations: false,
  domain_in_citations: false,
  url_in_citations: false,
})

const promptPerformanceBaseRows = computed<PromptPerformanceRow[]>(() => {
  const llmFilter = selectedLlm.value
  const acTestsById = new Map(
    filteredTests.value
      .filter(t => t.testType === 'ai_citations')
      .map(t => [t.id, t] as const)
  )

  const rows = new Map<string, Omit<PromptPerformanceRow, 'mentionRate' | 'historySlots' | 'platforms' | 'competitorMentionRate' | 'competitorNames'> & { rawSlots: PromptHistorySlot[]; platformSet: Set<string>; competitorSet: Set<string> }>()

  for (const run of historicalRuns.value) {
    const test = acTestsById.get(run.test_id)
    if (!test) continue
    const results = Array.isArray(run.ca_result?.results) ? run.ca_result.results : []
    const runUrl = String(run.ca_result?.url || test.url || '')
    const runDomain = getHostname(runUrl || test.url)
    const resultsByPrompt = new Map<string, { prompt: string; results: any[] }>()

    for (const result of results) {
      const platform = typeof result?.platform === 'string' ? result.platform : ''
      if (llmFilter && platform !== llmFilter) continue

      const prompt = typeof result?.prompt === 'string' && result.prompt.trim()
        ? result.prompt.trim()
        : 'Untitled prompt'
      const promptKey = normalizePromptKey(prompt)
      if (!resultsByPrompt.has(promptKey)) {
        resultsByPrompt.set(promptKey, { prompt, results: [] })
      }
      resultsByPrompt.get(promptKey)!.results.push(result)
    }

    for (const { prompt, results: promptResults } of resultsByPrompt.values()) {
      const key = `${runUrl}::${normalizePromptKey(prompt)}`
      const successfulResults = promptResults.filter(result => !acResultIsErrored(result))
      const mentionedResults = successfulResults.filter(acResultIsMentioned)
      const status: PromptHistoryStatus = successfulResults.length === 0
        ? 'error'
        : mentionedResults.length > 0 ? 'mentioned' : 'not_mentioned'
      const focusResult = pickFocusResult(promptResults)

      if (!rows.has(key)) {
        rows.set(key, {
          id: key,
          test,
          domain: runDomain,
          url: runUrl,
          focusPlatform: focusResult?.platform || '',
          prompt,
          mentionedCount: 0,
          brandInBodyCount: 0,
          brandInCitationsCount: 0,
          successfulCount: 0,
          errorCount: 0,
          competitorMentionedCount: 0,
          competitorInBodyCount: 0,
          competitorInCitationsCount: 0,
          latestRunCreatedAt: run.created_at,
          signalMatches: emptyPromptSignalMatches(),
          rawSlots: [],
          platformSet: new Set<string>(),
          competitorSet: new Set<string>(),
        })
      }

      const row = rows.get(key)!
      row.test = test
      row.domain = runDomain
      row.latestRunCreatedAt = run.created_at
      row.focusPlatform = focusResult?.platform || row.focusPlatform
      row.signalMatches = getPromptSignalMatches(promptResults)
      row.rawSlots.push({ status, date: run.created_at, runCreatedAt: run.created_at })
      for (const result of promptResults) {
        const platform = typeof result?.platform === 'string' ? result.platform : ''
        if (platform) row.platformSet.add(platform)
        if (acResultIsErrored(result)) row.errorCount++
        else {
          row.successfulCount++
          if (acResultIsMentioned(result)) row.mentionedCount++
          if (result?.body_mentions?.brand_mentioned) row.brandInBodyCount++
          if (
            result?.citation_mentions?.brand_mentioned ||
            result?.citation_mentions?.url_mentioned ||
            result?.citation_mentions?.domain_mentioned
          ) row.brandInCitationsCount++
          const competitorMentions = getResultCompetitorMentions(result)
          if (competitorMentions.names.length > 0) row.competitorMentionedCount++
          row.competitorInBodyCount += competitorMentions.inBody
          row.competitorInCitationsCount += competitorMentions.inCitations
          for (const competitor of competitorMentions.names) row.competitorSet.add(competitor)
        }
      }
    }
  }

  return Array.from(rows.values())
    .map(row => {
      const latestFive = row.rawSlots.slice(-5)
      const padded: PromptHistorySlot[] = [
        ...Array.from({ length: Math.max(0, 5 - latestFive.length) }, () => ({ status: 'empty' as const, date: '', runCreatedAt: '' })),
        ...latestFive,
      ]
      return {
        ...row,
        platforms: Array.from(row.platformSet).sort((a, b) => platformSortRank(a) - platformSortRank(b)),
        mentionRate: row.successfulCount > 0 ? Math.ceil((row.mentionedCount / row.successfulCount) * 100) : null,
        competitorMentionRate: row.successfulCount > 0 && row.competitorMentionedCount > 0 ? Math.ceil((row.competitorMentionedCount / row.successfulCount) * 100) : null,
        competitorNames: Array.from(row.competitorSet).sort(),
        historySlots: padded,
      }
    })
    .sort((a, b) => new Date(b.latestRunCreatedAt).getTime() - new Date(a.latestRunCreatedAt).getTime())
})

const promptSignalStats = computed<Record<PromptSignalKey, number>>(() => {
  const counts: Record<PromptSignalKey, number> = {
    brand_in_body: 0,
    brand_in_citations: 0,
    domain_in_citations: 0,
    url_in_citations: 0,
  }
  for (const row of promptPerformanceBaseRows.value) {
    for (const signal of PROMPT_SIGNAL_DEFS) {
      if (row.signalMatches[signal.key]) counts[signal.key]++
    }
  }
  return counts
})

const promptPerformanceRows = computed<PromptPerformanceRow[]>(() => {
  const activeSignal = promptSignalFilter.value
  if (activeSignal === 'none') return promptPerformanceBaseRows.value
  return promptPerformanceBaseRows.value.filter(row => row.signalMatches[activeSignal])
})

const validPromptPerformanceRows = computed(() => promptPerformanceRows.value.filter(row => row.mentionRate != null))
const promptPerformanceTotalPrompts = computed(() => validPromptPerformanceRows.value.length)
const promptPerformanceMentionedPrompts = computed(() => validPromptPerformanceRows.value.filter(row => (row.mentionRate ?? 0) > 0).length)
const promptPerformanceNotMentionedPrompts = computed(() => validPromptPerformanceRows.value.filter(row => row.mentionRate === 0).length)
const promptPerformanceMentionedPercent = computed(() => promptPerformanceTotalPrompts.value > 0
  ? Math.ceil((promptPerformanceMentionedPrompts.value / promptPerformanceTotalPrompts.value) * 100)
  : 0)
const promptPerformanceNotMentionedPercent = computed(() => promptPerformanceTotalPrompts.value > 0
  ? Math.ceil((promptPerformanceNotMentionedPrompts.value / promptPerformanceTotalPrompts.value) * 100)
  : 0)

const promptNightingaleOption = computed(() => {
  const activeSignal = promptSignalFilter.value
  const chartSignals = activeSignal === 'none'
    ? PROMPT_SIGNAL_DEFS
    : PROMPT_SIGNAL_DEFS.filter(signal => signal.key === activeSignal)
  const counts: Record<PromptSignalKey, number> = {
    brand_in_body: 0,
    brand_in_citations: 0,
    domain_in_citations: 0,
    url_in_citations: 0,
  }
  for (const row of promptPerformanceRows.value) {
    for (const signal of PROMPT_SIGNAL_DEFS) {
      if (row.signalMatches[signal.key]) counts[signal.key]++
    }
  }
  const data = chartSignals
    .map(signal => ({
      value: counts[signal.key],
      name: signal.label,
      itemStyle: { color: getPromptSignalColor(signal.key) },
    }))
    .filter(d => d.value > 0)

  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => `${p.name}: ${p.value} prompt${p.value === 1 ? '' : 's'} (${Math.round(p.percent)}%)`,
      confine: true,
      appendToBody: true,
    },
    legend: { show: false },
    series: [{
      type: 'pie',
      radius: ['20%', '70%'],
      center: ['50%', '50%'],
      roseType: 'radius',
      itemStyle: { borderRadius: 4 },
      label: { show: false },
      labelLine: { show: false },
      data,
      color: chartSignals.map(signal => getPromptSignalColor(signal.key)),
    }],
  }
})

const promptAreaOption = computed(() => {
  const acTestIds = new Set(filteredTests.value.filter(t => t.testType === 'ai_citations').map(t => t.id))
  const llmFilter = selectedLlm.value
  const activeSignal = promptSignalFilter.value
  const days = lastDays.value

  const dayData = days.map(day => {
    const runsOnDay = historicalRuns.value.filter(r =>
      acTestIds.has(r.test_id) && r.created_at.startsWith(day.date)
    )
    let brandInBody = 0, brandInCitations = 0, urlInCitations = 0, domainInCitations = 0
    const incrementSignal = (signal: PromptSignalKey) => {
      if (signal === 'brand_in_body') brandInBody++
      else if (signal === 'brand_in_citations') brandInCitations++
      else if (signal === 'url_in_citations') urlInCitations++
      else if (signal === 'domain_in_citations') domainInCitations++
    }
    for (const run of runsOnDay) {
      const results = Array.isArray(run.ca_result?.results) ? run.ca_result.results : []
      for (const group of groupResultsByPrompt(results, llmFilter)) {
        const matches = getPromptSignalMatches(group.results)
        if (activeSignal !== 'none') {
          if (matches[activeSignal]) incrementSignal(activeSignal)
          continue
        }
        for (const signal of PROMPT_SIGNAL_DEFS) {
          if (matches[signal.key]) incrementSignal(signal.key)
        }
      }
    }
    return { day: day.label, brandInBody, brandInCitations, urlInCitations, domainInCitations }
  })

  const allSeries = [
    { name: 'Brand in Body', signalKey: 'brand_in_body' as const, key: 'brandInBody', color: AC_COLORS.brandInBody },
    { name: 'Brand in Citations', signalKey: 'brand_in_citations' as const, key: 'brandInCitations', color: AC_COLORS.brandInCitations },
    { name: 'Exact URL in Citations', signalKey: 'url_in_citations' as const, key: 'urlInCitations', color: AC_COLORS.urlInCitations },
    { name: 'Domain in Citations', signalKey: 'domain_in_citations' as const, key: 'domainInCitations', color: AC_COLORS.domainInCitations },
  ]
  const chartSeries = activeSignal === 'none'
    ? allSeries
    : allSeries.filter(series => series.signalKey === activeSignal)
  const labelInterval = selectedTimeRange.value <= 7 ? 0 : selectedTimeRange.value <= 30 ? 6 : 13

  return {
    tooltip: { trigger: 'axis', confine: true, appendToBody: true },
    legend: {
      data: chartSeries.map(s => s.name),
      textStyle: { color: '#a1a1aa', fontSize: 10 },
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      bottom: 0,
    },
    grid: { left: 40, right: 16, top: 16, bottom: 50 },
    xAxis: {
      type: 'category',
      data: dayData.map(d => d.day),
      axisLine: { lineStyle: { color: '#3f3f46' } },
      axisLabel: { color: '#a1a1aa', fontSize: 10, interval: labelInterval, rotate: selectedTimeRange.value > 7 ? 45 : 0 },
    },
    yAxis: { type: 'value', axisLine: { show: false }, splitLine: { lineStyle: { color: '#27272a' } }, axisLabel: { color: '#a1a1aa', fontSize: 10 } },
    series: chartSeries.map(s => ({
      name: s.name,
      type: 'bar',
      stack: 'Total',
      emphasis: { focus: 'series' },
      data: dayData.map(d => (d as any)[s.key]),
      itemStyle: { color: s.color, borderRadius: [2, 2, 0, 0] },
      barWidth: selectedTimeRange.value <= 7 ? '60%' : '80%',
    })),
  }
})

const hasPromptChartData = computed(() => {
  const data = (promptNightingaleOption.value.series[0]?.data ?? []) as Array<{ value: number }>
  return data.some(d => d.value > 0)
})

const acPlatformPerformance = computed(() => {
  if (promptPerformanceBaseRows.value.length === 0) return []
  const acTestIds = new Set(filteredTests.value.filter(t => t.testType === 'ai_citations').map(t => t.id))
  const stats = new Map(PROMPT_PLATFORM_DEFS.map(platform => [platform.key, {
    ...platform,
    totalPrompts: 0,
    mentionedCount: 0,
    pages: new Set<string>(),
  }]))

  for (const run of historicalRuns.value) {
    if (!acTestIds.has(run.test_id)) continue
    const runUrl = String(run.ca_result?.url || filteredTests.value.find(t => t.id === run.test_id)?.url || '')
    const results = Array.isArray(run.ca_result?.results) ? run.ca_result.results : []
    for (const result of results) {
      const platformKey = result?.platform as PromptPlatformKey
      const stat = stats.get(platformKey)
      if (!stat) continue
      if (runUrl) stat.pages.add(runUrl)
      if (acResultIsErrored(result)) continue
      stat.totalPrompts++
      if (acResultIsMentioned(result)) stat.mentionedCount++
    }
  }

  return Array.from(stats.values()).map(stat => ({
    key: stat.key,
    label: stat.label,
    color: stat.color,
    totalPrompts: stat.totalPrompts,
    mentionedCount: stat.mentionedCount,
    pageCount: stat.pages.size,
    mentionRate: stat.totalPrompts > 0 ? Math.ceil((stat.mentionedCount / stat.totalPrompts) * 100) : 0,
  }))
})

const PROMPT_INSIGHTS_PER_PAGE = 5
const PROMPT_INSIGHTS_MAX = 10

const bestPerformingPrompts = computed(() => {
  return [...validPromptPerformanceRows.value]
    .filter(row => (row.mentionRate ?? 0) > 0)
    .sort((a, b) => {
      if ((b.mentionRate ?? 0) !== (a.mentionRate ?? 0)) return (b.mentionRate ?? 0) - (a.mentionRate ?? 0)
      if (b.brandInBodyCount !== a.brandInBodyCount) return b.brandInBodyCount - a.brandInBodyCount
      if (b.brandInCitationsCount !== a.brandInCitationsCount) return b.brandInCitationsCount - a.brandInCitationsCount
      return new Date(b.latestRunCreatedAt).getTime() - new Date(a.latestRunCreatedAt).getTime()
    })
    .slice(0, PROMPT_INSIGHTS_MAX)
})

const topCompetitorPrompts = computed(() => {
  return [...validPromptPerformanceRows.value]
    .filter(row => (row.competitorMentionRate ?? 0) > 0)
    .sort((a, b) => {
      if ((b.competitorMentionRate ?? 0) !== (a.competitorMentionRate ?? 0)) return (b.competitorMentionRate ?? 0) - (a.competitorMentionRate ?? 0)
      if (b.competitorInBodyCount !== a.competitorInBodyCount) return b.competitorInBodyCount - a.competitorInBodyCount
      if (b.competitorInCitationsCount !== a.competitorInCitationsCount) return b.competitorInCitationsCount - a.competitorInCitationsCount
      return new Date(b.latestRunCreatedAt).getTime() - new Date(a.latestRunCreatedAt).getTime()
    })
    .slice(0, PROMPT_INSIGHTS_MAX)
})

function togglePromptSignalFilter(signal: PromptSignalKey) {
  if (promptSignalStats.value[signal] === 0) return
  promptSignalFilter.value = promptSignalFilter.value === signal ? 'none' : signal
}

function getPromptSlotSymbol(status: PromptHistoryStatus): string {
  if (status === 'mentioned') return '✓'
  if (status === 'not_mentioned') return '✕'
  if (status === 'error') return '!'
  return '·'
}

function getPromptSlotTitle(slot: PromptHistorySlot): string {
  if (slot.status === 'empty') return 'No run yet'
  const label = slot.status === 'mentioned' ? 'Mentioned' : slot.status === 'not_mentioned' ? 'Not mentioned' : 'Provider error'
  return `${label} · ${formatDate(new Date(slot.date))}`
}

function getPromptHistoryLabel(row: PromptPerformanceRow): string {
  return row.historySlots.map(slot => getPromptSlotSymbol(slot.status)).join(' - ')
}

function getAcPageSlotTitle(slot: AcPageMentionRateSlot): string {
  if (slot.mentionRate == null) return 'No run yet'
  return `${slot.mentionRate}% mention rate · ${formatDate(new Date(slot.date))}`
}

function getAcPageHistoryLabel(page: AcPageMentionRate): string {
  return page.historySlots.map(slot => slot.mentionRate == null ? 'No run' : `${slot.mentionRate}%`).join(' - ')
}

function getCiSlotTitle(slot: CiScoreSlot): string {
  if (!slot.band) return 'No run yet'
  const score = slot.score == null ? '' : ` · ${slot.score}`
  return `${getCompactBandLabel(slot.band)}${score} · ${formatDate(new Date(slot.date))}`
}

function getCiPageHistoryLabel(row: CiPageScore): string {
  return row.historySlots.map(slot => slot.band ? getCompactBandLabel(slot.band) : 'No run').join(' - ')
}

function getCiHistorySlotsForTest(testId: string): CiScoreSlot[] {
  const runs = historicalRuns.value
    .filter(run => run.test_id === testId)
    .sort((a, b) => new Date(a.created_at).getTime() - new Date(b.created_at).getTime())
  const latestFive = runs.slice(-5).map(run => ({
    band: getCiRunBand(run),
    score: typeof run.overall_score === 'number' ? run.overall_score : null,
    date: run.created_at,
    runCreatedAt: run.created_at,
  }))
  return [
    ...Array.from({ length: Math.max(0, 5 - latestFive.length) }, () => ({ band: null, score: null, date: '', runCreatedAt: '' })),
    ...latestFive,
  ]
}

function getCiHistoryLabelForTest(testId: string): string {
  return getCiHistorySlotsForTest(testId).map(slot => slot.band ? getCompactBandLabel(slot.band) : 'No run').join(' - ')
}

function selectPromptPerformanceRow(row: PromptPerformanceRow) {
  if (row.test.activityRun) {
    emit('selectRun', row.test.activityRun)
    return
  }
  emit('selectTest', row.test, {
    testId: row.test.id,
    platform: row.focusPlatform || row.platforms[0] || '',
    prompt: row.prompt,
    runCreatedAt: row.latestRunCreatedAt,
  })
}

function selectAcPageRow(row: AcPageMentionRate) {
  if (row.test.activityRun) {
    emit('selectRun', row.test.activityRun)
    return
  }
  emit('selectTest', row.test, {
    testId: row.test.id,
    runCreatedAt: row.latestRunAt,
  })
}

function selectCiTrendRow(row: CiTrendRow) {
  if (row.test.activityRun) {
    emit('selectRun', row.test.activityRun)
    return
  }
  emit('selectTest', row.test, {
    type: 'ci_trend',
    testId: row.test.id,
    runCreatedAt: row.runCreatedAt,
    trendIndex: row.trendIndex,
  })
}

function selectCiGapRow(row: CiGapRow) {
  if (row.test.activityRun) {
    emit('selectRun', row.test.activityRun)
    return
  }
  emit('selectTest', row.test, {
    type: 'ci_recommendations',
    testId: row.test.id,
    runCreatedAt: row.runCreatedAt,
  })
}

function selectCiScoreRow(row: CiPageScore) {
  if (row.test.activityRun) {
    emit('selectRun', row.test.activityRun)
    return
  }
  emit('selectTest', row.test, {
    type: 'ci_recommendations',
    testId: row.test.id,
    runCreatedAt: row.latestRunAt,
  })
}

// Pagination state
const acTestPage = ref(0)
const ciTestPage = ref(0)
const promptPerformancePage = ref(0)
const topAcPagesPage = ref(0)
const lowestAcPagesPage = ref(0)
const topCiPagesPage = ref(0)
const lowestCiPagesPage = ref(0)
const recentAcRunsPage = ref(0)
const recentCiRunsPage = ref(0)
const ciTrendsPage = ref(0)
const ciGapsPage = ref(0)
const bestPromptsPage = ref(0)
const competitorPromptsPage = ref(0)

// Paginated AC tests for display
const paginatedAcTests = computed(() => {
  const start = acTestPage.value * TESTS_PER_PAGE
  return allAcTests.value.slice(start, start + TESTS_PER_PAGE)
})

// Paginated CI tests for display
const paginatedCiTests = computed(() => {
  const start = ciTestPage.value * TESTS_PER_PAGE
  return allCiTests.value.slice(start, start + TESTS_PER_PAGE)
})

// Total pages
const acTestTotalPages = computed(() => Math.ceil(allAcTests.value.length / TESTS_PER_PAGE))
const ciTestTotalPages = computed(() => Math.ceil(allCiTests.value.length / TESTS_PER_PAGE))

const paginatedPromptPerformanceRows = computed(() => {
  const start = promptPerformancePage.value * PROMPTS_PER_PAGE
  return promptPerformanceRows.value.slice(start, start + PROMPTS_PER_PAGE)
})

const promptPerformanceTotalPages = computed(() => Math.ceil(promptPerformanceRows.value.length / PROMPTS_PER_PAGE))

const paginatedBestPerformingPrompts = computed(() => {
  const start = bestPromptsPage.value * PROMPT_INSIGHTS_PER_PAGE
  return bestPerformingPrompts.value.slice(start, start + PROMPT_INSIGHTS_PER_PAGE)
})

const paginatedTopCompetitorPrompts = computed(() => {
  const start = competitorPromptsPage.value * PROMPT_INSIGHTS_PER_PAGE
  return topCompetitorPrompts.value.slice(start, start + PROMPT_INSIGHTS_PER_PAGE)
})

const bestPerformingPromptsTotalPages = computed(() => Math.ceil(bestPerformingPrompts.value.length / PROMPT_INSIGHTS_PER_PAGE))
const topCompetitorPromptsTotalPages = computed(() => Math.ceil(topCompetitorPrompts.value.length / PROMPT_INSIGHTS_PER_PAGE))

const paginatedTopAcPages = computed(() => {
  const start = topAcPagesPage.value * TESTS_PER_PAGE
  return topAcPages.value.slice(start, start + TESTS_PER_PAGE)
})

const paginatedLowestAcPages = computed(() => {
  const start = lowestAcPagesPage.value * TESTS_PER_PAGE
  return lowestAcPages.value.slice(start, start + TESTS_PER_PAGE)
})

const paginatedTopCiPages = computed(() => {
  const start = topCiPagesPage.value * TESTS_PER_PAGE
  return topCiPages.value.slice(start, start + TESTS_PER_PAGE)
})

const paginatedLowestCiPages = computed(() => {
  const start = lowestCiPagesPage.value * TESTS_PER_PAGE
  return lowestCiPages.value.slice(start, start + TESTS_PER_PAGE)
})

const recentAcRuns = computed(() => {
  return activityRuns.value
    .filter(item => item.kind === 'saved_test_run' || item.kind === 'visibility_run')
    .filter(item => activityRunMatchesFilters(item, 'ai_citations'))
    .sort((a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime())
})

const recentCiRuns = computed(() => {
  return activityRuns.value
    .filter(item => item.kind === 'saved_test_run' || item.kind === 'content_run')
    .filter(item => activityRunMatchesFilters(item, 'content_intelligence'))
    .sort((a, b) => new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime())
})

const paginatedRecentAcRuns = computed(() => {
  const start = recentAcRunsPage.value * RECENT_ACTIVITY_PER_PAGE
  return recentAcRuns.value.slice(start, start + RECENT_ACTIVITY_PER_PAGE)
})

const paginatedRecentCiRuns = computed(() => {
  const start = recentCiRunsPage.value * RECENT_ACTIVITY_PER_PAGE
  return recentCiRuns.value.slice(start, start + RECENT_ACTIVITY_PER_PAGE)
})

const paginatedLatestContentTrends = computed(() => {
  const start = ciTrendsPage.value * TESTS_PER_PAGE
  return latestContentTrends.value.slice(start, start + TESTS_PER_PAGE)
})

const paginatedLatestContentGaps = computed(() => {
  const start = ciGapsPage.value * TESTS_PER_PAGE
  return latestContentGaps.value.slice(start, start + TESTS_PER_PAGE)
})

const topAcPagesTotalPages = computed(() => Math.ceil(topAcPages.value.length / TESTS_PER_PAGE))
const lowestAcPagesTotalPages = computed(() => Math.ceil(lowestAcPages.value.length / TESTS_PER_PAGE))
const topCiPagesTotalPages = computed(() => Math.ceil(topCiPages.value.length / TESTS_PER_PAGE))
const lowestCiPagesTotalPages = computed(() => Math.ceil(lowestCiPages.value.length / TESTS_PER_PAGE))
const recentAcRunsTotalPages = computed(() => Math.ceil(recentAcRuns.value.length / RECENT_ACTIVITY_PER_PAGE))
const recentCiRunsTotalPages = computed(() => Math.ceil(recentCiRuns.value.length / RECENT_ACTIVITY_PER_PAGE))
const latestContentTrendsTotalPages = computed(() => Math.ceil(latestContentTrends.value.length / TESTS_PER_PAGE))
const latestContentGapsTotalPages = computed(() => Math.ceil(latestContentGaps.value.length / TESTS_PER_PAGE))

// Reset pagination when filters change
watch([selectedDomain, selectedTag, selectedLlm, selectedTimeRange, promptSignalFilter], () => {
  acTestPage.value = 0
  ciTestPage.value = 0
  promptPerformancePage.value = 0
  topAcPagesPage.value = 0
  lowestAcPagesPage.value = 0
  topCiPagesPage.value = 0
  lowestCiPagesPage.value = 0
  recentAcRunsPage.value = 0
  recentCiRunsPage.value = 0
  ciTrendsPage.value = 0
  ciGapsPage.value = 0
  bestPromptsPage.value = 0
  competitorPromptsPage.value = 0
  animatePromptPerformanceContent()
})

// Next scheduled test (soonest next run, excluding TM)
const nextScheduled = computed<NextScheduled | undefined>(() => {
  const scheduled = props.tests.filter(t => (t.schedule === 'daily' || t.schedule === 'weekly') && t.testType !== 'technical_monitoring')
  if (scheduled.length === 0) return undefined
  const [firstScheduled, ...restScheduled] = scheduled
  if (!firstScheduled) return undefined
  let best = firstScheduled
  let bestTime = nextRunTime(best)
  for (const scheduledTest of restScheduled) {
    const nt = nextRunTime(scheduledTest)
    if (nt.getTime() < bestTime.getTime()) {
      best = scheduledTest
      bestTime = nt
    }
  }
  return { test: best, time: bestTime }
})

function formatDate(dt: Date): string {
  return dt.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit'
  })
}

function nextRunTime(test: ITest): Date {
  const now = new Date()
  if (!test.schedule || (test.schedule !== 'daily' && test.schedule !== 'weekly')) {
    return new Date(8640000000000000) // max date => not scheduled
  }
  if (!test.lastRun) return now
  const last = new Date(test.lastRun)
  const ms = test.schedule === 'daily' ? 24 * 3600 * 1000 : 7 * 24 * 3600 * 1000
  return new Date(last.getTime() + ms)
}

// Empty-state card handlers: hand off to CreateForm via the existing
// template mechanism so App.vue's handleTemplateSelectFromWelcome opens
// the form and pre-selects the test type.
function handleStartCI() {
  emit('selectTemplate', { name: '', testType: 'content_intelligence' } as TestTemplate)
}

function handleStartAC() {
  emit('selectTemplate', { name: '', testType: 'ai_citations' } as TestTemplate)
}

// ═══════════════════════════════════════════════════════════════════════════
// ECharts: Dynamic Historical Data (7/30/90 days)
// ═══════════════════════════════════════════════════════════════════════════

interface DayData {
  date: string  // YYYY-MM-DD
  label: string // Dynamic label based on range
}

// Generate last N days with appropriate labels.
// Uses UTC calendar days so buckets align with run.created_at (UTC timestamps).
function getLastDays(numDays: number): DayData[] {
  const days: DayData[] = []
  const now = new Date()
  for (let i = numDays - 1; i >= 0; i--) {
    const d = new Date(now)
    d.setUTCDate(d.getUTCDate() - i)

    let label: string
    if (numDays <= 7) {
      label = d.toLocaleDateString('en-US', { weekday: 'short', timeZone: 'UTC' })
    } else {
      label = d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
    }

    days.push({
      date: d.toISOString().split('T')[0]!,
      label
    })
  }
  return days
}

// Computed: days array based on selected time range
const lastDays = computed(() => getLastDays(selectedTimeRange.value))

// Historical run data (loaded from Supabase)
interface HistoricalRun {
  test_id: string
  test_type?: 'ai_citations' | 'content_intelligence' | null
  created_at: string
  ca_result: any
  overall_score: number | null
  overall_band: string | null
  activity_id?: string | null
  activity_run?: ActivityRunItem | null
}
// Store all runs (last 90 days - max range) to avoid refetching on filter changes
const allRuns = ref<HistoricalRun[]>([])
const isDashboardLoading = ref(true)  // Prevent KPI "zero blink" during data fetch
const dashboardAllRuns = computed(() => [...allRuns.value, ...activityDashboardHistoricalRuns.value])

watch(isDashboardLoading, (loading, wasLoading) => {
  if (!loading && wasLoading) animatePromptPerformanceContent()
})

// Computed: filter allRuns by time range AND filtered test IDs (client-side, instant)
// Window aligns with getLastDays: start = 00:00:00 UTC of (today - N + 1) days.
const historicalRuns = computed(() => {
  const startDate = new Date()
  startDate.setUTCDate(startDate.getUTCDate() - (selectedTimeRange.value - 1))
  startDate.setUTCHours(0, 0, 0, 0)
  const startIso = startDate.toISOString()

  const filteredTestIds = new Set(filteredTests.value.map(t => t.id))

  return dashboardAllRuns.value.filter(r =>
    r.created_at >= startIso && filteredTestIds.has(r.test_id)
  )
})

// Keep the prompt signal filter valid after dashboard filters/time range change.
// This watcher must live after `historicalRuns`: Vue evaluates watched computed
// sources immediately, and promptSignalStats depends on promptPerformanceBaseRows
// which reads historicalRuns.
watch(promptSignalStats, (stats) => {
  const activeSignal = promptSignalFilter.value
  if (activeSignal !== 'none' && stats[activeSignal] === 0) {
    promptSignalFilter.value = 'none'
  }
})

// Per-range data availability for the current dashboard view (AC or CI).
// When an LLM filter is active on the AC view, existence of a `runs` row is
// not enough: we also require at least one result inside `ca_result.results`
// carrying the selected platform, otherwise the charts render empty while the
// range button looks enabled. No platform check when no LLM filter is set,
// which preserves the existing behaviour for null/empty-payload runs.
const rangeAvailability = computed(() => {
  const testType = dashboardView.value === 'ci' ? 'content_intelligence' : 'ai_citations'
  const testIds = new Set(filteredTests.value.filter(t => t.testType === testType).map(t => t.id))
  const llmFilter = dashboardView.value !== 'ci' ? selectedLlm.value : ''
  const cutoffIso = (days: number) => {
    const d = new Date()
    d.setUTCDate(d.getUTCDate() - (days - 1))
    d.setUTCHours(0, 0, 0, 0)
    return d.toISOString()
  }
  const runHasPlatform = (r: HistoricalRun, platform: string) => {
    const results = r.ca_result?.results
    if (!Array.isArray(results)) return false
    return results.some((x: any) => x?.platform === platform)
  }
  const hasData = (days: number) => {
    if (testIds.size === 0) return false
    const iso = cutoffIso(days)
    return dashboardAllRuns.value.some(r =>
      testIds.has(r.test_id) &&
      r.created_at >= iso &&
      (!llmFilter || runHasPlatform(r, llmFilter))
    )
  }
  return { 7: hasData(7), 30: hasData(30), 90: hasData(90) } as Record<TimeRange, boolean>
})

// Auto-fallback: widen range if current has no data (7→30→90). Never auto-narrow.
watch(rangeAvailability, (avail) => {
  if (dashboardAllRuns.value.length === 0) return
  if (avail[selectedTimeRange.value]) return
  if (selectedTimeRange.value === 7) {
    selectedTimeRange.value = avail[30] ? 30 : 90
  } else if (selectedTimeRange.value === 30) {
    selectedTimeRange.value = 90
  }
})

// Load all runs for ALL tests once (90 days max) - only refetch when test list changes
async function loadHistoricalData() {
  // Only show loading state on initial load (no data yet)
  // On refetches, keep showing old data until new arrives (SWR pattern)
  const isInitialLoad = allRuns.value.length === 0
  if (isInitialLoad) {
    isDashboardLoading.value = true
  }
  // Use ALL tests, not filtered - we filter client-side
  const testIds = props.tests.map(t => t.id)
  if (!testIds.length) {
    allRuns.value = []
    isDashboardLoading.value = false
    return
  }

  // Always fetch 90 days (max range) so we can filter client-side.
  // Use UTC here to match the downstream filters (`historicalRuns` and
  // `rangeAvailability` both cut on UTC midnight). Using local time would
  // trim up to ~14h of the oldest-edge window for users east of UTC.
  const startDate = new Date()
  startDate.setUTCDate(startDate.getUTCDate() - 90)
  startDate.setUTCHours(0, 0, 0, 0)

  try {
    const rpcResult = await supabaseDb.rpc('get_runs_dashboard', {
      test_ids: testIds,
      since: startDate.toISOString(),
    })
    let data = rpcResult.data
    let error = rpcResult.error

    if (error) {
      console.warn('Dashboard RPC failed; falling back to direct runs fetch:', error.message)
      const fallback = await supabaseDb
        .from('runs')
        .select('test_id, created_at, ca_result, overall_score, overall_band')
        .in('test_id', testIds)
        .gte('created_at', startDate.toISOString())
        .order('created_at', { ascending: true })
      data = fallback.data
      error = fallback.error
    }

    if (!error && data) {
      allRuns.value = data as HistoricalRun[]
      // Handle initial load edge case: if rangeAvailability doesn't change
      // (e.g., all-false before and after), the watcher won't fire.
      // Correct range synchronously BEFORE clearing loading state to avoid flicker.
      const avail = rangeAvailability.value
      if (!avail[selectedTimeRange.value]) {
        if (avail[7]) selectedTimeRange.value = 7
        else if (avail[30]) selectedTimeRange.value = 30
        else selectedTimeRange.value = 90
      }
    }
  } catch (err) {
    console.error('Failed to load historical data:', err)
  } finally {
    isDashboardLoading.value = false
  }
}

// Reload only when the TEST LIST changes (new test added/deleted)
// Tag/domain/LLM/time changes are all handled client-side in historicalRuns computed
watch(() => props.tests.map(t => t.id).join(','), () => {
  loadHistoricalData()
  void loadActivityRuns()
}, { immediate: true })

// Refetch when any test's lastRun changes (a test was just executed)
watch(() => props.tests.map(t => t.lastRun || '').join(','), () => {
  loadHistoricalData()
  void loadActivityRuns()
})

// Prompt/AC mention type colors: green for brand, blue for URL/domain
const AC_COLORS = {
  brandInBody: '#22c55e',      // Green
  brandInCitations: '#10b981', // Teal green
  urlInCitations: '#0ea5e9',   // Sky blue
  domainInCitations: '#3b82f6' // Blue
}

function getPromptSignalColor(signal: PromptSignalKey): string {
  if (signal === 'brand_in_body') return AC_COLORS.brandInBody
  if (signal === 'brand_in_citations') return AC_COLORS.brandInCitations
  if (signal === 'url_in_citations') return AC_COLORS.urlInCitations
  return AC_COLORS.domainInCitations
}

// ═══════════════════════════════════════════════════════════════════════════
// AC Aggregated Charts: Cited Domains (Half-Doughnut) & Competitors (Scatter)
// ═══════════════════════════════════════════════════════════════════════════

// Aggregate cited domains across ALL filtered AC tests (respects tag/domain/time/LLM filters)
const acAggregatedCitedDomains = computed(() => {
  const llmFilter = selectedLlm.value
  const acRuns = historicalRuns.value.filter(r => {
    const test = filteredTests.value.find(t => t.id === r.test_id)
    return test?.testType === 'ai_citations'
  })

  // Get latest run per test
  const latestByTest = new Map<string, typeof acRuns[0]>()
  for (const run of acRuns) {
    const existing = latestByTest.get(run.test_id)
    if (!existing || new Date(run.created_at) > new Date(existing.created_at)) {
      latestByTest.set(run.test_id, run)
    }
  }

  const domainCounts: Record<string, number> = {}

  for (const run of latestByTest.values()) {
    const results = run.ca_result?.results || []
    for (const r of results) {
      if (acResultIsErrored(r)) continue
      // Apply LLM filter - use r.platform (same as working charts)
      if (llmFilter && r.platform && r.platform !== llmFilter) continue
      const citations = r.citations || []
      for (const url of citations) {
        try {
          const domain = new URL(url).hostname.replace(/^www\./, '')
          domainCounts[domain] = (domainCounts[domain] || 0) + 1
        } catch { /* skip invalid URLs */ }
      }
    }
  }

  // Sort by count descending and take top 10
  return Object.entries(domainCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10)
    .map(([domain, count]) => ({ domain, count }))
})

// Half-Doughnut chart option for top cited domains
// Matches existing Nightingale styling: no labels, tooltip on hover, AC_COLORS
const acCitedDomainsChartOption = computed(() => {
  const data = acAggregatedCitedDomains.value
  if (!data.length) return null

  // Use AC_COLORS palette (green/teal/blue) - matches existing charts
  const colors = [
    AC_COLORS.brandInBody,       // #22c55e Green
    AC_COLORS.brandInCitations,  // #10b981 Teal
    AC_COLORS.urlInCitations,    // #0ea5e9 Sky
    AC_COLORS.domainInCitations, // #3b82f6 Blue
  ]

  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => `${p.name}: ${p.value} (${Math.round(p.percent)}%)`,
      confine: true,
      appendToBody: true
    },
    series: [{
      type: 'pie',
      radius: ['40%', '70%'],
      center: ['50%', '70%'],
      startAngle: 180,
      endAngle: 360,
      itemStyle: { borderRadius: 4 },
      label: { show: false },
      labelLine: { show: false },
      data: data.map((d, i) => ({
        name: d.domain,
        value: d.count,
        itemStyle: { color: colors[i % colors.length] }
      }))
    }]
  }
})

// Aggregate competitors across filtered AC tests with mention rate.
// Mention rate intentionally averages only runs where the competitor appears:
// for each relevant run, competitor-mentioned prompts / total prompts in that run.
const acAggregatedCompetitors = computed(() => {
  const llmFilter = selectedLlm.value
  const acRuns = historicalRuns.value.filter(r => {
    const test = filteredTests.value.find(t => t.id === r.test_id)
    return test?.testType === 'ai_citations'
  })

  const latestByTest = new Map<string, typeof acRuns[0]>()
  for (const run of acRuns) {
    const existing = latestByTest.get(run.test_id)
    if (!existing || new Date(run.created_at) > new Date(existing.created_at)) {
      latestByTest.set(run.test_id, run)
    }
  }

  const competitorStats: Record<string, {
    inBody: number;
    inCitations: number;
    runMentionRates: number[];
  }> = {}

  for (const run of latestByTest.values()) {
    const results = run.ca_result?.results || []
    const filteredResults = llmFilter
      ? results.filter((r: { platform?: string }) => r.platform && r.platform === llmFilter)
      : results
    const successfulResults = filteredResults.filter((r: any) => !acResultIsErrored(r))
    const totalPromptsInRun = successfulResults.length
    if (totalPromptsInRun === 0) continue

    const runCompetitorMentions: Record<string, { inBody: number; inCitations: number; uniquePrompts: Set<number> }> = {}

    for (let i = 0; i < successfulResults.length; i++) {
      const r = successfulResults[i]
      const compMentions = r.competitor_mentions || {}
      const inBodyList = compMentions.in_body || []
      const inCitationsList = compMentions.in_citations || []
      const mentionedInPrompt = new Set([...inBodyList, ...inCitationsList])

      for (const comp of inBodyList) {
        if (!runCompetitorMentions[comp]) runCompetitorMentions[comp] = { inBody: 0, inCitations: 0, uniquePrompts: new Set() }
        runCompetitorMentions[comp].inBody += 1
      }
      for (const comp of inCitationsList) {
        if (!runCompetitorMentions[comp]) runCompetitorMentions[comp] = { inBody: 0, inCitations: 0, uniquePrompts: new Set() }
        runCompetitorMentions[comp].inCitations += 1
      }
      for (const comp of mentionedInPrompt) {
        if (!runCompetitorMentions[comp]) runCompetitorMentions[comp] = { inBody: 0, inCitations: 0, uniquePrompts: new Set() }
        runCompetitorMentions[comp].uniquePrompts.add(i)
      }
    }

    for (const [comp, stats] of Object.entries(runCompetitorMentions)) {
      if (!competitorStats[comp]) competitorStats[comp] = { inBody: 0, inCitations: 0, runMentionRates: [] }
      competitorStats[comp].inBody += stats.inBody
      competitorStats[comp].inCitations += stats.inCitations
      competitorStats[comp].runMentionRates.push((stats.uniquePrompts.size / totalPromptsInRun) * 100)
    }
  }

  return Object.entries(competitorStats)
    .map(([name, stats]) => {
      const avgRate = stats.runMentionRates.length > 0
        ? stats.runMentionRates.reduce((a, b) => a + b, 0) / stats.runMentionRates.length
        : 0
      return {
        name,
        inBody: stats.inBody,
        inCitations: stats.inCitations,
        mentionRate: Math.ceil(avgRate)
      }
    })
    .sort((a, b) => b.mentionRate - a.mentionRate)  // Sort by mention rate
})

// Pagination for cited domains - 5 per page, max 10 total (2 pages)
const AC_DASHBOARD_DOMAINS_PER_PAGE = 5
const AC_DASHBOARD_DOMAINS_MAX = 10
const acDashboardDomainsPage = ref(0)

// Top 10 domains only
const acTop10Domains = computed(() => acAggregatedCitedDomains.value.slice(0, AC_DASHBOARD_DOMAINS_MAX))

const acPaginatedCitedDomains = computed(() => {
  const all = acTop10Domains.value
  const start = acDashboardDomainsPage.value * AC_DASHBOARD_DOMAINS_PER_PAGE
  return all.slice(start, start + AC_DASHBOARD_DOMAINS_PER_PAGE)
})

const acDashboardDomainsTotalPages = computed(() => {
  return Math.ceil(acTop10Domains.value.length / AC_DASHBOARD_DOMAINS_PER_PAGE)
})

// Pagination for competitors - 5 per page, max 10 total (2 pages)
const AC_DASHBOARD_COMPETITORS_PER_PAGE = 5
const AC_DASHBOARD_COMPETITORS_MAX = 10
const acDashboardCompetitorsPage = ref(0)

// Top 10 competitors only
const acTop10Competitors = computed(() => acAggregatedCompetitors.value.slice(0, AC_DASHBOARD_COMPETITORS_MAX))

const availableChartCompetitors = computed(() => acAggregatedCompetitors.value.filter(comp => comp.mentionRate > 0))

watch(availableChartCompetitors, (competitors) => {
  const available = new Set(competitors.map(comp => comp.name))
  const next = selectedChartCompetitors.value.filter(name => available.has(name))
  if (next.length !== selectedChartCompetitors.value.length) {
    selectedChartCompetitors.value = next
  }
})

const acPaginatedCompetitors = computed(() => {
  const all = acTop10Competitors.value
  const start = acDashboardCompetitorsPage.value * AC_DASHBOARD_COMPETITORS_PER_PAGE
  return all.slice(start, start + AC_DASHBOARD_COMPETITORS_PER_PAGE)
})

const acDashboardCompetitorsTotalPages = computed(() => {
  return Math.ceil(acTop10Competitors.value.length / AC_DASHBOARD_COMPETITORS_PER_PAGE)
})

// Check if we have data for the AC cards
const hasAcCitedDomainsData = computed(() => acAggregatedCitedDomains.value.length > 0)
const hasAcCompetitorsData = computed(() => acAggregatedCompetitors.value.length > 0)

// Band class helper for mention rate pills (reuse scoreToBand logic)
function getMentionRateBand(rate: number): string {
  if (rate >= 80) return 'strong'
  if (rate >= 60) return 'good'
  if (rate >= 40) return 'average'
  if (rate >= 20) return 'weak'
  return 'critical'
}

// ═══════════════════════════════════════════════════════════════════════════
// CI Charts Data
// ═══════════════════════════════════════════════════════════════════════════

// CI band colors (purple palette for CI)
const CI_COLORS = {
  strong: '#22c55e',   // Green
  good: '#3b82f6',     // Blue
  average: '#f59e0b',  // Amber
  weak: '#f97316',     // Orange
  critical: '#ef4444'  // Red
}

// CI Nightingale: Current spread of score bands
const ciNightingaleOption = computed(() => {
  const ciRuns = historicalRuns.value.filter(r => {
    const test = filteredTests.value.find(t => t.id === r.test_id)
    return test?.testType === 'content_intelligence'
  })

  // Get latest run per test
  const latestByTest = new Map<string, HistoricalRun>()
  for (const run of ciRuns) {
    const existing = latestByTest.get(run.test_id)
    if (!existing || new Date(run.created_at) > new Date(existing.created_at)) {
      latestByTest.set(run.test_id, run)
    }
  }

  // Count bands
  let strong = 0, good = 0, average = 0, weak = 0, critical = 0
  for (const run of latestByTest.values()) {
    const band = (run.overall_band || '').toLowerCase()
    if (band === 'strong') strong++
    else if (band === 'good') good++
    else if (band === 'average') average++
    else if (band === 'weak') weak++
    else if (band === 'critical') critical++
  }

  const data = [
    { value: strong, name: 'Strong' },
    { value: good, name: 'Good' },
    { value: average, name: 'Average' },
    { value: weak, name: 'Weak' },
    { value: critical, name: 'Critical' }
  ].filter(d => d.value > 0)

  return {
    tooltip: {
      trigger: 'item',
      formatter: (p: any) => `${p.name}: ${p.value} (${Math.round(p.percent)}%)`,
      confine: true,
      appendToBody: true
    },
    legend: { show: false },
    series: [{
      type: 'pie',
      radius: ['20%', '70%'],
      center: ['50%', '50%'],
      roseType: 'radius',
      itemStyle: { borderRadius: 4 },
      label: { show: false },
      labelLine: { show: false },
      data,
      color: [CI_COLORS.strong, CI_COLORS.good, CI_COLORS.average, CI_COLORS.weak, CI_COLORS.critical]
    }]
  }
})

// CI Stacked Area: N-day development of score bands
const ciAreaOption = computed(() => {
  const ciTestIds = new Set(filteredTests.value.filter(t => t.testType === 'content_intelligence').map(t => t.id))
  const days = lastDays.value

  // Group runs by day
  const dayData = days.map(day => {
    const runsOnDay = historicalRuns.value.filter(r =>
      ciTestIds.has(r.test_id) && r.created_at.startsWith(day.date)
    )
    let strong = 0, good = 0, average = 0, weak = 0, critical = 0
    for (const run of runsOnDay) {
      const band = (run.overall_band || '').toLowerCase()
      if (band === 'strong') strong++
      else if (band === 'good') good++
      else if (band === 'average') average++
      else if (band === 'weak') weak++
      else if (band === 'critical') critical++
    }
    return { day: day.label, strong, good, average, weak, critical }
  })

  // Define all series (show all, don't filter)
  const allSeries = [
    { name: 'Strong', key: 'strong', color: CI_COLORS.strong },
    { name: 'Good', key: 'good', color: CI_COLORS.good },
    { name: 'Average', key: 'average', color: CI_COLORS.average },
    { name: 'Weak', key: 'weak', color: CI_COLORS.weak },
    { name: 'Critical', key: 'critical', color: CI_COLORS.critical }
  ]

  // Determine label interval based on range (show fewer labels for longer ranges)
  const labelInterval = selectedTimeRange.value <= 7 ? 0 : selectedTimeRange.value <= 30 ? 6 : 13

  return {
    tooltip: { trigger: 'axis', confine: true, appendToBody: true },
    legend: {
      data: allSeries.map(s => s.name),
      textStyle: { color: '#a1a1aa', fontSize: 10 },
      icon: 'circle',
      itemWidth: 8,
      itemHeight: 8,
      bottom: 0
    },
    grid: { left: 40, right: 16, top: 16, bottom: 50 },
    xAxis: {
      type: 'category',
      data: dayData.map(d => d.day),
      axisLine: { lineStyle: { color: '#3f3f46' } },
      axisLabel: { color: '#a1a1aa', fontSize: 10, interval: labelInterval, rotate: selectedTimeRange.value > 7 ? 45 : 0 }
    },
    yAxis: { type: 'value', axisLine: { show: false }, splitLine: { lineStyle: { color: '#27272a' } }, axisLabel: { color: '#a1a1aa', fontSize: 10 } },
    series: allSeries.map(s => ({
      name: s.name,
      type: 'bar',
      stack: 'Total',
      emphasis: { focus: 'series' },
      data: dayData.map(d => (d as any)[s.key]),
      itemStyle: { color: s.color, borderRadius: [2, 2, 0, 0] },
      barWidth: selectedTimeRange.value <= 7 ? '60%' : '80%'
    }))
  }
})

// Check if charts have data
const hasCiChartData = computed(() => {
  const data = (ciNightingaleOption.value.series[0]?.data ?? []) as Array<{ value: number }>
  return data.some(d => d.value > 0)
})
</script>

<style scoped>
/* Section header row for heading + filter */
.section-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.section-header-row .section-heading {
  margin: 0;
}
/* LLM Segmented Pill Selector */
.llm-selector {
  display: flex;
  align-items: center;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 2px;
  gap: 2px;
}
.llm-selector-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px 10px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-secondary);
  cursor: pointer;
  transition: all 0.15s ease;
}
.llm-selector-btn:hover {
  background: var(--hover);
  color: var(--text-primary);
}
.llm-selector-btn.active {
  background: var(--interactive-selected);
  border-color: var(--interactive-selected-border);
  color: var(--text-primary);
}
.llm-selector-icon {
  width: 14px;
  height: 14px;
}
.llm-selector-btn.active .llm-selector-icon {
  color: var(--accent);
}

/* Dashboard View Toggle */
.dashboard-view-toggle {
  display: flex;
  align-items: center;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 2px;
  gap: 2px;
}
.view-toggle-btn {
  padding: 6px 14px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-secondary);
  cursor: pointer;
  transition: background 0.2s ease, border-color 0.2s ease, color 0.2s ease;
  /* Fixed min-width on desktop prevents size jump when switching */
  min-width: 120px;
  text-align: center;
  white-space: nowrap;
}
.view-toggle-btn:hover {
  background: var(--hover);
  color: var(--text-primary);
}
.view-toggle-btn.active-ac {
  background: var(--ac-primary);
  border-color: var(--ac-primary);
  color: #fff;
}
.view-toggle-btn.active-ci {
  background: var(--ci-primary);
  border-color: var(--ci-primary);
  color: #fff;
}
.view-toggle-btn.active-prompts {
  background: #16a34a;
  border-color: #16a34a;
  color: #fff;
}

/* LLM Selector Wrapper - smooth width collapse/expand */
.llm-selector-wrapper {
  overflow: hidden;
  /* Sized to fit All + 4 platform glyph buttons (Perplexity, OpenAI, Grok, Gemini).
     Bumped from 180px (3 glyphs) when Gemini was added. */
  max-width: 220px;
  opacity: 1;
  transition: max-width 0.2s ease, opacity 0.2s ease;
}
.llm-selector-wrapper.collapsed {
  max-width: 0;
  opacity: 0;
}

/* Time Range Segmented Selector */
.time-range-selector {
  display: flex;
  align-items: center;
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 2px;
  gap: 2px;
}
.time-range-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px 10px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: 4px;
  font-size: 12px;
  font-weight: 500;
  color: var(--text-secondary);
  cursor: pointer;
  transition: all 0.15s ease;
}
.time-range-btn:hover:not(:disabled) {
  background: var(--hover);
  color: var(--text-primary);
}
.time-range-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
  color: var(--text-muted);
}
.time-range-btn.active {
  background: var(--interactive-selected);
  border-color: var(--interactive-selected-border);
  color: var(--text-primary);
}

/* Reusable section heading */
.section-heading {
  font-size: 13px;
  font-weight: 600;
  margin: 0 0 12px 0;
  color: var(--text-primary);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

/* KPI tiles */
.kpi-tile {
  background-color: var(--surface-kpi);
  border: 0;
  border-radius: 8px;
  padding: 16px;
  text-align: left;
}
.kpi-label {
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 4px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.kpi-value {
  font-size: 24px;
  font-weight: 600;
  color: var(--text-primary);
}
.kpi-tile.kpi-pass { border-color: rgba(34, 197, 94, 0.28); background: rgba(34, 197, 94, 0.08); }
.kpi-tile.kpi-pass .kpi-value { color: #22c55e; }
.kpi-tile.kpi-fail { border-color: rgba(239, 68, 68, 0.28); background: rgba(239, 68, 68, 0.08); }
.kpi-tile.kpi-fail .kpi-value { color: #ef4444; }
.kpi-tile.kpi-good { border-color: rgba(59, 130, 246, 0.28); background: rgba(59, 130, 246, 0.08); }
.kpi-tile.kpi-good .kpi-value { color: #3b82f6; }
.kpi-tile.kpi-warn { border-color: rgba(245, 158, 11, 0.28); background: rgba(245, 158, 11, 0.08); }
.kpi-tile.kpi-warn .kpi-value { color: #f59e0b; }

/* AI Visibility page-level score cards */
.ac-score-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
}
.ac-score-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 112px;
  padding: 16px 18px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
}
.ac-score-card-total {
  background: linear-gradient(180deg, var(--surface-3) 0%, var(--surface-2) 100%);
}
.ac-score-card-mentioned {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.10) 0%, rgba(34, 197, 94, 0.045) 100%);
}
.ac-score-card-not-mentioned {
  background: linear-gradient(180deg, rgba(239, 68, 68, 0.10) 0%, rgba(239, 68, 68, 0.045) 100%);
}
.ac-score-eyebrow {
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.09em;
  line-height: 1.25;
  text-transform: uppercase;
}
.ac-score-main {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 12px;
}
.ac-score-value {
  color: var(--text-primary);
  font-size: 38px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 0.95;
}
.ac-score-unit {
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 650;
}
.ac-score-card-mentioned .ac-score-value,
.ac-score-card-mentioned .ac-score-unit { color: #22c55e; }
.ac-score-card-not-mentioned .ac-score-value,
.ac-score-card-not-mentioned .ac-score-unit { color: #ef4444; }
.ac-score-meter {
  width: 100%;
  height: 3px;
  margin-top: 14px;
  background: rgba(128, 128, 128, 0.14);
  border-radius: 999px;
  overflow: hidden;
}
.ac-score-meter-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--text-muted);
}
.ac-score-card-mentioned .ac-score-meter-fill { background: #22c55e; }
.ac-score-card-not-mentioned .ac-score-meter-fill { background: #ef4444; }
.ac-score-card-total .ac-score-label { margin-top: 14px; }
.ac-score-card-mentioned .ac-score-label,
.ac-score-card-not-mentioned .ac-score-label { margin-top: 10px; }
.ac-score-label {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
  line-height: 1.35;
}
@media (max-width: 768px) {
  .ac-score-grid { grid-template-columns: minmax(0, 1fr); }
}

/* Skeleton shimmer: left-to-right sweep over a translucent mid-grey base.
   Mid-grey (rgba 128,128,128,…) is intentionally theme-neutral so the same
   rule reads correctly on the dark default and the [data-theme="light"]
   surface without per-theme overrides. */
@keyframes skeleton-shimmer {
  0%   { background-position: 150% 0; }
  100% { background-position: -150% 0; }
}

/* KPI Skeleton: sized to the kpi-value text it stands in for (24px font). */
.kpi-skeleton {
  display: inline-block;
  width: 48px;
  height: 24px;
  border-radius: 6px;
  vertical-align: middle;
  background: linear-gradient(
    90deg,
    rgba(128, 128, 128, 0.08) 0%,
    rgba(128, 128, 128, 0.22) 50%,
    rgba(128, 128, 128, 0.08) 100%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.4s ease-in-out infinite;
}

/* Charts loading placeholder: sized to the real chart card so layout
   doesn't jump when data arrives. */
.charts-loading-placeholder {
  min-height: 240px;
  border-radius: 10px;
  border: 0;
  background: linear-gradient(
    90deg,
    rgba(128, 128, 128, 0.04) 0%,
    rgba(128, 128, 128, 0.14) 50%,
    rgba(128, 128, 128, 0.04) 100%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.4s ease-in-out infinite;
}

/* Tests list loading placeholder. */
.tests-loading-placeholder {
  min-height: 80px;
  border-radius: 8px;
  background: linear-gradient(
    90deg,
    rgba(128, 128, 128, 0.04) 0%,
    rgba(128, 128, 128, 0.14) 50%,
    rgba(128, 128, 128, 0.04) 100%
  );
  background-size: 200% 100%;
  animation: skeleton-shimmer 1.4s ease-in-out infinite;
}

/* Honour OS-level reduced-motion: hold the bright midpoint as a static
   fill rather than animating, so the shapes still read as placeholders. */
@media (prefers-reduced-motion: reduce) {
  .kpi-skeleton,
  .charts-loading-placeholder,
  .tests-loading-placeholder,
  .prompt-animated-section {
    animation: none;
    background: rgba(128, 128, 128, 0.12);
  }
  .prompt-animated-section { background: inherit; transform: none; opacity: 1; }
}

/* Tag filter pill in trigger */
.tag-filter-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  background: rgba(168, 85, 247, 0.15);
  border: 1px solid rgba(168, 85, 247, 0.3);
  color: #a855f7;
  font-size: 12px;
  font-weight: 500;
}

/* Tag option pill in dropdown */
.tag-option-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 4px;
  background: rgba(168, 85, 247, 0.1);
  border: 1px solid rgba(168, 85, 247, 0.2);
  color: #a855f7;
  font-size: 12px;
  font-weight: 500;
}
.tag-option.selected .tag-option-pill {
  background: rgba(168, 85, 247, 0.2);
  border-color: rgba(168, 85, 247, 0.4);
}

/* Hover-reveal trash icon on tag options: mirrors the sidebar's
   `.domain-action` pattern but sized down to fit the smaller tag pill. */
.tag-option {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.tag-option-delete {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 4px;
  color: var(--text-muted);
  opacity: 0;
  pointer-events: none;
  cursor: pointer;
  transition: opacity 0.2s ease, color 0.2s ease, background 0.2s ease;
}
.tag-option:hover .tag-option-delete {
  opacity: 1;
  pointer-events: auto;
}
.tag-option-delete:hover {
  color: #ef4444;
  background: rgba(239, 68, 68, 0.1);
}

/* Delete tag confirmation dialog: cloned from sidebar's dialog styles
   so the look/feel matches the existing "delete domain" confirmation. */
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
  color: var(--text-muted);
  cursor: pointer;
  width: 24px;
  height: 24px;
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
  padding: 8px 16px;
  border-radius: 6px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: background 0.2s ease;
}
.delete-dialog-confirm:hover {
  background: #dc2626;
}

/* Domain filter action-menu dropdown */
.domain-filter-menu {
  position: relative;
}
.domain-filter-trigger {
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
.domain-filter-trigger:hover {
  background: var(--hover);
}
.domain-filter-trigger[aria-expanded='true'] {
  background: var(--hover);
  border-color: var(--border);
}
.domain-filter-favicon {
  width: 16px;
  height: 16px;
  padding: 1px;
  background: #fff;
  border-radius: 2px;
  flex-shrink: 0;
}
.domain-filter-label {
  text-align: left;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.domain-filter-chevron {
  width: 12px;
  height: 12px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.domain-dropdown {
  left: 0;
  right: auto;
  top: calc(100% + 6px);
  min-width: 220px;
  max-height: 320px;
  overflow-y: auto;
}
.domain-option {
  display: flex;
  align-items: center;
  gap: 6px;
}
.domain-option-favicon {
  width: 16px;
  height: 16px;
  padding: 1px;
  background: #fff;
  border-radius: 2px;
  flex-shrink: 0;
}

/* LLM filter logos */
.llm-filter-logo {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  color: var(--text-secondary);
}
.llm-option {
  display: flex;
  align-items: center;
  gap: 6px;
}
.llm-option-logo {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
  color: var(--text-secondary);
}
.llm-option.selected .llm-option-logo,
.domain-filter-trigger.has-selection .llm-filter-logo {
  color: var(--accent);
}

/* Action menu styles (matching TestHeader) */
.action-menu-dropdown {
  position: absolute;
  z-index: 2000;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: 10px;
  box-shadow: 0 8px 24px rgba(0,0,0,0.4);
  padding: 4px 0;
}
.action-menu-header {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  letter-spacing: 0.08em;
  padding: 8px 12px;
  text-transform: uppercase;
}
.action-menu-option {
  background: transparent;
  border: 1px solid transparent;
  border-radius: 6px;
  cursor: pointer;
  width: calc(100% - 8px);
  margin: 0 4px;
  padding: 8px 10px;
  text-align: left;
  transition: background-color 0.14s ease, border-color 0.14s ease;
}
.action-menu-option:hover {
  background: var(--hover);
}
.action-menu-option.selected {
  border-color: var(--interactive-selected-border);
  background: var(--interactive-selected);
}
.action-menu-option-label {
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 500;
}

/* Dashboard block: groups related content */
.dashboard-block {
  display: flex;
  flex-direction: column;
  gap: 16px;
  padding: 20px;
  background: var(--surface-card);
  border: 0;
  border-radius: 12px;
}

/* Subsection heading (smaller than section-heading) */
.subsection-heading {
  font-size: 12px;
  font-weight: 600;
  margin: 0;
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.04em;
}

/* Recent tests section within a block */
.recent-tests-section {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding-top: 0;
  border-top: 0;
}

/* Tests list - consistent spacing with CI/AC result cards */
.tests-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

/* Tests pagination controls */
.tests-pagination {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 12px;
  margin-top: 8px;
  padding-top: 8px;
  border-top: 0;
}
.tests-page-btn {
  width: 28px;
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--surface-4);
  border: 0;
  border-radius: 6px;
  color: var(--text-secondary);
  cursor: pointer;
  transition: all 0.15s;
}
.tests-page-btn:hover:not(:disabled) {
  background: var(--surface-5);
  color: var(--text-primary);
}
.tests-page-btn:disabled {
  opacity: 0.4;
  cursor: not-allowed;
}
.tests-page-btn svg {
  width: 14px;
  height: 14px;
}
.tests-page-info {
  font-size: 12px;
  color: var(--text-muted);
  min-width: 50px;
  text-align: center;
}

/* Empty state for tests lists */
.tests-empty-state {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px 16px;
  font-size: 13px;
  color: var(--text-muted);
  background: var(--surface-3);
  border: 0;
  border-radius: 8px;
}

/* Empty state for charts */
.charts-empty-state {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 40px 20px;
  font-size: 14px;
  color: var(--text-muted);
  background: var(--surface-3);
  border: 0;
  border-radius: 8px;
}

/* Mention Rate Line Chart */
.mention-rate-chart .chart {
  height: 180px;
}

/* Stacked bar chart */
.stacked-bar-container {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.stacked-bar {
  display: flex;
  height: 12px;
  border-radius: 6px;
  overflow: hidden;
  background: var(--surface-4);
}
.stacked-segment {
  height: 100%;
  transition: width 0.3s ease;
  /* Fill-in animation on mount (re-mount happens via `chartAnimationKey`
     on AC↔CI toggle and on dashboard re-entry). `transform: scaleX` is
     used instead of animating `width` directly so the inline-style
     percentage target is preserved: only the visible scaling runs. */
  transform-origin: left center;
  animation: stacked-fill-in 0.6s ease-out;
}
@keyframes stacked-fill-in {
  from { transform: scaleX(0); }
  to { transform: scaleX(1); }
}
.stacked-segment.segment-pass { background: #22c55e; }
.stacked-segment.segment-fail { background: #ef4444; }
.stacked-segment.segment-warn { background: #f59e0b; }

/* Stacked bar legend */
.stacked-bar-legend {
  display: flex;
  gap: 16px;
  font-size: 12px;
  color: var(--text-secondary);
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.legend-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}
.legend-dot.dot-pass { background: #22c55e; }
.legend-dot.dot-fail { background: #ef4444; }
.legend-dot.dot-warn { background: #f59e0b; }

/* Primary button with green hover */
.primary-btn {
  background-color: transparent;
  color: var(--text-primary);
  border: 1px solid var(--border);
  padding: 8px 16px;
  border-radius: 6px;
  font-size: var(--font-sm);
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.2s, color 0.2s, border-color 0.2s;
  white-space: nowrap;
}
.primary-btn:hover { background-color: rgba(34, 197, 94, 0.20); color: #22c55e; border-color: rgba(34, 197, 94, 0.4); }
.primary-btn:active { background-color: rgba(34, 197, 94, 0.35); color: #22c55e; border-color: rgba(34, 197, 94, 0.5); }

/* Activity cards */
.activity-card {
  background-color: var(--surface-card);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
}
.activity-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  margin-bottom: 8px;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.activity-body {
  display: grid;
  grid-template-columns: auto 1fr;
  gap: 8px 12px;
  font-size: 13px;
  align-items: baseline;
}
.activity-body > div { display: contents; }
.activity-body .label { color: var(--text-secondary); white-space: nowrap; }
.activity-body .value { color: var(--text-primary); font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.activity-body .mode-row { display: contents; }
.activity-body .value.mode { display: inline-flex; align-items: center; gap: 8px; }

/* Recent test items */
.recent-test-item {
  background: var(--interactive-surface);
  border: 0;
  border-radius: 10px;
  overflow: hidden;
}
.recent-test-header {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 16px;
}
.recent-test-header:hover { background: var(--interactive-hover); }
.recent-test-info { display: flex; flex-direction: column; gap: 2px; flex: 1; min-width: 0; }
.recent-test-name { font-size: 13px; color: var(--text-primary); font-weight: 500; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-test-sub { font-size: 12px; color: var(--text-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.recent-test-type { color: var(--text-secondary); }
.recent-test-sep { margin: 0 4px; color: var(--text-muted); opacity: 0.5; }

/* Action buttons */
.recent-btn {
  background: transparent;
  border: 0;
  color: var(--text-secondary);
  padding: 4px 12px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: background-color 0.2s, color 0.2s;
}
.recent-btn:hover { background-color: var(--hover); color: var(--text-primary); }
.recent-btn.delete:hover { background-color: rgba(239, 68, 68, 0.15); border-color: rgba(239, 68, 68, 0.3); color: #ef4444; }

/* Status pills */
.recent-status-pill {
  display: inline-flex;
  align-items: center;
  padding: 4px 12px;
  border-radius: 999px;
  border: 1px solid transparent;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
  color: var(--text-muted);
}
.recent-status-pill.pill-pass { color: #22c55e; border-color: rgba(34, 197, 94, 0.28); }
.recent-status-pill.pill-fail { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }
.recent-status-pill.pill-denied { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }
.recent-status-pill.pill-site_error { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }
.recent-status-pill.pill-running { color: var(--warning); border-color: rgba(245, 158, 11, 0.28); }
.recent-status-pill.pill-ci-strong { color: #22c55e; border-color: rgba(34, 197, 94, 0.28); }
.recent-status-pill.pill-ci-good { color: #3b82f6; border-color: rgba(59, 130, 246, 0.28); }
.recent-status-pill.pill-ci-average { color: #f59e0b; border-color: rgba(245, 158, 11, 0.28); }
.recent-status-pill.pill-ci-weak { color: #f97316; border-color: rgba(249, 115, 22, 0.28); }
.recent-status-pill.pill-ci-critical { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }

/* Prompt Performance aggregation */
.prompt-performance-section { border-top: 0; padding-top: 0; gap: 16px; }
.prompt-score-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
}
.prompt-score-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  min-height: 112px;
  padding: 16px 18px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
}
.prompt-score-card-total {
  background: linear-gradient(180deg, var(--surface-3) 0%, var(--surface-2) 100%);
}
.prompt-score-card-mentioned {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.10) 0%, rgba(34, 197, 94, 0.045) 100%);
}
.prompt-score-card-not-mentioned {
  background: linear-gradient(180deg, rgba(239, 68, 68, 0.10) 0%, rgba(239, 68, 68, 0.045) 100%);
}
.ci-score-grid { margin: 0; }
.ci-score-card-total {
  background: linear-gradient(180deg, var(--surface-3) 0%, var(--surface-2) 100%);
}
.ci-score-card-strong {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.10) 0%, rgba(34, 197, 94, 0.045) 100%);
}
.ci-score-card-needs-work {
  background: linear-gradient(180deg, rgba(245, 158, 11, 0.10) 0%, rgba(245, 158, 11, 0.045) 100%);
}
.prompt-score-card-eyebrow {
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.09em;
  line-height: 1.25;
  text-transform: uppercase;
}
.prompt-score-main {
  display: flex;
  align-items: baseline;
  gap: 8px;
  margin-top: 12px;
}
.prompt-score-value {
  color: var(--text-primary);
  font-size: 38px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 0.95;
}
.prompt-score-unit {
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 650;
}
.prompt-score-card-mentioned .prompt-score-unit { color: #22c55e; }
.prompt-score-card-not-mentioned .prompt-score-unit { color: #ef4444; }
.prompt-score-meter {
  width: 100%;
  height: 3px;
  margin-top: 14px;
  background: rgba(128, 128, 128, 0.14);
  border-radius: 999px;
  overflow: hidden;
}
.prompt-score-meter-fill {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--text-muted);
  transition: width 0.52s cubic-bezier(0.22, 1, 0.36, 1);
}
.prompt-score-card-mentioned .prompt-score-meter-fill { background: #22c55e; }
.prompt-score-card-not-mentioned .prompt-score-meter-fill { background: #ef4444; }
.ci-score-card-needs-work .prompt-score-value,
.ci-score-card-needs-work .prompt-score-unit { color: #f59e0b; }
.ci-score-card-needs-work .prompt-score-meter-fill { background: #f59e0b; }
.prompt-score-card-total .prompt-score-meter { display: none; }
.prompt-score-card-total .prompt-score-unit { color: var(--text-muted); }
.prompt-score-card-total .prompt-score-label { margin-top: 14px; }
.prompt-score-card-mentioned .prompt-score-value { color: #22c55e; }
.prompt-score-card-not-mentioned .prompt-score-value { color: #ef4444; }
.prompt-score-card-mentioned .prompt-score-label,
.prompt-score-card-not-mentioned .prompt-score-label {
  margin-top: 10px;
}
.prompt-score-label {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 500;
  letter-spacing: 0;
  line-height: 1.35;
}
.prompt-signal-filter-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 12px;
  margin: 0;
}
.prompt-signal-filter-grid .ac-stat-card {
  appearance: none;
  text-align: left;
  padding: 14px 16px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
  transition: background 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease, opacity 0.15s ease;
}
.prompt-signal-filter-grid .ac-stat-value {
  font-size: 30px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 0.95;
  color: var(--text-primary);
}
.prompt-signal-filter-grid .ac-stat-label {
  font-size: 10px;
  color: var(--text-muted);
  margin-top: 12px;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  line-height: 1.25;
  font-weight: 700;
}
.prompt-signal-filter-grid .ac-stat-clickable {
  cursor: pointer;
}
.prompt-signal-filter-grid .ac-stat-clickable:hover {
  transform: translateY(-2px);
}
.prompt-signal-filter-grid .ac-stat-empty {
  opacity: 0.45;
  cursor: not-allowed;
}
.prompt-signal-filter-grid .ac-stat-brand-body {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.10) 0%, rgba(34, 197, 94, 0.045) 100%);
}
.prompt-signal-filter-grid .ac-stat-brand-body .ac-stat-value { color: #22c55e; }
.prompt-signal-filter-grid .ac-stat-brand-body.ac-stat-clickable:hover {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.20) 0%, rgba(34, 197, 94, 0.08) 100%);
  box-shadow: inset 0 -3px 0 0 #22c55e, 0 8px 22px rgba(34, 197, 94, 0.12);
}
.prompt-signal-filter-grid .ac-stat-brand-body.ac-stat-selected {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.16) 0%, rgba(34, 197, 94, 0.07) 100%);
  box-shadow: inset 0 -3px 0 0 #22c55e;
}
.prompt-signal-filter-grid .ac-stat-brand-body.ac-stat-selected .ac-stat-label { color: #22c55e; font-weight: 700; }
.prompt-signal-filter-grid .ac-stat-brand-citations {
  background: linear-gradient(180deg, rgba(16, 185, 129, 0.10) 0%, rgba(16, 185, 129, 0.045) 100%);
}
.prompt-signal-filter-grid .ac-stat-brand-citations .ac-stat-value { color: #10b981; }
.prompt-signal-filter-grid .ac-stat-brand-citations.ac-stat-clickable:hover {
  background: linear-gradient(180deg, rgba(16, 185, 129, 0.20) 0%, rgba(16, 185, 129, 0.08) 100%);
  box-shadow: inset 0 -3px 0 0 #10b981, 0 8px 22px rgba(16, 185, 129, 0.12);
}
.prompt-signal-filter-grid .ac-stat-brand-citations.ac-stat-selected {
  background: linear-gradient(180deg, rgba(16, 185, 129, 0.16) 0%, rgba(16, 185, 129, 0.07) 100%);
  box-shadow: inset 0 -3px 0 0 #10b981;
}
.prompt-signal-filter-grid .ac-stat-brand-citations.ac-stat-selected .ac-stat-label { color: #10b981; font-weight: 700; }
.prompt-signal-filter-grid .ac-stat-domain-citations {
  background: linear-gradient(180deg, rgba(59, 130, 246, 0.10) 0%, rgba(59, 130, 246, 0.045) 100%);
}
.prompt-signal-filter-grid .ac-stat-domain-citations .ac-stat-value { color: #3b82f6; }
.prompt-signal-filter-grid .ac-stat-domain-citations.ac-stat-clickable:hover {
  background: linear-gradient(180deg, rgba(59, 130, 246, 0.20) 0%, rgba(59, 130, 246, 0.08) 100%);
  box-shadow: inset 0 -3px 0 0 #3b82f6, 0 8px 22px rgba(59, 130, 246, 0.12);
}
.prompt-signal-filter-grid .ac-stat-domain-citations.ac-stat-selected {
  background: linear-gradient(180deg, rgba(59, 130, 246, 0.16) 0%, rgba(59, 130, 246, 0.07) 100%);
  box-shadow: inset 0 -3px 0 0 #3b82f6;
}
.prompt-signal-filter-grid .ac-stat-domain-citations.ac-stat-selected .ac-stat-label { color: #3b82f6; font-weight: 700; }
.prompt-signal-filter-grid .ac-stat-url-citations {
  background: linear-gradient(180deg, rgba(14, 165, 233, 0.10) 0%, rgba(14, 165, 233, 0.045) 100%);
}
.prompt-signal-filter-grid .ac-stat-url-citations .ac-stat-value { color: #0ea5e9; }
.prompt-signal-filter-grid .ac-stat-url-citations.ac-stat-clickable:hover {
  background: linear-gradient(180deg, rgba(14, 165, 233, 0.20) 0%, rgba(14, 165, 233, 0.08) 100%);
  box-shadow: inset 0 -3px 0 0 #0ea5e9, 0 8px 22px rgba(14, 165, 233, 0.12);
}
.prompt-signal-filter-grid .ac-stat-url-citations.ac-stat-selected {
  background: linear-gradient(180deg, rgba(14, 165, 233, 0.16) 0%, rgba(14, 165, 233, 0.07) 100%);
  box-shadow: inset 0 -3px 0 0 #0ea5e9;
}
.prompt-signal-filter-grid .ac-stat-url-citations.ac-stat-selected .ac-stat-label { color: #0ea5e9; font-weight: 700; }
.prompt-platform-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 16px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
}
.prompt-platform-header {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
}
.prompt-platform-header .chart-title { margin: 0; }
.prompt-platform-subtitle {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
}
.prompt-platform-list {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
}
.prompt-platform-row {
  min-width: 0;
  padding: 12px;
  background: var(--surface-2);
  border-radius: 12px;
}
.prompt-platform-identity {
  display: flex;
  align-items: center;
  gap: 8px;
  color: var(--text-primary);
  font-size: 12px;
  font-weight: 700;
}
.prompt-platform-logo-wrap {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.05);
  color: var(--text-primary);
  flex-shrink: 0;
}
.prompt-platform-logo {
  width: 15px;
  height: 15px;
}
.prompt-platform-rate {
  margin-top: 12px;
}
.prompt-platform-rate > span {
  display: block;
  color: var(--text-primary);
  font-size: 26px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 1;
}
.prompt-platform-bar {
  width: 100%;
  height: 3px;
  margin-top: 10px;
  background: rgba(128, 128, 128, 0.14);
  border-radius: 999px;
  overflow: hidden;
}
.prompt-platform-bar span {
  display: block;
  height: 100%;
  border-radius: inherit;
  transition: width 0.52s cubic-bezier(0.22, 1, 0.36, 1);
}
.prompt-platform-metrics {
  display: flex;
  flex-direction: column;
  gap: 3px;
  margin-top: 10px;
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 600;
  line-height: 1.3;
}
.prompt-insight-cards-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 1rem;
  margin: 0;
}
.prompt-insight-card { min-width: 0; }
.prompt-insight-row { min-width: 0; }
.prompt-clickable-row {
  width: 100%;
  appearance: none;
  border: 0;
  margin: 0;
  padding: 0;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.prompt-clickable-row:focus-visible {
  outline: 2px solid rgba(34, 197, 94, 0.55);
  outline-offset: 2px;
}
.prompt-insight-row.prompt-clickable-row {
  background: transparent;
  border-radius: 8px;
  transition: background 0.16s ease, transform 0.16s ease;
}
.prompt-insight-row.prompt-clickable-row:hover {
  background: var(--surface-4);
  transform: translateX(2px);
}
.prompt-insight-name {
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.prompt-performance-table-heading {
  margin-top: 0;
}
.prompt-performance-table-wrap {
  --prompt-mention-col: 292px;
  --prompt-history-col: 132px;
}
.prompt-performance-table-header {
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--prompt-mention-col) var(--prompt-history-col);
  gap: 12px;
  align-items: center;
  padding: 0 16px 4px 16px;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.prompt-table-heading-prompt { text-align: left; }
.prompt-table-heading-types,
.prompt-table-heading-runs { text-align: center; }
.prompt-performance-list {
  margin-top: 4px;
}
.prompt-performance-item.prompt-clickable-row {
  appearance: none;
  display: block;
  width: 100%;
  padding: 12px 16px;
  background: var(--interactive-surface);
  border: 0;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background 0.16s ease, transform 0.16s ease;
}
.prompt-performance-item.prompt-clickable-row:hover {
  background: var(--surface-4);
  border-color: rgba(34, 197, 94, 0.28);
  transform: translateY(-1px);
}
.prompt-clickable-row .recent-test-header:hover { background: transparent; }
.prompt-performance-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--prompt-mention-col) var(--prompt-history-col);
  gap: 12px;
  align-items: center;
  padding: 0;
}
.prompt-performance-prompt { white-space: normal; line-height: 1.35; }
.prompt-performance-meta {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  min-width: var(--prompt-mention-col);
}
.prompt-signal-matrix {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 5px;
  width: var(--prompt-mention-col);
}
.prompt-performance-actions {
  justify-content: center;
  min-width: var(--prompt-history-col);
}
.prompt-signal-chip {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-height: 24px;
  padding: 3px 7px;
  border: 0;
  border-radius: 7px;
  background: var(--surface-3);
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 600;
  line-height: 1.15;
  text-align: center;
}
.prompt-signal-chip.is-muted {
  opacity: 0.5;
}
.prompt-signal-chip.signal-brand-body.is-active {
  color: #22c55e;
  background: rgba(34, 197, 94, 0.1);
  border-color: rgba(34, 197, 94, 0.28);
}
.prompt-signal-chip.signal-brand-citations.is-active {
  color: #10b981;
  background: rgba(16, 185, 129, 0.1);
  border-color: rgba(16, 185, 129, 0.28);
}
.prompt-signal-chip.signal-domain-citations.is-active {
  color: #3b82f6;
  background: rgba(59, 130, 246, 0.1);
  border-color: rgba(59, 130, 246, 0.28);
}
.prompt-signal-chip.signal-url-citations.is-active {
  color: #0ea5e9;
  background: rgba(14, 165, 233, 0.1);
  border-color: rgba(14, 165, 233, 0.28);
}
.prompt-signal-chip.is-selected {
  opacity: 1;
  box-shadow: inset 0 -2px 0 currentColor;
}
.prompt-history-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  min-width: 0;
  padding: 3px 6px;
  border: 0;
  border-radius: 999px;
  background: var(--surface);
  font-size: 10px;
  font-weight: 700;
  line-height: 1;
}
.prompt-history-separator {
  width: 3px;
  height: 1px;
  background: var(--text-muted);
  opacity: 0.35;
}
.prompt-history-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 11px;
  height: 11px;
}
.prompt-history-mark.status-mentioned { color: #22c55e; }
.prompt-history-mark.status-not_mentioned { color: #ef4444; }
.prompt-history-mark.status-error { color: #f59e0b; }
.prompt-history-mark.status-empty { color: var(--text-muted); opacity: 0.55; }

.ac-page-table-header {
  --ac-page-history-col: 220px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--ac-page-history-col);
  gap: 12px;
  align-items: center;
  padding: 0 16px 4px 16px;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.ac-page-heading-page { text-align: left; }
.ac-page-heading-runs { text-align: center; }
.ac-page-list { margin-top: -8px; }
.ac-page-item.prompt-clickable-row {
  appearance: none;
  display: block;
  width: 100%;
  padding: 12px 16px;
  background: var(--interactive-surface);
  border: 0;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.16s ease, transform 0.16s ease;
}
.ac-page-item.prompt-clickable-row:hover {
  background: var(--surface-4);
  transform: translateY(-1px);
}
.ac-page-row {
  --ac-page-history-col: 220px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--ac-page-history-col);
  gap: 12px;
  align-items: center;
  padding: 0;
}
.ac-page-actions {
  justify-content: center;
  min-width: var(--ac-page-history-col);
}
.ac-page-history-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 3px;
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
  padding: 3px 6px;
  border: 0;
  border-radius: 999px;
  background: rgba(128, 128, 128, 0.08);
  line-height: 1;
}
.ac-page-history-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 34px;
  min-width: 34px;
  height: 18px;
  padding: 0;
  border-radius: 999px;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 750;
  letter-spacing: -0.01em;
  font-variant-numeric: tabular-nums;
}
.ac-page-history-mark.pill-ci-strong { color: #22c55e; }
.ac-page-history-mark.pill-ci-good { color: #3b82f6; }
.ac-page-history-mark.pill-ci-average { color: #f59e0b; }
.ac-page-history-mark.pill-ci-weak { color: #f97316; }
.ac-page-history-mark.pill-ci-critical { color: #ef4444; }
.ac-page-history-mark.empty {
  color: var(--text-muted);
  opacity: 0.55;
}

.ci-tests-section { gap: 12px; }
.ci-test-table-header {
  /* Match the 220px status column used by the AC tables and both run logs so
     the right-hand columns align across stacked dashboard sections. */
  --ci-test-status-col: 220px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--ci-test-status-col);
  gap: 12px;
  align-items: center;
  padding: 0 16px 4px 16px;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.ci-test-heading-page { text-align: left; }
.ci-test-heading-status { text-align: center; }
.ci-test-list { margin-top: -8px; }
.ci-test-item.prompt-clickable-row {
  appearance: none;
  display: block;
  width: 100%;
  padding: 12px 16px;
  background: var(--interactive-surface);
  border: 0;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.16s ease, transform 0.16s ease;
}
.ci-test-item.prompt-clickable-row:hover {
  background: var(--surface-4);
  transform: translateY(-1px);
}
.activity-source-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  min-width: 0;
  height: 18px;
  /* Wide enough for the longest label ("Scheduled") so every badge box is
     identical and the run-log unit never shifts with content. */
  width: 64px;
  padding: 2px 6px;
  border-radius: 999px;
  border: 1px solid var(--border-color);
  background: color-mix(in srgb, var(--surface-4) 70%, transparent);
  color: var(--text-secondary);
  font-size: 9px;
  font-weight: 700;
  letter-spacing: 0.06em;
  text-transform: uppercase;
  line-height: 1;
}
.activity-source-mcp {
  border-color: var(--border-color);
  background: color-mix(in srgb, var(--surface-4) 70%, transparent);
  color: var(--text-secondary);
}
.activity-source-api {
  border-color: var(--border-color);
  background: color-mix(in srgb, var(--surface-4) 70%, transparent);
  color: var(--text-secondary);
}
.activity-source-cli {
  border-color: var(--border-color);
  background: color-mix(in srgb, var(--surface-4) 70%, transparent);
  color: var(--text-secondary);
}
.activity-source-scheduler {
  border-color: var(--border-color);
  background: color-mix(in srgb, var(--surface-4) 70%, transparent);
  color: var(--text-secondary);
}
.activity-source-console {
  border-color: var(--border-color);
  background: color-mix(in srgb, var(--surface-4) 70%, transparent);
  color: var(--text-secondary);
}
.ac-run-log-section .ac-page-table-header,
.ac-run-log-section .ac-page-row {
  --ac-page-history-col: 220px;
}
.ci-run-log-section .ci-test-table-header,
.ci-run-log-section .ci-test-row {
  --ci-test-status-col: 220px;
}
.ac-run-log-section .ac-page-actions,
.ci-run-log-section .ci-test-actions {
  display: grid;
  /* Source badge + status pill center together as one unit under the column
     heading, mirroring how the history pill centers in the tables above.
     Fixed tracks keep the unit position identical for every label; 64px fits
     the widest source label ("Scheduled"). */
  grid-template-columns: 64px 104px;
  gap: 8px;
  align-items: center;
  justify-content: center;
  overflow: visible;
}
.ac-run-log-section .ac-page-actions .recent-status-pill,
.ci-run-log-section .ci-test-actions .recent-status-pill {
  width: 104px;
  justify-content: center;
}
.ci-run-log-section .ci-test-actions .recent-status-pill {
  min-width: 92px;
}
.activity-run-row-disabled.prompt-clickable-row {
  cursor: default;
}
.activity-run-row-disabled.prompt-clickable-row:hover {
  background: var(--interactive-surface);
  transform: none;
}
.ci-test-row {
  --ci-test-status-col: 220px;
  display: grid;
  grid-template-columns: minmax(0, 1fr) var(--ci-test-status-col);
  gap: 12px;
  align-items: center;
  padding: 0;
}
.ci-test-actions {
  justify-content: center;
  min-width: var(--ci-test-status-col);
  overflow: hidden;
}
.ci-test-actions .recent-status-pill {
  justify-content: center;
  width: 100%;
}
.ci-insight-cards-row {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  min-width: 0;
}
.ci-score-tables-row {
  display: flex;
  flex-direction: column;
  gap: 16px;
  min-width: 0;
}
.ci-insight-card { min-width: 0; overflow: hidden; }
.ci-insight-table-header {
  display: block;
  padding: 0 10px 6px 10px;
  color: var(--text-muted);
  font-size: 10px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.ci-insight-row {
  appearance: none;
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-width: 0;
  padding: 8px 10px;
  background: var(--surface-2);
  border: 0;
  border-radius: 6px;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: background 0.16s ease, transform 0.16s ease;
}
.ci-insight-row:hover {
  background: var(--surface-4);
  transform: translateX(2px);
}
.ci-insight-main,
.ci-insight-title-line {
  min-width: 0;
  display: flex;
  align-items: center;
  gap: 6px;
}
.ci-insight-title-line { width: 100%; }
.ci-insight-main {
  overflow: hidden;
  flex-direction: column;
  align-items: flex-start;
  gap: 3px;
}
.ci-insight-title {
  display: block;
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 400;
  line-height: 1.35;
}
.ci-insight-page {
  display: block;
  min-width: 0;
  overflow: hidden;
  text-align: left;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ci-history-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 2px;
  width: 126px;
  max-width: 100%;
  min-width: 0;
  padding: 3px 5px;
  border-radius: 999px;
  background: rgba(128, 128, 128, 0.08);
  line-height: 1;
}
.ci-history-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 16px;
  height: 16px;
  padding: 0 3px;
  border-radius: 999px;
  color: var(--text-muted);
  font-size: 9px;
  font-weight: 750;
  letter-spacing: -0.01em;
}
.ci-history-mark.pill-ci-strong { color: #22c55e; }
.ci-history-mark.pill-ci-good { color: #3b82f6; }
.ci-history-mark.pill-ci-average { color: #f59e0b; }
.ci-history-mark.pill-ci-weak { color: #f97316; }
.ci-history-mark.pill-ci-critical { color: #ef4444; }
.ci-history-mark.pill-denied,
.ci-history-mark.pill-site_error { color: #ef4444; }
.prompt-animated-section {
  animation: prompt-section-in 0.34s ease-out both;
}
@keyframes prompt-section-in {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* ═══════════════════════════════════════════════════════════════════════════
   Empty state: welcome + two product cards (CI / AC)
   ═══════════════════════════════════════════════════════════════════════════ */

/* Outer glassmorphism container */
.empty-state-cta {
  text-align: center;
  padding: 40px 28px;
  border: 1px solid var(--border);
  border-radius: 16px;
  background: rgba(var(--surface-card-rgb, 30 30 30), 0.6);
  backdrop-filter: blur(16px) saturate(1.4);
  -webkit-backdrop-filter: blur(16px) saturate(1.4);
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.15);
  animation: ctaAppear 0.6s ease both;
}

@keyframes ctaAppear {
  from { opacity: 0; transform: translateY(12px) scale(0.97); }
  to   { opacity: 1; transform: translateY(0) scale(1); }
}

/* Logo (replaces the title text). Theme-aware via [data-theme] on <html>. */
.empty-state-logo {
  display: block;
  margin: 0 auto 14px auto;
  line-height: 0;
}
.empty-state-logo-img {
  height: 40px;
  width: auto;
  max-width: 100%;
  display: none;
}
/* Default (dark theme, no [data-theme="light"]): show white variant */
.empty-state-logo-dark { display: inline-block; }
:root[data-theme="light"] .empty-state-logo-dark { display: none; }
:root[data-theme="light"] .empty-state-logo-light { display: inline-block; }

.empty-state-sub {
  font-size: 14px;
  color: var(--text-secondary);
  margin: 0 0 36px 0;
  line-height: 1.6;
}

/* Two-card layout with connector between */
.empty-state-cards {
  display: grid;
  grid-template-columns: 1fr auto 1fr;
  gap: 20px;
  align-items: stretch;
  text-align: left;
}

/* Product card (shared) */
.product-card {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 22px;
  border: 1px solid var(--border);
  border-radius: 14px;
  background: rgba(var(--surface-card-rgb, 30 30 30), 0.5);
  backdrop-filter: blur(12px) saturate(1.3);
  -webkit-backdrop-filter: blur(12px) saturate(1.3);
  cursor: pointer;
  transition: border-color 0.2s ease, transform 0.2s ease, box-shadow 0.3s ease;
  outline: none;
}
.product-card:focus-visible {
  border-color: var(--text-primary);
}
.product-card-ci:hover,
.product-card-ci:focus-visible {
  border-color: var(--ci-primary);
  transform: translateY(-3px);
  box-shadow: 0 8px 32px rgba(167, 139, 250, 0.18);
}
.product-card-ac:hover,
.product-card-ac:focus-visible {
  border-color: var(--ac-primary);
  transform: translateY(-3px);
  box-shadow: 0 8px 32px rgba(34, 197, 94, 0.18);
}

.product-card-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
  margin: 0 0 8px 0;
}
.product-card-body {
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.5;
  margin: 0 0 20px 0;
  flex: 1;
}
.product-card-cta {
  align-self: center;
  padding: 10px 22px;
  border: 1px solid transparent;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: background-color 0.2s, transform 0.15s, box-shadow 0.3s;
}
.cta-ci {
  background: var(--ci-primary);
  color: #1a1030;
  box-shadow: 0 0 0 rgba(167, 139, 250, 0);
}
.cta-ci:hover {
  background: color-mix(in srgb, var(--ci-primary) 85%, white);
  box-shadow: 0 0 20px rgba(167, 139, 250, 0.35);
  transform: translateY(-1px);
}
.cta-ac {
  background: var(--ac-primary);
  color: #06220f;
  box-shadow: 0 0 0 rgba(34, 197, 94, 0);
}
.cta-ac:hover {
  background: color-mix(in srgb, var(--ac-primary) 85%, white);
  box-shadow: 0 0 20px rgba(34, 197, 94, 0.35);
  transform: translateY(-1px);
}

/* Connector between the two cards: "the content loop" */
.product-connector {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  min-width: 64px;
  padding: 0 4px;
}
.connector-line {
  width: 1px;
  flex: 1;
  background: linear-gradient(180deg, transparent 0%, var(--border) 20%, var(--border) 80%, transparent 100%);
  min-height: 40px;
}
.connector-label {
  font-size: 10px;
  text-transform: uppercase;
  letter-spacing: 0.12em;
  color: var(--text-muted);
  white-space: nowrap;
  writing-mode: vertical-rl;
  transform: rotate(180deg);
}

/* Visual panel inside each product card.
   Kept intentionally subtle so content sits on top of it rather than being
   darkened by an overlay. */
.product-visual {
  position: relative;
  height: 180px;
  margin: -4px -4px 18px -4px;
  border-radius: 10px;
  overflow: hidden;
  background: rgba(255, 255, 255, 0.015);
  border: 1px solid rgba(255, 255, 255, 0.04);
}
:root[data-theme="light"] .product-visual {
  background: rgba(0, 0, 0, 0.02);
  border-color: rgba(0, 0, 0, 0.06);
}

/* ─── Content Intelligence animation ──────────────────────────────────────── */
.product-visual-ci .ci-doc {
  position: absolute;
  top: 18px;
  left: 16px;
  width: 110px;
  height: auto;
  animation: ciDocFloat 4s ease-in-out infinite;
}
@keyframes ciDocFloat {
  0%, 100% { transform: translateY(0); }
  50%      { transform: translateY(-3px); }
}

.ci-trend {
  position: absolute;
  right: 14px;
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: 10px;
  font-size: 10px;
  font-weight: 600;
  color: var(--ci-primary);
  background: rgba(167, 139, 250, 0.12);
  border: 1px solid rgba(167, 139, 250, 0.35);
  opacity: 0;
  transform: translateX(24px);
  animation: trendDrift 4.5s ease-in-out infinite;
}
.ci-trend-1 { top: 16px;  animation-delay: 0s;   }
.ci-trend-2 { top: 42px;  animation-delay: 0.5s; }
.ci-trend-3 { top: 68px;  animation-delay: 1s;   }
@keyframes trendDrift {
  0%              { opacity: 0; transform: translateX(24px); }
  20%, 70%        { opacity: 1; transform: translateX(0); }
  90%, 100%       { opacity: 0; transform: translateX(-6px); }
}

/* Score bands across the bottom */
.ci-bands {
  position: absolute;
  left: 14px;
  right: 14px;
  bottom: 14px;
  display: grid;
  grid-template-columns: repeat(5, 1fr);
  gap: 4px;
}
.ci-band {
  text-align: center;
  font-size: 9px;
  font-weight: 600;
  letter-spacing: 0.04em;
  padding: 4px 2px;
  border-radius: 4px;
  border: 1px solid transparent;
  opacity: 0.35;
  transition: opacity 0.3s;
}
.ci-band-critical { color: #ef4444; border-color: rgba(239, 68, 68, 0.3); }
.ci-band-weak     { color: #f97316; border-color: rgba(249, 115, 22, 0.3); }
.ci-band-average  { color: #f59e0b; border-color: rgba(245, 158, 11, 0.3); }
.ci-band-good     { color: #3b82f6; border-color: rgba(59, 130, 246, 0.3); }
.ci-band-strong   { color: #22c55e; border-color: rgba(34, 197, 94, 0.3); }
.product-visual-ci .ci-band-strong {
  animation: ciBandPulse 4.5s ease-in-out infinite;
}
@keyframes ciBandPulse {
  0%, 55%   { opacity: 0.35; background: transparent; }
  70%, 85%  { opacity: 1;    background: rgba(34, 197, 94, 0.12); }
  100%      { opacity: 0.35; background: transparent; }
}

/* ─── AI Citations animation ──────────────────────────────────────────────── */
/* Left-column elements (prompt / LLMs / response) leave room on the right
   for the stacked hashtag pills, mirroring the CI layout. The `right`
   inset gives the pill column ~110px of clear space. */
.ac-prompt {
  position: absolute;
  top: 12px;
  left: 14px;
  right: 120px;
  padding: 6px 10px;
  border-radius: 10px 10px 10px 2px;
  background: rgba(255, 255, 255, 0.06);
  border: 1px solid rgba(255, 255, 255, 0.08);
  font-size: 11px;
  color: var(--text-secondary);
  opacity: 0;
  animation: acPromptIn 5s ease-in-out infinite;
}
@keyframes acPromptIn {
  0%, 4%     { opacity: 0; transform: translateY(-4px); }
  12%, 80%   { opacity: 1; transform: translateY(0); }
  95%, 100%  { opacity: 0; transform: translateY(-2px); }
}

/* LLM row: left-anchored, content-sized (not spread across full width) so
   the rightmost logo (Grok) never crowds the hashtag pill column. */
.ac-llms {
  position: absolute;
  top: 66px;
  left: 14px;
  display: flex;
  align-items: center;
  gap: 10px;
}
/* Logos are pure-white monochrome SVGs, so we invert to black in light mode.
   Filter is intentionally not animated: the pulse uses opacity + scale only,
   which keeps the theme-conditional invert stable across the cycle. */
.ac-llm {
  width: 26px;
  height: 26px;
  object-fit: contain;
  opacity: 0.4;
  transition: opacity 0.3s, transform 0.3s;
  animation: acLlmPulse 5s ease-in-out infinite;
}
:root[data-theme="light"] .ac-llm { filter: invert(1); }

.ac-llms .ac-llm:nth-child(1) { animation-delay: 0.3s; }
.ac-llms .ac-llm:nth-child(2) { animation-delay: 0.6s; }
.ac-llms .ac-llm:nth-child(3) { animation-delay: 0.9s; }
.ac-llms .ac-llm:nth-child(4) { animation-delay: 1.2s; }
@keyframes acLlmPulse {
  0%, 30%   { opacity: 0.4; transform: scale(1); }
  40%, 55%  { opacity: 1;   transform: scale(1.15); }
  70%, 100% { opacity: 0.4; transform: scale(1); }
}

.ac-response {
  position: absolute;
  top: 112px;
  left: 14px;
  right: 120px;
  padding: 6px 10px;
  border-radius: 2px 10px 10px 10px;
  background: rgba(34, 197, 94, 0.08);
  border: 1px solid rgba(34, 197, 94, 0.2);
  font-size: 11px;
  color: var(--text-secondary);
  line-height: 1.3;
  opacity: 0;
  animation: acResponseIn 5s ease-in-out infinite;
}

/* AC hashtag pills: right column, stacked, drift in from the right (mirrors .ci-trend) */
.ac-trend {
  position: absolute;
  right: 14px;
  display: inline-flex;
  align-items: center;
  height: 20px;
  padding: 0 8px;
  border-radius: 10px;
  font-size: 10px;
  font-weight: 600;
  color: var(--ac-primary);
  background: rgba(34, 197, 94, 0.12);
  border: 1px solid rgba(34, 197, 94, 0.35);
  opacity: 0;
  transform: translateX(24px);
  animation: trendDrift 4.5s ease-in-out infinite;
  white-space: nowrap;
}
.ac-trend-1 { top: 14px; animation-delay: 0s;   }
.ac-trend-2 { top: 42px; animation-delay: 0.5s; }
.ac-trend-3 { top: 70px; animation-delay: 1s;   }
.ac-brand {
  color: var(--ac-primary);
  font-weight: 700;
}
@keyframes acResponseIn {
  0%, 55%    { opacity: 0; transform: translateY(4px); }
  65%, 90%   { opacity: 1; transform: translateY(0); }
  95%, 100%  { opacity: 0; transform: translateY(-2px); }
}

.ac-rate {
  position: absolute;
  right: 14px;
  bottom: 10px;
  font-size: 10px;
  font-weight: 700;
  color: var(--ac-primary);
  letter-spacing: 0.04em;
  opacity: 0;
  animation: acRateIn 5s ease-in-out infinite;
}
@keyframes acRateIn {
  0%, 75%    { opacity: 0; }
  82%, 95%   { opacity: 1; }
  100%       { opacity: 0; }
}

/* ─── Mobile: stack cards and reflow connector ────────────────────────────── */
@media (max-width: 720px) {
  .empty-state-page,
  .empty-state-cta,
  .empty-state-cards,
  .product-card,
  .product-visual {
    min-width: 0;
    max-width: 100%;
    box-sizing: border-box;
  }
  .empty-state-page {
    flex: 0 0 auto;
    padding-bottom: calc(20px + env(safe-area-inset-bottom));
    overflow: visible !important;
  }
  .empty-state-cta {
    width: 100%;
    padding: 22px 14px;
    overflow: visible !important;
  }
  .empty-state-logo {
    margin-bottom: 10px;
  }
  .empty-state-logo-img {
    height: 34px;
  }
  .empty-state-sub {
    margin-bottom: 22px;
    line-height: 1.45;
  }
  .empty-state-title { font-size: 22px; }
  .empty-state-cards {
    width: 100%;
    grid-template-columns: 1fr;
    grid-template-rows: auto auto auto;
    gap: 12px;
  }
  .product-connector {
    flex-direction: row;
    min-width: 0;
    padding: 0;
  }
  .connector-line {
    width: auto;
    height: 1px;
    min-height: 0;
    flex: 1;
    background: linear-gradient(90deg, transparent 0%, var(--border) 20%, var(--border) 80%, transparent 100%);
  }
  .connector-label {
    writing-mode: horizontal-tb;
    transform: none;
  }
  .product-card {
    padding: 16px;
  }
  .product-card-body {
    margin-bottom: 14px;
  }
  .product-visual {
    height: 148px;
    margin-bottom: 14px;
  }
}

/* ─── Mobile: Dashboard controls & overflow prevention ─────────────────────── */
@media (max-width: 768px) {
  /* Force all dashboard elements to respect viewport */
  .dashboard-block,
  .flex.flex-col.gap-6 {
    min-width: 0;
    max-width: 100%;
    overflow-x: visible;
  }
  .dashboard-block {
    padding: 0;
  }

  /* Dashboard header row - stack on mobile */
  .flex.justify-between.items-start {
    flex-direction: column;
    gap: 12px;
    width: 100%;
  }

  /* Dashboard view toggle - full width, buttons flex */
  .dashboard-view-toggle {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    width: 100%;
  }
  .view-toggle-btn {
    min-width: 0 !important;  /* Override base 120px */
    padding: 8px 4px;
    font-size: 10px;
    line-height: 1.15;
    white-space: normal;
  }

  /* Filter row - full width, wrap. Keep this scoped to dashboard filters;
     broad Tailwind selectors here were squeezing latest-results rows. */
  .dashboard-filter-row {
    display: grid !important;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    width: 100%;
    gap: 6px;
    align-items: stretch;
  }

  .dashboard-filter-row .domain-filter-menu {
    min-width: 0;
    width: 100%;
  }

  /* Domain filter - constrain width */
  .domain-filter-trigger {
    width: 100%;
    max-width: none;
    justify-content: space-between;
  }
  .domain-filter-label {
    overflow: hidden;
    text-overflow: ellipsis;
  }

  /* LLM selector - shrink buttons */
  .llm-selector-wrapper {
    grid-column: 1 / -1;
    width: 100%;
    max-width: none;
  }
  .llm-selector-wrapper.collapsed {
    display: none;
  }
  .llm-selector {
    width: 100%;
  }
  .llm-selector-btn {
    flex: 1 1 0;
    min-width: 0;
    padding: 6px 6px;
    font-size: 11px;
  }

  /* Time range - smaller */
  .time-range-selector {
    grid-column: 1 / -1;
    width: 100%;
  }
  .time-range-btn {
    flex: 1 1 0;
    padding: 4px 6px;
    font-size: 11px;
    min-width: 0;
  }

  /* Chart containers - prevent overflow */
  .charts-row {
    min-width: 0;
  }
  .chart-container {
    min-width: 0;
    overflow: hidden;
  }
  .chart {
    max-width: 100%;
  }

  /* Mention rate chart - full width */
  .mention-rate-chart {
    min-width: 0;
  }
  .mention-rate-chart-header {
    flex-direction: column;
    align-items: stretch;
  }
  .competitor-chart-menu,
  .competitor-chart-trigger {
    width: 100%;
  }
  .competitor-chart-dropdown {
    left: 0;
    right: auto;
    width: min(280px, calc(100dvw - 32px));
  }

  /* Recent tests cards - prevent overflow */
  .recent-test-header {
    align-items: stretch;
    flex-direction: column;
    gap: 10px;
  }
  .recent-test-info {
    width: 100%;
    align-items: center;
    text-align: center;
  }
  .recent-test-name,
  .recent-test-sub {
    display: block;
    max-width: 100%;
    text-align: center;
  }
  .recent-test-name,
  .ci-insight-title {
    white-space: normal;
    overflow-wrap: anywhere;
    line-height: 1.35;
  }
  .recent-test-sub,
  .ci-insight-page {
    white-space: normal;
    overflow-wrap: anywhere;
  }
  .prompt-performance-item.prompt-clickable-row,
  .ac-page-item.prompt-clickable-row,
  .ci-test-item.prompt-clickable-row {
    padding: 10px 12px;
  }
  .ci-insight-row {
    padding: 10px 12px;
  }
  .recent-test-actions {
    display: grid;
    flex-shrink: 1 !important;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
    width: 100%;
  }
  .recent-test-actions .recent-status-pill {
    grid-column: 1 / -1;
    justify-content: center;
    width: 100%;
  }
  .recent-test-actions .recent-btn {
    width: 100%;
    text-align: center;
  }
  .prompt-performance-row,
  .prompt-performance-meta {
    align-items: center;
    text-align: center;
  }
  .prompt-score-grid,
  .prompt-signal-filter-grid,
  .prompt-platform-list,
  .prompt-insight-cards-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .prompt-performance-table-header {
    display: none;
  }
  .ac-page-table-header {
    display: none;
  }
  .ci-test-table-header {
    display: none;
  }
  .prompt-performance-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .ac-page-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .ci-test-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .ci-insight-cards-row {
    grid-template-columns: minmax(0, 1fr);
  }
  .ci-insight-table-header {
    display: none;
  }
  .ci-insight-row {
    grid-template-columns: minmax(0, 1fr);
    text-align: center;
  }
  .ci-insight-main,
  .ci-insight-title-line {
    align-items: center;
    justify-content: center;
    text-align: center;
  }
  .ci-insight-page {
    text-align: center;
  }
  .ac-page-actions {
    display: flex;
    min-width: 0;
    width: 100%;
    justify-content: center;
  }
  .ac-page-history-pill {
    width: auto;
    max-width: 100%;
    justify-self: center;
  }
  .ci-test-actions {
    display: flex;
    min-width: 0;
    width: 100%;
    justify-content: center;
  }
  .prompt-performance-meta {
    min-width: 0;
    width: 100%;
  }
  .prompt-signal-matrix {
    width: 100%;
  }
  .prompt-performance-actions {
    display: flex;
    width: 100%;
    justify-content: center;
  }
  .prompt-history-pill {
    width: auto;
    max-width: 100%;
    min-width: 0;
    justify-self: center;
  }
  .ci-history-pill {
    width: auto;
    max-width: 100%;
    justify-self: center;
  }

  /* Activity body grid - single column */
  .activity-body {
    grid-template-columns: auto 1fr;
  }
  .activity-body .value {
    max-width: 100%;
  }

  /* Tag pills - allow truncation */
  .tag-filter-pill,
  .tag-option-pill {
    max-width: 100px;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  /* Delete dialog - fit screen */
  .delete-dialog {
    min-width: 0;
    width: calc(100% - 32px);
    max-width: 320px;
  }

  /* Domain dropdown - fit screen */
  .domain-dropdown {
    min-width: 0;
    width: min(280px, calc(100dvw - 32px));
    max-width: 280px;
  }

  /* Dashboard tables: stack cards and let row internals compress naturally. */
  .ac-dashboard-cards-row {
    grid-template-columns: minmax(0, 1fr);
    gap: 12px;
    min-width: 0;
  }
  .ac-cited-domains-card,
  .ac-competitor-card {
    min-width: 0;
    overflow: hidden;
    padding: 14px;
  }
  .ac-table-header {
    display: none;
  }
  .ac-cited-domain-row,
  .ac-competitor-row {
    gap: 8px;
    padding: 8px;
    min-width: 0;
  }
  .ac-cited-domain-stats {
    flex: 0 0 auto;
    width: auto;
  }
  .ac-cited-domain-count {
    min-width: 44px;
    width: auto;
    padding: 2px 8px;
  }
  .ac-competitor-row {
    align-items: flex-start;
    flex-wrap: wrap;
  }
  .ac-competitor-name {
    flex: 1 1 calc(100% - 28px);
  }
  .ac-competitor-stats {
    display: grid;
    flex: 1 1 100%;
    grid-template-columns: minmax(44px, auto) minmax(0, 1fr) minmax(0, 1fr);
    gap: 6px;
    min-width: 0;
    padding-left: 26px;
  }
  .ac-competitor-stats .recent-status-pill,
  .ac-competitor-stat {
    width: auto;
    min-width: 0;
    padding-left: 6px;
    padding-right: 6px;
  }
}

/* Reduced-motion: kill the loop animations, keep the layout */
@media (prefers-reduced-motion: reduce) {
  .ci-doc,
  .ci-trend,
  .ac-trend,
  .product-visual-ci .ci-band-strong,
  .ac-prompt,
  .ac-llm,
  .ac-response,
  .ac-rate {
    animation: none;
  }
  .ci-trend,
  .ac-trend,
  .ac-prompt,
  .ac-response,
  .ac-rate { opacity: 1; transform: none; }
  .product-visual-ci .ci-band-strong { opacity: 1; background: rgba(34, 197, 94, 0.12); }
  /* Leave .ac-llm filter alone so the light-mode invert stays applied */
  .ac-llm { opacity: 1; }
}


/* ECharts containers */
.charts-row {
  display: grid;
  grid-template-columns: 1fr 2fr;
  gap: 16px;
  /* Prevent chart overflow when container shrinks */
  min-width: 0;
}
@media (max-width: 768px) {
  .charts-row {
    grid-template-columns: 1fr;
  }
}
.chart-container {
  background: var(--surface-2);
  border: 0;
  border-radius: 10px;
  padding: 16px;
  min-height: 240px;
  /* Critical: prevent overflow on resize */
  min-width: 0;
  overflow: hidden;
}
.chart-container.chart-wide {
  min-height: 240px;
}
.chart-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  text-transform: uppercase;
  letter-spacing: 0.04em;
  margin: 0 0 12px 0;
}
.mention-rate-chart-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.mention-rate-chart-header .chart-title { margin-bottom: 0; }
.mention-rate-chart-context {
  margin: 4px 0 0 0;
  color: var(--text-muted);
  font-size: 11px;
  line-height: 1.3;
}
.competitor-chart-menu {
  display: none; /* Temporarily hidden; competitor plotting logic stays intact for later. */
  flex-shrink: 0;
}
.competitor-chart-trigger {
  height: 32px;
  padding: 6px 10px;
  background: transparent;
}
.competitor-chart-trigger:hover,
.competitor-chart-trigger[aria-expanded='true'],
.competitor-chart-trigger.has-selection {
  background: var(--interactive-hover);
}
.competitor-chart-plus {
  color: #22c55e;
  font-size: 15px;
  font-weight: 800;
  line-height: 1;
}
.competitor-chart-dropdown {
  right: 0;
  left: auto;
  min-width: 260px;
  padding: 4px;
  border-radius: 8px;
}
.competitor-chart-option { gap: 8px; }
.competitor-chart-option.selected {
  background: var(--interactive-active);
  color: var(--text-primary);
}
.competitor-chart-option.disabled {
  opacity: 0.45;
  cursor: not-allowed;
}
.competitor-chart-clear {
  justify-content: center;
  color: var(--text-muted);
  border-top: 0;
  margin-top: 4px;
}
.top-pages-title { margin-bottom: 0; }
.lowest-pages-section { margin-top: 4px; }
.pages-list-heading {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.top-page-meta-row {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}
.meta-pill {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border-radius: 6px;
  background: var(--surface-6);
  border: 1px solid var(--surface-6);
  font-size: 11px;
  color: var(--text-muted);
  flex-shrink: 0;
}
.meta-pill.meta-market {
  color: var(--text-muted);
}
.meta-pill.meta-url {
  max-width: min(520px, 100%);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--text-secondary);
}
.chart {
  width: 100%;
  height: 200px;
  /* Prevent chart from overflowing container */
  max-width: 100%;
}
/* Half-doughnut needs extra bottom space for the semi-circle */
.chart.chart-half-doughnut {
  height: 180px;
}

/* ═══════════════════════════════════════════════════════════════════════════ */
/* AC Dashboard Cards: Cited Domains + Competitors (matching App.vue UI)       */
/* ═══════════════════════════════════════════════════════════════════════════ */
.ac-dashboard-cards-row {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 1rem;
}
.ac-dashboard-cards-row > .ac-cited-domains-card:only-child,
.ac-dashboard-cards-row > .ac-competitor-card:only-child,
.ac-dashboard-cards-row > .ac-result-empty-card:only-child {
  grid-column: 1 / -1;
}
@media (max-width: 768px) {
  .ac-dashboard-cards-row {
    grid-template-columns: 1fr;
  }
}

/* Cited Domains Card - exact match to App.vue */
.ac-cited-domains-card {
  background: var(--surface-3); border: 0; border-radius: 10px;
  padding: 16px;
}
.ac-cited-domains-header {
  display: flex; align-items: center; gap: 8px; margin-bottom: 12px;
  font-size: 13px; font-weight: 600; color: var(--text-primary);
}
.ac-cited-domains-icon { width: 16px; height: 16px; color: #22c55e; }
.ac-cited-domains-total {
  font-size: 11px; font-weight: 500; color: var(--text-muted); margin-left: auto;
}
.ac-cited-domains-list { display: flex; flex-direction: column; gap: 6px; }
.ac-cited-domain-row {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px;
  background: var(--surface-2); border-radius: 6px;
}
.ac-cited-domain-rank {
  width: 18px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-align: center; flex-shrink: 0;
}
.ac-cited-domain-favicon {
  width: 16px; height: 16px; border-radius: 2px; background: #fff; padding: 1px; flex-shrink: 0;
}
.ac-cited-domain-name { flex: 1; font-size: 13px; color: var(--text-primary); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ac-cited-domain-stats {
  display: flex; justify-content: flex-end; flex-shrink: 0;
  width: 208px; /* Match competitor stats total: 48 + 8 + 72 + 8 + 72 */
}
.ac-cited-domain-count {
  font-size: 12px; font-weight: 600; color: #22c55e;
  background: rgba(34, 197, 94, 0.1); padding: 2px 0; border-radius: 4px;
  width: 72px; text-align: center;
}
.ac-cited-domains-pagination {
  display: flex; align-items: center; justify-content: center; gap: 12px;
  margin-top: 12px; padding-top: 12px; border-top: 0;
}
.ac-domains-page-btn {
  width: 28px; height: 28px; display: flex; align-items: center; justify-content: center;
  background: var(--surface-4); border: 0; border-radius: 6px;
  color: var(--text-secondary); cursor: pointer; transition: all 0.15s;
}
.ac-domains-page-btn:hover:not(:disabled) { background: var(--surface-8); color: var(--text-primary); }
.ac-domains-page-btn:disabled { opacity: 0.3; cursor: not-allowed; }
.ac-domains-page-btn svg { width: 14px; height: 14px; }
.ac-domains-page-info { font-size: 12px; color: var(--text-muted); min-width: 50px; text-align: center; }

/* Competitor Card - exact match to App.vue */
.ac-competitor-card {
  background: var(--surface-3); border: 0; border-radius: 10px;
  padding: 16px;
}
.ac-competitor-header {
  display: flex; align-items: center; gap: 8px; margin-bottom: 12px;
  font-size: 13px; font-weight: 600; color: var(--text-primary);
}
.ac-competitor-icon { width: 16px; height: 16px; color: #22c55e; }
.ac-competitor-total {
  font-size: 11px; font-weight: 500; color: var(--text-muted); margin-left: auto;
}
.ac-competitor-list { display: flex; flex-direction: column; gap: 6px; }
.ac-competitor-row {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px;
  background: var(--surface-2); border-radius: 6px;
}
/* Table column headers */
.ac-table-header {
  display: flex; align-items: center; gap: 8px; padding: 4px 10px;
}
.ac-table-header-spacer { flex: 1; }
.ac-table-header-label {
  font-size: 10px; font-weight: 600; color: var(--text-muted); text-transform: uppercase;
  letter-spacing: 0.5px; text-align: center; white-space: nowrap;
}
.ac-table-col-rate { width: 48px; }
.ac-table-col-response { width: 72px; }
.ac-table-col-citations { width: 72px; }

/* Domains table header - align "Citations" over the rightmost 72px column */
.ac-domains-table-header {
  justify-content: flex-end;
}
.ac-domains-table-header .ac-table-header-spacer { display: none; }
.ac-domains-table-header .ac-table-col-citations-wide {
  width: 72px; text-align: center;
}

.ac-competitor-rank {
  width: 18px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-align: center; flex-shrink: 0;
}
.ac-competitor-name { flex: 1; font-size: 13px; color: var(--text-primary); min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ac-competitor-stats { display: flex; gap: 8px; flex-shrink: 0; }
.ac-competitor-stat {
  font-size: 11px; color: var(--text-muted); padding: 2px 0;
  background: var(--surface-4); border-radius: 4px;
  width: 72px; text-align: center;
}
.ac-competitor-stat.has-mentions-green { color: #22c55e; background: rgba(34, 197, 94, 0.1); font-weight: 600; }
.ac-competitor-stat.has-mentions-blue { color: #0ea5e9; background: rgba(14, 165, 233, 0.1); font-weight: 600; }

/* Competitor mention rate pills */
.ac-competitor-stats .recent-status-pill {
  display: inline-flex; align-items: center; justify-content: center; padding: 2px 0;
  border-radius: 999px; border: 1px solid transparent;
  font-size: 11px; font-weight: 600;
  width: 48px;
}

.ac-result-empty-card {
  display: flex;
  align-items: center;
  gap: 12px;
  min-height: 116px;
  padding: 20px;
  background: var(--surface-3);
  border: 0;
  border-radius: 10px;
  color: var(--text-muted);
}
.ac-result-empty-icon {
  width: 20px;
  height: 20px;
  flex-shrink: 0;
  color: #22c55e;
}
.ac-result-empty-copy {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ac-result-empty-title {
  color: var(--text-primary);
  font-size: 13px;
  font-weight: 600;
}
.ac-result-empty-copy p {
  margin: 0;
  font-size: 13px;
  line-height: 1.45;
}

/* Competitor pagination (same as domains) */
.ac-competitor-pagination {
  display: flex; align-items: center; justify-content: center; gap: 12px;
  margin-top: 12px; padding-top: 12px; border-top: 0;
}

/* Final mobile overrides for AC dashboard tables.
   Kept after the desktop table definitions so these rules win in cascade. */
@media (max-width: 768px) {
  .ac-table-header {
    display: flex;
  }

  .ac-competitor-table-header {
    display: none;
  }

  .ac-domains-table-header {
    display: none;
  }

  .ac-dashboard-cards-row {
    grid-template-columns: minmax(0, 1fr);
  }

  .ac-cited-domains-card,
  .ac-competitor-card {
    min-width: 0;
    overflow: hidden;
  }

  .ac-competitor-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    align-items: center;
    gap: 8px;
  }

  .ac-competitor-rank {
    display: none;
  }

  .ac-competitor-name {
    grid-column: 1;
    grid-row: 1;
    align-self: center;
    text-align: center;
    white-space: normal;
    overflow: visible;
    line-height: 1.35;
    font-weight: 600;
  }

  .ac-competitor-stats {
    display: grid;
    grid-column: 1;
    grid-row: 2;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
    width: 100%;
    min-width: 0;
    padding-left: 0;
    margin-top: 6px;
    flex: none;
  }

  .ac-competitor-stats .recent-status-pill,
  .ac-competitor-stat {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
    width: auto;
    min-width: 0;
    justify-content: center;
    text-align: center;
    padding-left: 6px;
    padding-right: 6px;
  }

  .ac-competitor-stats .recent-status-pill::after,
  .ac-competitor-stat::after {
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.08em;
    line-height: 1.1;
    text-transform: uppercase;
    color: var(--text-muted);
  }

  .ac-competitor-stats .recent-status-pill::after {
    content: 'Rate';
  }

  .ac-competitor-stats .ac-competitor-stat:nth-child(2)::after {
    content: 'Responses';
  }

  .ac-competitor-stats .ac-competitor-stat:nth-child(3)::after {
    content: 'Citations';
  }

  .ac-cited-domain-stats {
    flex: 0 0 auto;
    width: auto;
  }

  .ac-cited-domain-count {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    width: auto;
    min-width: 56px;
    padding-top: 4px;
    padding-bottom: 4px;
    padding-left: 8px;
    padding-right: 8px;
  }

  .ac-cited-domain-count::after {
    content: 'Citations';
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 0.06em;
    line-height: 1.1;
    text-transform: uppercase;
    color: var(--text-muted);
  }
}
</style>
