<template>
  <div class="max-w-[800px] w-full">
    <!-- Content Intelligence Flow - Step Wizard -->
    <template v-if="formData.testType === 'content_intelligence'">
      <div class="mb-6">
        <h2 class="text-xl font-semibold text-text-primary m-0 mb-1 leading-[1.3]">Content Intelligence</h2>
        <p class="text-sm text-text-secondary m-0">Analyze page content, discover trends and opportunities.</p>
      </div>

      <!-- Step Indicators -->
      <div class="ci-steps">
        <button
          type="button"
          :class="['ci-step', { active: ciStep === 1, completed: ciStep > 1 }]"
          @click="ciStep > 1 && goToStep(1)"
          :disabled="ciStep < 1"
        >
          <span class="ci-step-number">
            <Check v-if="ciStep > 1" :size="14" :stroke-width="3" />
            <template v-else>1</template>
          </span>
          <span class="ci-step-label">Page & Market</span>
        </button>
        <div class="ci-step-line" :class="{ completed: ciStep > 1 }"></div>
        <button
          type="button"
          :class="['ci-step', { active: ciStep === 2, completed: ciStep > 2 }]"
          @click="ciStep > 2 && goToStep(2)"
          :disabled="ciStep < 2"
        >
          <span class="ci-step-number">
            <Check v-if="ciStep > 2" :size="14" :stroke-width="3" />
            <template v-else>2</template>
          </span>
          <span class="ci-step-label">Settings</span>
        </button>
        <div class="ci-step-line" :class="{ completed: ciStep > 2 }"></div>
        <button
          type="button"
          :class="['ci-step', { active: ciStep === 3 }]"
          :disabled="ciStep < 3"
        >
          <span class="ci-step-number">3</span>
          <span class="ci-step-label">Review</span>
        </button>
      </div>

      <!-- Step 1: URL + Market Context -->
      <div v-if="ciStep === 1" class="ci-step-content">
        <div :class="['form-group', { 'has-error': ciUrlError }]">
          <label for="url">What page would you like to analyze?</label>
          <input
            id="url"
            v-model="formData.url"
            type="url"
            placeholder="https://example.com/blog/my-article"
            @keydown.enter.prevent="nextStep"
          />
          <Transition name="form-msg">
            <p v-if="ciUrlError" class="form-error">{{ ciUrlError }}</p>
          </Transition>
        </div>
        <!-- Market Context -->
        <div class="form-group market-context-group">
          <label>Language and market</label>
          <div class="market-context-dropdowns">
            <MarketSelector
              v-model="formData.language"
              :options="LANGUAGE_OPTIONS"
              placeholder="Language"
              search-placeholder="Search languages..."
            />
            <MarketSelector
              v-model="formData.country"
              :options="COUNTRY_OPTIONS"
              placeholder="Country"
              search-placeholder="Search markets..."
            />
          </div>
        </div>
        <div class="ci-step-actions">
          <button type="button" class="ci-next-btn" @click="nextStep">
            Next
            <ChevronRight :size="16" />
          </button>
        </div>
      </div>

      <!-- Step 2: Settings (Frequency + Tags) -->
      <div v-if="ciStep === 2" class="ci-step-content">
        <div class="ci-step-summary" @click="goToStep(1)">
          <span class="ci-summary-label">URL:</span>
          <span class="ci-summary-value">{{ formData.url }}</span>
          <Pencil :size="12" class="ci-summary-edit" />
        </div>
        <div class="form-group ci-frequency-group">
          <label>Test frequency</label>
          <div class="ci-frequency-options">
            <button
              type="button"
              :class="['ci-freq-btn', { active: scheduleValue === 0 }]"
              @click="scheduleValue = 0"
            >
              Single run
            </button>
            <button
              type="button"
              :class="['ci-freq-btn', { active: scheduleValue === 1 }]"
              @click="scheduleValue = 1"
            >
              Daily
            </button>
            <button
              type="button"
              :class="['ci-freq-btn', { active: scheduleValue === 2 }]"
              @click="scheduleValue = 2"
            >
              Weekly
            </button>
          </div>
        </div>
        <!-- Tags (optional, max 5) -->
        <div class="form-group">
          <label for="ci-tags">Optional: Tags <span class="label-counter" :class="{ 'limit-shake': tagLimitShake, 'at-limit': formData.tags.length >= 5 }">{{ formData.tags.length }}/5</span></label>
          <div class="tags-input-wrapper">
            <div class="tags-pills">
              <span
                v-for="(tag, idx) in formData.tags"
                :key="idx"
                class="tag-pill"
              >
                {{ tag }}
                <button type="button" class="tag-remove" @click="removeTag(idx)">×</button>
              </span>
              <input
                v-if="formData.tags.length < 5"
                id="ci-tags"
                v-model="tagInput"
                type="text"
                class="tag-input"
                placeholder="Type a tag name and press comma or Enter"
                @keydown.enter.prevent="addTag"
                @keydown.,.prevent="addTag"
              />
            </div>
          </div>
        </div>
        <div class="ci-step-actions">
          <button type="button" class="ci-back-btn" @click="goToStep(1)">
            <ChevronLeft :size="16" />
            Back
          </button>
          <button type="button" class="ci-next-btn" @click="nextStep">
            Next
            <ChevronRight :size="16" />
          </button>
        </div>
      </div>

      <!-- Step 3: Review -->
      <div v-if="ciStep === 3" class="ci-step-content">
        <p class="ci-review-header">Ready to start analyzing</p>
        <div class="ci-step-summary" @click="goToStep(1)">
          <span class="ci-summary-label">URL:</span>
          <span class="ci-summary-value">{{ formData.url }}</span>
          <Pencil :size="12" class="ci-summary-edit" />
        </div>
        <div class="ci-step-summary" @click="goToStep(1)">
          <span class="ci-summary-label">Market:</span>
          <span class="ci-summary-value">{{ marketContextLabel }}</span>
          <Pencil :size="12" class="ci-summary-edit" />
        </div>
        <div class="ci-step-summary" @click="goToStep(2)">
          <span class="ci-summary-label">Schedule:</span>
          <span class="ci-summary-value">{{ scheduleLabel }}</span>
          <Pencil :size="12" class="ci-summary-edit" />
        </div>
        <div v-if="formData.tags.length" class="ci-step-summary" @click="goToStep(2)">
          <span class="ci-summary-label">Tags:</span>
          <span class="ci-summary-value">{{ formData.tags.join(', ') }}</span>
          <Pencil :size="12" class="ci-summary-edit" />
        </div>

        <Transition name="form-msg">
          <div v-if="error" class="error mt-4">{{ error }}</div>
        </Transition>

        <div class="ci-step-actions ci-final-actions">
          <button type="button" class="ci-back-btn" @click="goToStep(2)">
            <ChevronLeft :size="16" />
            Back
          </button>
          <button type="button" class="ci-submit-btn" @click="handleSubmit">
            Analyze page
          </button>
        </div>
      </div>
    </template>

    <!-- AI Visibility Flow - Progressive Disclosure Wizard -->
    <template v-else>
      <div class="mb-6">
        <h2 class="text-xl font-semibold text-text-primary m-0 mb-1 leading-[1.3]">AI Visibility</h2>
        <p class="text-sm text-text-secondary m-0">{{ acIntroText }}</p>
      </div>

      <!-- Step Indicators (4 steps) -->
      <div class="ac-steps">
        <button
          type="button"
          :class="['ac-step-indicator', { active: acStep === 1, completed: acStep > 1 }]"
          @click="acStep > 1 && goToAcStep(1)"
          :disabled="acStep < 1"
        >
          <span class="ac-step-number">
            <Check v-if="acStep > 1" :size="14" :stroke-width="3" />
            <template v-else>1</template>
          </span>
          <span class="ac-step-label">Page & Market</span>
        </button>
        <div class="ac-step-line" :class="{ completed: acStep > 1 }"></div>
        <button
          type="button"
          :class="['ac-step-indicator', { active: acStep === 2, completed: acStep > 2 }]"
          @click="acStep > 2 && goToAcStep(2)"
          :disabled="acStep < 2"
        >
          <span class="ac-step-number">
            <Check v-if="acStep > 2" :size="14" :stroke-width="3" />
            <template v-else>2</template>
          </span>
          <span class="ac-step-label">Settings</span>
        </button>
        <div class="ac-step-line" :class="{ completed: acStep > 2 }"></div>
        <button
          type="button"
          :class="['ac-step-indicator', { active: acStep === 3, completed: acStep > 3 }]"
          @click="acStep > 3 && goToAcStep(3)"
          :disabled="acStep < 3"
        >
          <span class="ac-step-number">
            <Check v-if="acStep > 3" :size="14" :stroke-width="3" />
            <template v-else>3</template>
          </span>
          <span class="ac-step-label">AI prompts</span>
        </button>
        <div class="ac-step-line" :class="{ completed: acStep > 3 }"></div>
        <button
          type="button"
          :class="['ac-step-indicator', { active: acStep === 4 }]"
          :disabled="acStep < 4"
        >
          <span class="ac-step-number">4</span>
          <span class="ac-step-label">Review</span>
        </button>
      </div>

      <!-- Step 1: URL + Brand + Market Context -->
      <div v-if="acStep === 1" class="ac-step-content">
        <div :class="['form-group', { 'has-error': acUrlError }]">
          <label for="ac-url">Paste a page URL</label>
          <input
            id="ac-url"
            ref="acUrlInput"
            v-model="formData.url"
            type="url"
            placeholder="https://example.com"
            @keydown.enter.prevent="focusBrandInput"
            @blur="autoFillBrand"
          />
          <Transition name="form-msg">
            <p v-if="acUrlError" class="form-error">{{ acUrlError }}</p>
          </Transition>
        </div>
        <div :class="['form-group', { 'has-error': acBrandError }]">
          <label for="ac-brand">Brand or name to track</label>
          <input
            id="ac-brand"
            ref="acBrandInput"
            v-model="formData.brandName"
            type="text"
            placeholder="e.g., Acme Outdoor"
            @keydown.enter.prevent="nextAcStep"
          />
          <Transition name="form-msg">
            <p v-if="acBrandError" class="form-error">{{ acBrandError }}</p>
          </Transition>
        </div>
        <!-- Market Context -->
        <div class="form-group market-context-group">
          <label>Language and market</label>
          <div class="market-context-dropdowns">
            <MarketSelector
              v-model="formData.language"
              :options="LANGUAGE_OPTIONS"
              placeholder="Language"
              search-placeholder="Search languages..."
            />
            <MarketSelector
              v-model="formData.country"
              :options="COUNTRY_OPTIONS"
              placeholder="Country"
              search-placeholder="Search markets..."
            />
          </div>
        </div>
        <div class="ac-step-actions">
          <button type="button" class="ac-next-btn" @click="nextAcStep">
            Next
            <ChevronRight :size="16" />
          </button>
        </div>
      </div>

      <!-- Step 2: Settings (Competitors + Platforms + Frequency + Tags) -->
      <div v-if="acStep === 2" class="ac-step-content">
        <div class="ac-step-summary" @click="goToAcStep(1)">
          <span class="ac-summary-label">{{ formData.brandName }}</span>
          <span class="ac-summary-value ac-summary-url">{{ formData.url }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>

        <!-- Competitors (optional, max 10) -->
        <div class="form-group">
          <label for="ac-competitors">Optional: Competitors <span class="label-counter" :class="{ 'limit-shake': competitorLimitShake, 'at-limit': formData.competitors.length >= 10 }">{{ formData.competitors.length }}/10</span></label>
          <div class="competitors-input-wrapper">
            <div class="competitors-pills">
              <span
                v-for="(comp, idx) in formData.competitors"
                :key="idx"
                class="competitor-pill"
              >
                {{ comp }}
                <button type="button" class="competitor-remove" @click="removeCompetitor(idx)">×</button>
              </span>
              <input
                v-if="formData.competitors.length < 10"
                id="ac-competitors"
                v-model="competitorInput"
                type="text"
                maxlength="200"
                class="competitor-input"
                placeholder="Type competitor name and press comma or Enter"
                @keydown.enter.prevent="addCompetitor"
                @keydown.,.prevent="addCompetitor"
              />
            </div>
          </div>
        </div>

        <!-- Platforms (multi-select chips: glyph + word) -->
        <div class="form-group ac-platforms-group">
          <label>AI platforms</label>
          <div class="ac-platform-options">
            <button
              v-for="p in visiblePlatformOptions"
              :key="p.id"
              type="button"
              :class="['ac-platform-btn-wizard', { active: selectedPlatforms.has(p.id) }]"
              :aria-pressed="selectedPlatforms.has(p.id)"
              @click="togglePlatform(p.id)"
            >
              <!-- Inline glyph SVGs match the AC result tabs in App.vue -->
              <svg v-if="p.id === 'perplexity'" class="ac-platform-btn-logo" viewBox="0 0 28 36" fill="none" stroke="currentColor" stroke-miterlimit="10">
                <path d="M23.566,1.398l-9.495,9.504h9.495V1.398v2.602V1.398Zm-9.496,9.504L4.574,1.398v9.504h9.496Zm-.021-10.902v36m9.517-15.596l-9.495-9.504v13.625l9.495,9.504v-13.625Zm-18.991,0l9.496-9.504v13.625l-9.496,9.504v-13.625ZM.5,10.9v13.57h4.074v-4.066l9.496-9.504H.5Zm13.57,0l9.495,9.504v4.066h4.075v-13.57h-13.57Z"/>
              </svg>
              <svg v-else-if="p.id === 'openai'" class="ac-platform-btn-logo" viewBox="0 0 320 320" fill="currentColor">
                <path d="m297.06 130.97c7.26-21.79 4.76-45.66-6.85-65.48-17.46-30.4-52.56-46.04-86.84-38.68-15.25-17.18-37.16-26.95-60.13-26.81-35.04-.08-66.13 22.48-76.91 55.82-22.51 4.61-41.94 18.7-53.31 38.67-17.59 30.32-13.58 68.54 9.92 94.54-7.26 21.79-4.76 45.66 6.85 65.48 17.46 30.4 52.56 46.04 86.84 38.68 15.24 17.18 37.16 26.95 60.13 26.8 35.06.09 66.16-22.49 76.94-55.86 22.51-4.61 41.94-18.7 53.31-38.67 17.57-30.32 13.55-68.51-9.94-94.51zm-120.28 168.11c-14.03.02-27.62-4.89-38.39-13.88.49-.26 1.34-.73 1.89-1.07l63.72-36.8c3.26-1.85 5.26-5.32 5.24-9.07v-89.83l26.93 15.55c.29.14.48.42.52.74v74.39c-.04 33.08-26.83 59.9-59.91 59.97zm-128.84-55.03c-7.03-12.14-9.56-26.37-7.15-40.18.47.28 1.3.79 1.89 1.13l63.72 36.8c3.23 1.89 7.23 1.89 10.47 0l77.79-44.92v31.1c.02.32-.13.63-.38.83l-64.41 37.19c-28.69 16.52-65.33 6.7-81.92-21.95zm-16.77-139.09c7-12.16 18.05-21.46 31.21-26.29 0 .55-.03 1.52-.03 2.2v73.61c-.02 3.74 1.98 7.21 5.23 9.06l77.79 44.91-26.93 15.55c-.27.18-.61.21-.91.08l-64.42-37.22c-28.63-16.58-38.45-53.21-21.95-81.89zm221.26 51.49-77.79-44.92 26.93-15.54c.27-.18.61-.21.91-.08l64.42 37.19c28.68 16.57 38.51 53.26 21.94 81.94-7.01 12.14-18.05 21.44-31.2 26.28v-75.81c.03-3.74-1.96-7.2-5.2-9.06zm26.8-40.34c-.47-.29-1.3-.79-1.89-1.13l-63.72-36.8c-3.23-1.89-7.23-1.89-10.47 0l-77.79 44.92v-31.1c-.02-.32.13-.63.38-.83l64.41-37.16c28.69-16.55 65.37-6.7 81.91 22 6.99 12.12 9.52 26.31 7.15 40.1zm-168.51 55.43-26.94-15.55c-.29-.14-.48-.42-.52-.74v-74.39c.02-33.12 26.89-59.96 60.01-59.94 14.01 0 27.57 4.92 38.34 13.88-.49.26-1.33.73-1.89 1.07l-63.72 36.8c-3.26 1.85-5.26 5.31-5.24 9.06l-.04 89.79zm14.63-31.54 34.65-20.01 34.65 20v40.01l-34.65 20-34.65-20z"/>
              </svg>
              <svg v-else-if="p.id === 'grok'" class="ac-platform-btn-logo" viewBox="0 0 34 33" fill="currentColor">
                <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436"/>
                <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341"/>
              </svg>
              <svg v-else-if="p.id === 'gemini'" class="ac-platform-btn-logo" viewBox="0 0 65 65" fill="currentColor">
                <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
              </svg>
              <span>{{ p.label }}</span>
            </button>
          </div>
          <p v-if="visiblePlatformOptions.length === 0" class="form-error">
            No AI platform is configured on the engine. Add a provider key such as
            OPENAI_API_KEY or PERPLEXITY_API_KEY to the engine environment and restart it.
          </p>
          <Transition name="form-msg">
            <p v-if="acPlatformError && visiblePlatformOptions.length > 0" class="form-error">At least one AI platform is required.</p>
          </Transition>
          <!-- Provider-health warnings: only show for SELECTED platforms in
               unstable/down state, so users can downselect before running. -->
          <Transition name="form-msg">
            <div v-if="acPlatformWarnings.length" class="ac-platform-warnings">
              <TransitionGroup name="form-msg-item" tag="div" class="ac-platform-warnings-list">
                <p
                  v-for="w in acPlatformWarnings"
                  :key="w.platform"
                  :class="['ac-platform-warning', `is-${w.status}`]"
                >
                  {{ w.message }}
                </p>
              </TransitionGroup>
            </div>
          </Transition>
        </div>

        <!-- Frequency -->
        <div class="form-group ac-frequency-group">
          <label>Test frequency</label>
          <div class="ac-frequency-options">
            <button
              type="button"
              :class="['ac-freq-btn', { active: scheduleValue === 0 }]"
              @click="scheduleValue = 0"
            >
              Single run
            </button>
            <button
              type="button"
              :class="['ac-freq-btn', { active: scheduleValue === 1 }]"
              @click="scheduleValue = 1"
            >
              Daily
            </button>
            <button
              type="button"
              :class="['ac-freq-btn', { active: scheduleValue === 2 }]"
              @click="scheduleValue = 2"
            >
              Weekly
            </button>
          </div>
        </div>

        <!-- Tags (optional, max 5) -->
        <div class="form-group">
          <label for="ac-tags">Optional: Tags <span class="label-counter" :class="{ 'limit-shake': tagLimitShake, 'at-limit': formData.tags.length >= 5 }">{{ formData.tags.length }}/5</span></label>
          <div class="tags-input-wrapper">
            <div class="tags-pills">
              <span
                v-for="(tag, idx) in formData.tags"
                :key="idx"
                class="tag-pill"
              >
                {{ tag }}
                <button type="button" class="tag-remove" @click="removeTag(idx)">×</button>
              </span>
              <input
                v-if="formData.tags.length < 5"
                id="ac-tags"
                v-model="tagInput"
                type="text"
                class="tag-input"
                placeholder="Type a tag name and press comma or Enter"
                @keydown.enter.prevent="addTag"
                @keydown.,.prevent="addTag"
              />
            </div>
          </div>
        </div>

        <div class="ac-step-actions">
          <button type="button" class="ac-back-btn" @click="goToAcStep(1)">
            <ChevronLeft :size="16" />
            Back
          </button>
          <button
            type="button"
            class="ac-next-btn"
            :disabled="selectedPlatforms.size === 0"
            @click="generatePromptsAndNext"
          >
            Generate prompts
            <ChevronRight :size="16" />
          </button>
        </div>
      </div>

      <!-- Step 3: AI Prompts (generated/editable) -->
      <div v-if="acStep === 3" class="ac-step-content">
        <div class="ac-step-summary" @click="goToAcStep(1)">
          <span class="ac-summary-label">{{ formData.brandName }}</span>
          <span class="ac-summary-value ac-summary-url">{{ formData.url }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div class="ac-step-summary" @click="goToAcStep(2)">
          <span class="ac-summary-label">Settings:</span>
          <span class="ac-summary-value">{{ acPlatformLabel }}, {{ acFrequencyLabel }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>

        <!-- Prompt generation status or list -->
        <div class="form-group ac-prompts-group">
          <div class="ac-prompts-header">
            <div class="ac-prompts-title-row">
              <label>AI prompts to track</label>
              <span v-if="formData.prompts.length" class="ac-prompt-counter">{{ formData.prompts.length }}/5</span>
            </div>
            <button
              v-if="formData.prompts.length && !isGeneratingPrompts"
              type="button"
              class="ac-regenerate-btn"
              @click="generatePrompts"
            >
              <RefreshCw :size="12" />
              Regenerate
            </button>
          </div>

          <!-- Loading state -->
          <div v-if="isGeneratingPrompts" class="ac-prompts-loading">
            <Loader2 :size="20" class="animate-spin" />
            <span>Generating prompts based on your page...</span>
          </div>

          <!-- Fixed 5-slot prompt list (shown even when blocked so users can add prompts manually) -->
          <div v-if="!isGeneratingPrompts" class="ac-prompts-list">
            <div
              v-for="slotIdx in 5"
              :key="slotIdx"
              :class="['ac-prompt-item', { 'ac-prompt-empty': !promptSlots[slotIdx - 1] }]"
            >
              <span class="ac-prompt-index">{{ slotIdx }}</span>
              <!-- Empty slot -->
              <template v-if="!promptSlots[slotIdx - 1]">
                <template v-if="editingPromptIdx === slotIdx - 1">
                  <input
                    ref="promptInputRefs"
                    v-model="newPromptText"
                    type="text"
                    maxlength="500"
                    class="ac-prompt-input"
                    placeholder="Type your custom prompt..."
                    @keydown.enter.prevent="confirmNewPrompt(slotIdx - 1)"
                    @keydown.escape="cancelNewPrompt"
                    @blur="confirmNewPrompt(slotIdx - 1)"
                  />
                  <div class="ac-prompt-actions">
                    <button type="button" class="ac-prompt-action confirm" @click="confirmNewPrompt(slotIdx - 1)">
                      <Check :size="14" />
                    </button>
                  </div>
                </template>
                <template v-else>
                  <span class="ac-prompt-placeholder" @click="startNewPrompt(slotIdx - 1)">
                    <Plus :size="12" />
                    Add prompt
                  </span>
                </template>
              </template>
              <!-- Filled slot -->
              <template v-else>
                <template v-if="editingPromptIdx === slotIdx - 1">
                  <input
                    ref="promptInputRefs"
                    v-model="promptSlots[slotIdx - 1]"
                    type="text"
                    maxlength="500"
                    class="ac-prompt-input"
                    @keydown.enter.prevent="confirmPrompt(slotIdx - 1)"
                    @keydown.escape="confirmPrompt(slotIdx - 1)"
                    @blur="confirmPrompt(slotIdx - 1)"
                  />
                  <div class="ac-prompt-actions">
                    <button type="button" class="ac-prompt-action confirm" @click="confirmPrompt(slotIdx - 1)">
                      <Check :size="14" />
                    </button>
                  </div>
                </template>
                <template v-else>
                  <span class="ac-prompt-text" @click="startEditPrompt(slotIdx - 1)">{{ promptSlots[slotIdx - 1] }}</span>
                  <div class="ac-prompt-actions">
                    <button type="button" class="ac-prompt-action" @click="startEditPrompt(slotIdx - 1)">
                      <Pencil :size="12" />
                    </button>
                    <button type="button" class="ac-prompt-action" @click="removePrompt(slotIdx - 1)">
                      <X :size="14" />
                    </button>
                  </div>
                </template>
              </template>
            </div>
          </div>

          <!-- Page blocked warning -->
          <Transition name="form-msg">
            <div v-if="pageBlocked && shouldShowPromptWarning" class="ac-blocked-warning">
              <AlertTriangle :size="16" class="ac-blocked-icon" />
              <div class="ac-blocked-content">
                <p class="ac-blocked-title">Page access blocked (HTTP {{ pageBlockedStatus }})</p>
                <p class="ac-blocked-text">
                  The website blocked Sleepwalker from extracting content.
                  You can still run AI Visibility tests by adding prompts manually below, or
                  allow requests from your Sleepwalker engine in the site's firewall or bot
                  protection settings to enable automatic prompt generation.
                </p>
              </div>
            </div>
          </Transition>

          <!-- Automatic prompt generation warning -->
          <Transition name="form-msg">
            <div v-if="promptGenerationIssue && !pageBlocked && shouldShowPromptWarning" class="ac-blocked-warning">
              <AlertTriangle :size="16" class="ac-blocked-icon" />
              <div class="ac-blocked-content">
                <p class="ac-blocked-title">{{ promptIssueTitle }}</p>
                <p class="ac-blocked-text">{{ promptIssueMessage }}</p>
              </div>
            </div>
          </Transition>
          <p v-if="!pageBlocked && !promptGenerationIssue" class="ac-prompts-hint">These are questions people might ask AI about your topic. Edit or add your own.</p>
        </div>

        <Transition name="form-msg">
          <div v-if="error" class="error mt-3">{{ error }}</div>
        </Transition>

        <div class="ac-step-actions">
          <button type="button" class="ac-back-btn" @click="goToAcStep(2)">
            <ChevronLeft :size="16" />
            Back
          </button>
          <button
            type="button"
            class="ac-next-btn"
            :disabled="isGeneratingPrompts || formData.prompts.length === 0"
            @click="nextAcStep"
          >
            Next
            <ChevronRight :size="16" />
          </button>
        </div>
      </div>

      <!-- Step 4: Review & Submit -->
      <div v-if="acStep === 4" class="ac-step-content">
        <p class="ac-review-header">Ready to start tracking</p>
        <div class="ac-step-summary" @click="goToAcStep(1)">
          <span class="ac-summary-label">{{ formData.brandName }}</span>
          <span class="ac-summary-value ac-summary-url">{{ formData.url }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div class="ac-step-summary" @click="goToAcStep(1)">
          <span class="ac-summary-label">Market:</span>
          <span class="ac-summary-value">{{ marketContextLabel }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div class="ac-step-summary" @click="goToAcStep(2)">
          <span class="ac-summary-label">Platforms:</span>
          <span class="ac-summary-value">{{ acPlatformLabel }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div class="ac-step-summary" @click="goToAcStep(2)">
          <span class="ac-summary-label">Frequency:</span>
          <span class="ac-summary-value">{{ acFrequencyLabel }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div v-if="formData.competitors.length" class="ac-step-summary" @click="goToAcStep(2)">
          <span class="ac-summary-label">Competitors:</span>
          <span class="ac-summary-value">{{ formData.competitors.join(', ') }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div v-if="formData.tags.length" class="ac-step-summary" @click="goToAcStep(2)">
          <span class="ac-summary-label">Tags:</span>
          <span class="ac-summary-value">{{ formData.tags.join(', ') }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>
        <div class="ac-step-summary" @click="goToAcStep(3)">
          <span class="ac-summary-label">Prompts:</span>
          <span class="ac-summary-value">{{ promptSummary }}</span>
          <Pencil :size="12" class="ac-summary-edit" />
        </div>

        <Transition name="form-msg">
          <div v-if="error" class="error mt-4">{{ error }}</div>
        </Transition>

        <div class="ac-step-actions ac-final-actions">
          <button type="button" class="ac-back-btn" @click="goToAcStep(3)">
            <ChevronLeft :size="16" />
            Back
          </button>
          <button
            type="button"
            class="ac-submit-btn"
            @click="handleSubmit"
          >
            Track AI Visibility
          </button>
        </div>
      </div>
    </template>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted } from 'vue'
import { CI_ALERT_BANDS } from '@/lib/ciBands'
import { type TestTemplate } from '@/lib/testTemplates'
import { getAccessToken } from '@/lib/supabase'
import { getEngineApiBase } from '@/lib/engineApi'
import {
  availablePlatformIds,
  reconcilePlatformSelection,
  VISIBILITY_PLATFORMS,
  type VisibilityPlatformId,
} from '@/lib/visibilityPlatforms'
import { configuredVisibilityPlatforms, loadVisibilityPlatforms } from '@/composables/useVisibilityPlatforms'
import {
  Loader2,
  Pencil,
  Check,
  Plus,
  ChevronLeft,
  ChevronRight,
  RefreshCw,
  X,
  AlertTriangle,
} from 'lucide-vue-next'

import MarketSelector from '@/components/ui/MarketSelector.vue'
import { detectLocaleFromUrl } from '@/lib/localeDetection'
import { COUNTRY_OPTIONS, LANGUAGE_OPTIONS } from '@/lib/marketOptions'
import { getDomainFromUrl } from '@/lib/url'
import type { ITest } from '@/types/test/ITest'
import { useProviderHealth, type ProviderId } from '@/composables/useProviderHealth'

interface FormData {
  testName: string
  rule: string
  url: string
  extractionMode: 'ssr' | 'csr' | 'headers' | 'full'
  scheduleMode: 'manual' | 'daily' | 'weekly'
  testType: 'content_intelligence' | 'ai_citations'
  alertThreshold: number | null
  brandName: string
  prompts: string[]
  /** CSV of platform ids the user selected (e.g. `'perplexity,grok'`).
   *  Empty string is allowed in transient state but blocked at submit. */
  aiPlatforms: string
  competitors: string[]
  tags: string[]
  language: string
  country: string
}

const alertBands = CI_ALERT_BANDS

const emit = defineEmits<{
  submit: [data: FormData]
  'show-help': [type: 'ci']
}>()

const props = defineProps<{
  newTest: {
    url: string
    testType?: 'content_intelligence' | 'ai_citations'
  }
  /**
   * The current user's tests, RLS-scoped. Used to auto-populate competitors
   * and tags for a domain based on the user's most recent test for that domain.
   * Replaces the former localStorage-backed, user-agnostic persistence.
   */
  tests: ITest[]
}>()

// Find the user's most recent test for a given URL's domain and return its
// competitors and tags. Used to pre-fill form fields when a user opens the
// form for a domain they've previously tested. Returns empty arrays when no
// match is found (first-time domain, or no prior tests loaded).
function findDomainDefaults(url: string): { competitors: string[]; tags: string[] } {
  const domain = getDomainFromUrl(url)
  if (!domain) return { competitors: [], tags: [] }
  // props.tests is already sorted created_at DESC in App.vue, so the first
  // match is the most recent.
  const latest = props.tests.find(t => getDomainFromUrl(t.url) === domain)
  return {
    competitors: Array.isArray(latest?.competitors) ? [...latest.competitors] : [],
    tags: Array.isArray(latest?.tags) ? [...latest.tags] : [],
  }
}

const formData = ref<FormData>({
  testName: '',
  rule: '',
  url: props.newTest.url,
  extractionMode: 'ssr',
  scheduleMode: 'manual',
  testType: props.newTest.testType || 'content_intelligence',
  alertThreshold: null,
  brandName: '',
  prompts: [],
  // New tests default to Perplexity only, or the first platform the engine offers.
  aiPlatforms: reconcilePlatformSelection('perplexity', configuredVisibilityPlatforms.value),
  competitors: [],
  tags: [],
  language: 'en',
  country: 'US',
})

// Pre-fill competitors and tags on mount if form opens with a URL already set.
// Data is sourced from the user's own prior tests (RLS-protected), replacing
// the previous localStorage-based persistence that leaked across accounts.
onMounted(() => {
  void loadVisibilityPlatforms()
  const url = formData.value.url.trim()
  if (!url) return
  const defaults = findDomainDefaults(url)
  if (formData.value.testType === 'ai_citations' && formData.value.competitors.length === 0) {
    formData.value.competitors = defaults.competitors
  }
  if (formData.value.tags.length === 0) {
    formData.value.tags = defaults.tags
  }
})

// Watch for testType changes from parent (when user clicks nav buttons).
// When switching to AC and we have a URL but no competitors yet, pre-fill
// from the user's prior tests for this domain.
watch(() => props.newTest.testType, (newType) => {
  if (!newType) return
  formData.value.testType = newType
  if (newType === 'ai_citations' && formData.value.url.trim() && formData.value.competitors.length === 0) {
    const defaults = findDomainDefaults(formData.value.url.trim())
    formData.value.competitors = defaults.competitors
  }
})

// Track the last URL domain to detect meaningful URL changes
// (not just protocol/path changes, but actual site changes)
const lastUrlDomain = ref<string | null>(null)

// Auto-detect locale from URL when URL changes
// Only applies to URLs with clear locale patterns; falls back to en-US
const hasManuallySelectedLocale = ref(false)

watch(() => formData.value.url, (newUrl) => {
  const newDomain = getDomainFromUrl(newUrl)
  const domainChanged = newDomain && newDomain !== lastUrlDomain.value

  // If domain changed, reset manual selections and auto-fill everything
  if (domainChanged) {
    lastUrlDomain.value = newDomain
    hasManuallySelectedLocale.value = false

    // Auto-fill brand name from new URL
    formData.value.brandName = extractBrandFromUrl(newUrl)

    // Clear test name so it gets regenerated at submit
    formData.value.testName = ''

    // Clear prompts since they're for the old URL
    formData.value.prompts = []
    lastPromptGenParams.value = null

    // Clear competitors and tags unconditionally; they're per-domain and
    // carrying them over caused cross-domain poisoning. Repopulate from the
    // user's most recent test for the new domain (if any).
    const defaults = findDomainDefaults(newUrl)
    formData.value.competitors = defaults.competitors
    formData.value.tags = defaults.tags

    // Always reset locale on domain change (even if low confidence = fallback to en/US)
    const detected = detectLocaleFromUrl(newUrl)
    formData.value.language = detected.language
    formData.value.country = detected.country
  } else if (!hasManuallySelectedLocale.value) {
    // For same domain, only auto-detect if user hasn't manually selected
    // and only if we have high/medium confidence (e.g., path change to /nl/)
    const detected = detectLocaleFromUrl(newUrl)
    if (detected.confidence !== 'low') {
      formData.value.language = detected.language
      formData.value.country = detected.country
    }
  }
})

// Mark manual selection when user changes language or country
watch(() => formData.value.language, () => {
  hasManuallySelectedLocale.value = true
})
watch(() => formData.value.country, () => {
  hasManuallySelectedLocale.value = true
})

const error = ref('')
const urlHighlighted = ref(false)
const isGeneratingPrompts = ref(false)
const editingPromptIdx = ref<number | null>(null)
const promptInputRefs = ref<HTMLInputElement[]>([])

// Page blocked state - shown when website blocks Sleepwalker crawler
const pageBlocked = ref(false)
const pageBlockedStatus = ref<number | null>(null)
const promptGenerationIssue = ref(false)
const promptIssueTitle = ref('Prompts couldn’t be generated automatically')
const promptIssueMessage = ref('Sleepwalker couldn’t extract enough content to generate prompts automatically. You can still add your own prompts below and continue.')

// Track params used for last successful prompt generation to avoid redundant API calls
const lastPromptGenParams = ref<{ url: string; language: string; country: string } | null>(null)
// Monotonic sequence counter for generatePrompts(). Used to discard results
// from superseded in-flight calls (e.g. user returns to Step 1, changes URL,
// and re-triggers generation while the previous request is still pending).
let promptGenSeq = 0
const newPromptText = ref('') // For adding new prompts in empty slots
const competitorInput = ref('')
// Blink animation triggers for max-limit exceeded
const competitorLimitShake = ref(false)
const tagLimitShake = ref(false)

// Fixed 5-slot prompt array (always 5 items, empty strings for empty slots)
// This is a reactive array that directly represents the 5 slots
const promptSlots = ref<string[]>(['', '', '', '', ''])
const hasStartedManualPrompt = computed(() => {
  return Boolean(promptSlots.value.some(prompt => prompt.trim()) || newPromptText.value.trim())
})
const shouldShowPromptWarning = computed(() => !isGeneratingPrompts.value && !hasStartedManualPrompt.value)

// Keep formData.prompts in sync with non-empty slots (for submission)
watch(promptSlots, (slots) => {
  formData.value.prompts = slots.filter(p => p.trim())
}, { deep: true })

// When formData.prompts changes externally (e.g., from generatePrompts), update slots
watch(() => formData.value.prompts, (prompts) => {
  // Only update if slots don't match (avoid infinite loop)
  const currentFilled = promptSlots.value.filter(p => p.trim())
  if (JSON.stringify(currentFilled) !== JSON.stringify(prompts)) {
    // Fill slots from left to right
    const newSlots = ['', '', '', '', '']
    prompts.slice(0, 5).forEach((p, i) => {
      newSlots[i] = p
    })
    promptSlots.value = newSlots
  }
}, { deep: true })

// Prompt summary for display: "First prompt and X others"
const promptSummary = computed(() => {
  const filled = promptSlots.value.filter(p => p.trim())
  if (filled.length === 0) return 'No prompts'
  const first = (filled[0]?.length ?? 0) > 40 ? filled[0]?.slice(0, 40) + '...' : (filled[0] ?? '')
  if (filled.length === 1) return `"${first}"`
  const others = filled.length - 1
  return `"${first}" and ${others} other${others > 1 ? 's' : ''}`
})

// CI Step Wizard State
const ciStep = ref(1)
const ciUrlError = ref('')

// CI step navigation
function goToStep(step: number) {
  ciStep.value = step
  ciUrlError.value = ''
}

// Same regex used in handleSubmit - accepts URLs with or without protocol
const urlRegex = /[-a-zA-Z0-9@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,6}\b([-a-zA-Z0-9()@:%_\+.~#?&//=]*)/gi

function nextStep() {
  if (ciStep.value === 1) {
    // Validate URL before proceeding (same logic as AC)
    const url = formData.value.url.trim()
    if (!url) {
      ciUrlError.value = 'Please enter a URL'
      return
    }
    if (!url.match(urlRegex)) {
      ciUrlError.value = 'Please enter a valid URL'
      return
    }
    ciUrlError.value = ''
    ciStep.value = 2
  } else if (ciStep.value === 2) {
    ciStep.value = 3
  }
}

// Schedule label for summary display
const scheduleLabel = computed(() => {
  if (scheduleValue.value === 0) return 'Single run'
  if (scheduleValue.value === 1) return 'Daily'
  return 'Weekly'
})

// AC Step Wizard State
const acStep = ref(1)
const acUrlError = ref('')
const acBrandError = ref('')
const acUrlInput = ref<HTMLInputElement | null>(null)
const acBrandInput = ref<HTMLInputElement | null>(null)

// AC platform options shown in the wizard chip row. Order is the canonical
// presentation order across the app (CreateForm chips, then App.vue tabs).
const AC_PLATFORM_OPTIONS: ReadonlyArray<{ id: VisibilityPlatformId; label: string }> = VISIBILITY_PLATFORMS

// Only platforms the engine has a provider key for. While the engine's model
// catalog is unknown (not loaded yet, or the request failed), all are shown.
const visiblePlatformOptions = computed(() => {
  const available = availablePlatformIds(configuredVisibilityPlatforms.value)
  return AC_PLATFORM_OPTIONS.filter(option => available.includes(option.id))
})

const acIntroText = computed(() => {
  const labels = visiblePlatformOptions.value.map(option => option.label)
  if (labels.length === 0) return 'Sleepwalker tests your page with up to 5 prompts across the AI platforms configured on the engine.'
  const list = labels.length > 1 ? `${labels.slice(0, -1).join(', ')} and ${labels[labels.length - 1]}` : labels[0]
  return `Sleepwalker tests your page with up to 5 prompts across ${list}.`
})

// When the catalog arrives, drop platforms the engine cannot query from the
// current selection so a new test never asks for an unconfigured platform.
watch(configuredVisibilityPlatforms, (configured) => {
  if (configured === null) return
  formData.value.aiPlatforms = reconcilePlatformSelection(formData.value.aiPlatforms || '', configured)
  acPlatformError.value = false
})

// Per-platform display labels reused by the summary text.
const AC_PLATFORM_LABELS: Record<string, string> = {
  perplexity: 'Perplexity',
  openai: 'ChatGPT',
  grok: 'Grok',
  gemini: 'Gemini',
}

// Inline platform-required error for Step 2; cleared on selection change.
const acPlatformError = ref(false)

// Parse the CSV `aiPlatforms` field into a Set for chip-state lookups.
// Legacy `'all'` expands to the historical pair (perplexity + openai) so users
// editing an old test see exactly which platforms it was running.
const selectedPlatforms = computed<Set<string>>(() => {
  const raw = formData.value.aiPlatforms?.trim() || ''
  if (!raw) return new Set()
  if (raw === 'all') return new Set(['perplexity', 'openai'])
  return new Set(raw.split(',').map(s => s.trim()).filter(Boolean))
})

// Provider-health composable: surfaces inline warnings beneath the platform
// multi-select for any selected platform that is currently degraded.
const acProviderHealth = useProviderHealth()
const acPlatformWarnings = computed(() => {
  const out: { platform: ProviderId; status: 'unstable' | 'down'; message: string }[] = []
  for (const id of AC_PLATFORM_OPTIONS.map(p => p.id)) {
    if (!selectedPlatforms.value.has(id)) continue
    const status = acProviderHealth.getStatus(id).status
    if (status !== 'unstable' && status !== 'down') continue
    const msg = acProviderHealth.getMessage(id)
    if (msg) out.push({ platform: id, status, message: msg })
  }
  return out
})

// Toggle a platform in/out of the CSV. Order is preserved per AC_PLATFORM_OPTIONS
// so the stored string is stable regardless of click order.
function togglePlatform(id: VisibilityPlatformId) {
  const current = new Set(selectedPlatforms.value)
  if (current.has(id)) current.delete(id)
  else current.add(id)
  formData.value.aiPlatforms = AC_PLATFORM_OPTIONS
    .map(p => p.id)
    .filter(pid => current.has(pid))
    .join(',')
  // Surface inline error the moment the user un-checks the last platform,
  // so the disabled "Generate prompts" button has explanatory context.
  acPlatformError.value = current.size === 0
}

// AC platform label for summary display (handles single, CSV, and legacy 'all').
const acPlatformLabel = computed(() => {
  const raw = formData.value.aiPlatforms?.trim() || ''
  if (!raw) return 'None'
  if (raw === 'all') return 'All platforms'
  const ids = raw.split(',').map(s => s.trim()).filter(Boolean)
  if (ids.length === AC_PLATFORM_OPTIONS.length) return 'All platforms'
  return ids.map(id => AC_PLATFORM_LABELS[id] || id).join(', ')
})

// AC frequency label for summary display
const acFrequencyLabel = computed(() => {
  if (scheduleValue.value === 0) return 'Single run'
  if (scheduleValue.value === 1) return 'Daily'
  return 'Weekly'
})

// Market Context label for summary display
const marketContextLabel = computed(() => {
  const lang = LANGUAGE_OPTIONS.find(l => l.code === formData.value.language)?.name || formData.value.language
  const ctry = COUNTRY_OPTIONS.find(c => c.code === formData.value.country)?.name || formData.value.country
  return `${lang} / ${ctry}`
})

// AC step navigation
function goToAcStep(step: number) {
  acStep.value = step
  acUrlError.value = ''
  acBrandError.value = ''
  // Auto-focus the relevant input
  nextTick(() => {
    if (step === 1 && acUrlInput.value) acUrlInput.value.focus()
    if (step === 2 && acBrandInput.value) acBrandInput.value.focus()
  })
}

// Common subdomain prefixes that should be skipped when extracting brand name
const SUBDOMAIN_PREFIXES = new Set([
  'www', 'eu', 'us', 'uk', 'de', 'fr', 'nl', 'es', 'it', 'jp', 'cn', 'au', 'ca',
  'shop', 'store', 'buy', 'app', 'api', 'dev', 'staging', 'test', 'beta', 'alpha',
  'm', 'mobile', 'web', 'portal', 'my', 'account', 'dashboard', 'admin',
  'en', 'es', 'de', 'fr', 'nl', 'it', 'pt', 'ru', 'ja', 'zh', 'ko',
])

// Extract brand name from URL domain, skipping common subdomain prefixes
function extractBrandFromUrl(url: string): string {
  const hostname = getDomainFromUrl(url)
  if (!hostname) return ''

  const parts = hostname.split('.')
  // Find the first part that isn't a common subdomain prefix
  // For "eu.acmeoutdoor.example" skip "eu" and use "acmeoutdoor"
  // For "www.example.com" skip "www" and use "example"
  for (const part of parts) {
    if (part && !SUBDOMAIN_PREFIXES.has(part.toLowerCase())) {
      return part.charAt(0).toUpperCase() + part.slice(1).toLowerCase()
    }
  }
  // Fallback to first part if all are prefixes (unlikely)
  const fallback = parts[0] || ''
  return fallback ? fallback.charAt(0).toUpperCase() + fallback.slice(1).toLowerCase() : ''
}

function nextAcStep() {
  if (acStep.value === 1) {
    // Step 1: Page & Market → Step 2: Settings
    // Validate URL
    const url = formData.value.url.trim()
    if (!url) {
      acUrlError.value = 'Please enter a URL'
      return
    }
    if (!url.match(urlRegex)) {
      acUrlError.value = 'Please enter a valid URL'
      return
    }
    acUrlError.value = ''
    // Validate brand name
    if (!formData.value.brandName.trim()) {
      acBrandError.value = 'Please enter a brand name'
      return
    }
    acBrandError.value = ''

    // Go to Step 2 (Settings)
    acStep.value = 2

    // Only generate prompts if URL or market context changed since last generation
    const paramsChanged = !lastPromptGenParams.value ||
      lastPromptGenParams.value.url !== url ||
      lastPromptGenParams.value.language !== formData.value.language ||
      lastPromptGenParams.value.country !== formData.value.country

    if (paramsChanged) {
      // Fire and forget - runs in background while user fills Step 2.
      // If an earlier generation is still in flight (e.g. user jumped back to
      // Step 1 and changed URL before the first request resolved), the
      // sequence counter inside generatePrompts() guarantees the stale
      // response is discarded rather than overwriting the new state.
      generatePrompts()
    }
  } else if (acStep.value === 3) {
    // Step 3: Prompts → Step 4: Review
    // Competitors are persisted via the test row itself at submit time; no
    // separate client-side cache needed.
    acStep.value = 4
  }
}

// Focus brand input when Enter is pressed on URL
function focusBrandInput() {
  autoFillBrand()
  nextTick(() => acBrandInput.value?.focus())
}

// Auto-fill brand and competitors from URL domain
function autoFillBrand() {
  const url = formData.value.url.trim()
  if (!url) return

  if (!formData.value.brandName.trim()) {
    formData.value.brandName = extractBrandFromUrl(url)
  }
}

// URL validation for progressive disclosure (kept for AC flow)
const isUrlValid = computed(() => {
  const url = formData.value.url.trim()
  if (!url) return false
  try {
    const parsed = new URL(url)
    return parsed.protocol === 'http:' || parsed.protocol === 'https:'
  } catch {
    return false
  }
})

// Legacy validateUrl - kept for AC flow
const urlError = ref('')
function validateUrl() {
  const url = formData.value.url.trim()
  if (!url) {
    urlError.value = ''
    return
  }
  try {
    const parsed = new URL(url)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      urlError.value = 'URL must start with http:// or https://'
    } else {
      urlError.value = ''
    }
  } catch {
    urlError.value = 'Please enter a valid URL'
  }
}

// Check if a path segment is a locale code (e.g., "en", "nl-nl", "en-us")
function isLocaleSegment(segment: string): boolean {
  const lower = segment.toLowerCase()
  // 2-letter language code: en, de, fr, nl, etc.
  if (/^[a-z]{2}$/.test(lower)) return true
  // Language-country: en-us, nl-nl, fr-ca, etc.
  if (/^[a-z]{2}-[a-z]{2}$/.test(lower)) return true
  return false
}

// Check if a segment is purely numeric (article IDs, etc.)
function isNumericSegment(segment: string): boolean {
  return /^\d+$/.test(segment.replace(/\.[^.]+$/, '')) // strip extension first
}

// Extract meaningful page segment from URL (filters locale/numeric segments)
function extractPageSegment(url: string): string {
  try {
    let normalizedUrl = url.trim()
    if (!normalizedUrl.startsWith('http://') && !normalizedUrl.startsWith('https://')) {
      normalizedUrl = 'https://' + normalizedUrl
    }

    const parsed = new URL(normalizedUrl)
    const path = parsed.pathname

    // Get all segments, filter out locale and numeric ones
    const segments = path.split('/').filter(s => s.length > 0)
    const meaningfulSegments = segments.filter(s => !isLocaleSegment(s) && !isNumericSegment(s))

    // If no meaningful segments, it's a homepage
    if (meaningfulSegments.length === 0) {
      return 'Homepage'
    }

    // Take last meaningful segment
    const lastSegment = meaningfulSegments[meaningfulSegments.length - 1] || ''

    // Clean up: remove file extensions, replace hyphens/underscores with spaces, title case
    const cleaned = lastSegment
      .replace(/\.[^.]+$/, '') // remove file extension
      .replace(/[-_]/g, ' ')   // replace hyphens/underscores with spaces
      .replace(/\s+/g, ' ')    // normalize whitespace
      .trim()

    // Title case
    return cleaned
      .split(' ')
      .map(word => word.charAt(0).toUpperCase() + word.slice(1).toLowerCase())
      .join(' ') || 'Homepage'
  } catch {
    return 'Homepage'
  }
}

// Auto-generate test name from URL: "{Page}" (max 40 chars)
// Used by both CI and AC for consistent, predictable naming
function generateTestName(url: string, maxLength = 40): string {
  const page = extractPageSegment(url)
  return page.length > maxLength ? page.slice(0, maxLength - 1) + '…' : page
}

// Apply a test template to the form
function applyTemplate(template: TestTemplate) {
  formData.value.testName = template.name
  formData.value.testType = template.testType

  // CI-specific fields
  if (template.alertThreshold !== undefined) formData.value.alertThreshold = template.alertThreshold

  // Schedule (both TM and CI)
  if (template.schedule) formData.value.scheduleMode = template.schedule

  // Highlight URL field if empty
  if (!formData.value.url.trim()) {
    urlHighlighted.value = true
    nextTick(() => {
      const urlInput = document.getElementById('url')
      urlInput?.focus()
    })
  }
}

// Clear URL highlight when user starts typing
watch(() => formData.value.url, () => {
  if (urlHighlighted.value && formData.value.url.trim()) {
    urlHighlighted.value = false
  }

  // Competitor pre-fill on URL change is handled in the domain-change branch
  // of the URL watcher above (via findDomainDefaults). No separate load here.
})

const scheduleValue = computed({
  get: () => {
    if (formData.value.scheduleMode === 'manual') return 0
    if (formData.value.scheduleMode === 'daily') return 1
    return 2
  },
  set: (val: number) => {
    if (val === 0) formData.value.scheduleMode = 'manual'
    else if (val === 1) formData.value.scheduleMode = 'daily'
    else formData.value.scheduleMode = 'weekly'
  }
})

const updateSchedule = (val: number) => {
  scheduleValue.value = val
}

const selectedAlertBand = computed(
  () => alertBands.find((band) => band.lowerBound === formData.value.alertThreshold)?.label ?? null
)

watch(() => props.newTest.url, (newUrl) => {
  formData.value.url = newUrl
})

async function handleSubmit() {
  const expression = /[-a-zA-Z0-9@:%._\+~#=]{1,256}\.[a-zA-Z0-9()]{1,6}\b([-a-zA-Z0-9()@:%_\+.~#?&//=]*)/gi;
  const regex = new RegExp(expression);

  const isAC = formData.value.testType === 'ai_citations'
  const isCI = formData.value.testType === 'content_intelligence'

  // URL is required for all types
  if (!formData.value.url.trim()) {
    error.value = 'Please enter a URL'
    return
  }
  if(!formData.value.url.match(regex)) {
    error.value = 'Please enter a valid URL'
    return
  }

  // AC-specific validation
  if (isAC) {
    if (!formData.value.brandName.trim()) {
      error.value = 'Please enter a brand name for AI visibility tracking'
      return
    }
    // Auto-generate prompts if not already generated
    if (formData.value.prompts.length === 0) {
      await generatePrompts()
      // If prompt generation failed, stop submission
      if (formData.value.prompts.length === 0) {
	        error.value = error.value || 'Add at least one prompt to continue.'
        return
      }
    }
    // Auto-generate test name from URL path segment (max 40 chars)
    if (!formData.value.testName.trim()) {
      formData.value.testName = generateTestName(formData.value.url)
    }
    // Competitors are persisted on the test row itself; nothing to cache here.
  }

  // CI: Auto-generate test name from URL path segment (max 40 chars)
  if (isCI && !formData.value.testName.trim()) {
    formData.value.testName = generateTestName(formData.value.url.trim())
  }

  error.value = ''
  emit('submit', { ...formData.value })
}

// --- AC helpers ---

async function generatePrompts() {
  if (!formData.value.url.trim() || !formData.value.brandName.trim()) return
  const mySeq = ++promptGenSeq
  isGeneratingPrompts.value = true
  error.value = ''
  pageBlocked.value = false
  pageBlockedStatus.value = null
  promptGenerationIssue.value = false
  promptIssueTitle.value = 'Prompts couldn’t be generated automatically'
  promptIssueMessage.value = 'Sleepwalker couldn’t extract enough content to generate prompts automatically. You can still add your own prompts below and continue.'

  const currentUrl = formData.value.url.trim()
  const currentLanguage = formData.value.language
  const currentCountry = formData.value.country

  try {
    const ENGINE_URL = getEngineApiBase()
    if (!ENGINE_URL) {
      throw new Error('The engine API URL is not configured (VITE_ENGINE_API_URL).')
    }
    const headers: Record<string, string> = { 'Content-Type': 'application/json' }
    const token = getAccessToken()
    if (!token) {
      throw new Error('Please log in to generate prompts.')
    }
    headers['Authorization'] = `Bearer ${token}`

    const resp = await fetch(`${ENGINE_URL}/v1/ac/generate-prompts`, {
      method: 'POST',
      headers,
      body: JSON.stringify({
        url: currentUrl,
        brand_name: formData.value.brandName.trim(),
        language: currentLanguage,
        country: currentCountry,
      }),
    })
    if (!resp.ok) throw new Error(`Failed to generate prompts (${resp.status})`)
    const data = await resp.json()

    // Superseded by a newer call (e.g. user changed URL mid-flight).
    // Drop this result on the floor; the newer call owns the final state.
    if (mySeq !== promptGenSeq) return

    // Check if page was blocked by bot protection
    if (data.blocked) {
      pageBlocked.value = true
      pageBlockedStatus.value = data.blocked_status || null
      promptGenerationIssue.value = false
      formData.value.prompts = []  // Clear any existing prompts
      // Don't track as successful generation so user can retry after whitelisting
      return
    }

    if (data.prompt_generation_issue) {
      promptGenerationIssue.value = true
      promptIssueTitle.value = data.issue_title || 'Prompts couldn’t be generated automatically'
      promptIssueMessage.value = data.issue_message || 'Sleepwalker couldn’t extract enough content to generate prompts automatically. You can still add your own prompts below and continue.'
      formData.value.prompts = []
      return
    }

    formData.value.prompts = data.prompts || []
    pageBlocked.value = false
    pageBlockedStatus.value = null
    promptGenerationIssue.value = false

    // Track params used for this successful generation
    lastPromptGenParams.value = {
      url: currentUrl,
      language: currentLanguage,
      country: currentCountry,
    }
  } catch (err: any) {
    // Swallow errors from superseded calls so stale failures don't surface
    // after the user has already moved on with a new URL.
    if (mySeq !== promptGenSeq) return
    console.error('Prompt generation failed:', err)
    error.value = err.message || 'Failed to generate prompts'
  } finally {
    // Only the latest call controls the loading flag; otherwise a stale
    // completion would prematurely hide the spinner while the live request
    // is still pending.
    if (mySeq === promptGenSeq) isGeneratingPrompts.value = false
  }
}

// Move to Step 3 (AC flow) - prompts should already be generating from Step 1
function generatePromptsAndNext() {
  // Block transition if user un-checked every platform chip; surface inline error.
  if (selectedPlatforms.value.size === 0) {
    acPlatformError.value = true
    return
  }
  acPlatformError.value = false
  acStep.value = 3  // Move to prompts step - will show loading state if still generating
  // Only trigger generation if nothing is loading and no prompts exist yet
  // (handles edge case where background generation somehow failed silently)
  if (!isGeneratingPrompts.value && formData.value.prompts.length === 0) {
    generatePrompts()
  }
}

function startEditPrompt(idx: number) {
  editingPromptIdx.value = idx
  nextTick(() => {
    const inputs = promptInputRefs.value
    if (inputs && inputs[0]) {
      inputs[0].focus()
      inputs[0].select()
    }
  })
}

function confirmPrompt(idx: number) {
  // Just close edit mode - the v-model already updated promptSlots
  // The watcher will sync to formData.prompts
  editingPromptIdx.value = null
}

function removePrompt(idx: number) {
  // Clear this slot (set to empty string)
  promptSlots.value[idx] = ''
  editingPromptIdx.value = null
}

// For empty slots - start adding a new prompt
function startNewPrompt(idx: number) {
  newPromptText.value = ''
  editingPromptIdx.value = idx
  nextTick(() => {
    const inputs = promptInputRefs.value
    if (inputs && inputs[0]) inputs[0].focus()
  })
}

function confirmNewPrompt(idx: number) {
  if (newPromptText.value.trim()) {
    // Set the prompt in this slot
    promptSlots.value[idx] = newPromptText.value.trim()
  }
  newPromptText.value = ''
  editingPromptIdx.value = null
}

function cancelNewPrompt() {
  newPromptText.value = ''
  editingPromptIdx.value = null
}

// --- Competitor helpers ---
function addCompetitor() {
  const val = competitorInput.value.trim().replace(/,/g, '')
  if (val && !formData.value.competitors.includes(val)) {
    if (formData.value.competitors.length < 10) {
      formData.value.competitors.push(val)
    } else {
      // Trigger red blink on counter
      competitorLimitShake.value = true
      setTimeout(() => { competitorLimitShake.value = false }, 500)
    }
  }
  competitorInput.value = ''
}

function removeCompetitor(idx: number) {
  formData.value.competitors.splice(idx, 1)
}

// --- Tag helpers (max 5, lowercase) ---
const tagInput = ref('')

function addTag() {
  const val = tagInput.value.trim().toLowerCase().replace(/,/g, '')
  if (val && !formData.value.tags.includes(val)) {
    if (formData.value.tags.length < 5) {
      formData.value.tags.push(val)
    } else {
      // Trigger red blink on counter
      tagLimitShake.value = true
      setTimeout(() => { tagLimitShake.value = false }, 500)
    }
  }
  tagInput.value = ''
}

function removeTag(idx: number) {
  formData.value.tags.splice(idx, 1)
}

function reset() {
  formData.value = {
    testName: '',
    rule: '',
    url: '',
    extractionMode: 'ssr',
    scheduleMode: 'manual',
    testType: 'content_intelligence',
    alertThreshold: null,
    brandName: '',
    prompts: [],
    aiPlatforms: reconcilePlatformSelection('perplexity', configuredVisibilityPlatforms.value),
    competitors: [],
    tags: [],
    language: 'en',
    country: 'US',
  }
  error.value = ''
  isGeneratingPrompts.value = false
  editingPromptIdx.value = null
  newPromptText.value = ''
  promptSlots.value = ['', '', '', '', '']
  lastPromptGenParams.value = null  // Reset so next generation will trigger
  lastUrlDomain.value = null  // Reset so URL change detection works fresh
  hasManuallySelectedLocale.value = false  // Reset manual locale flag
  competitorInput.value = ''
  pageBlocked.value = false  // Reset blocked state
  pageBlockedStatus.value = null
  promptGenerationIssue.value = false
  promptIssueTitle.value = 'Prompts couldn’t be generated automatically'
  promptIssueMessage.value = 'Sleepwalker couldn’t extract enough content to generate prompts automatically. You can still add your own prompts below and continue.'
  // Reset CI wizard state
  ciStep.value = 1
  ciUrlError.value = ''
  // Reset AC wizard state
  acStep.value = 1
  acUrlError.value = ''
  acBrandError.value = ''
  // Reset locale auto-detection
  hasManuallySelectedLocale.value = false
}

// Apply AC preset from CI "Track in AC" button
function applyACPreset(preset: { url: string; prompts: string[] }) {
  formData.value.testType = 'ai_citations'
  formData.value.url = preset.url
  formData.value.prompts = preset.prompts?.slice(0, 5) || []

  // Auto-fill brand from URL
  formData.value.brandName = extractBrandFromUrl(preset.url)

  // Pre-fill competitors and tags from the user's most recent test for this
  // domain (if any). Sourced from RLS-protected DB rows, not localStorage.
  if (formData.value.competitors.length === 0 || formData.value.tags.length === 0) {
    const defaults = findDomainDefaults(preset.url)
    if (formData.value.competitors.length === 0) {
      formData.value.competitors = defaults.competitors
    }
    if (formData.value.tags.length === 0) {
      formData.value.tags = defaults.tags
    }
  }

  // Jump directly to Step 2 (AI Prompts) since URL, brand, and prompts are ready
  acStep.value = 2
  acUrlError.value = ''
  acBrandError.value = ''
}

// Apply CI preset from AC "Track in CI" button
function applyCIPreset(preset: { url: string; prompts: string[] }) {
  formData.value.testType = 'content_intelligence'
  formData.value.url = preset.url
  // Note: CI doesn't use prompts array directly, but we store them for reference
  // The CI run will discover its own trends based on content analysis
}

// Shows a submit error from the parent (for example the saved test limit) on
// the review step, where the user pressed the submit button.
function showSubmitError(message: string) {
  error.value = message
}

// Imperative setter for testType. Needed because the prop-watch on
// props.newTest.testType only fires on value *change*; clicking the same
// top-nav action button twice (with a post-submit reset() in between)
// would otherwise leave formData.testType at the reset default.
function setTestType(type: FormData['testType']) {
  formData.value.testType = type
}

// Expose for parent component access
const isContentIntelligence = computed(() => formData.value.testType === 'content_intelligence')
const isAiCitations = computed(() => formData.value.testType === 'ai_citations')

defineExpose({ reset, applyTemplate, applyACPreset, applyCIPreset, setTestType, showSubmitError, isContentIntelligence, isAiCitations })
</script>

<style scoped>
/* Provider-health inline warnings under the platform multi-select.
   Colors mirror the footer dots so users connect the two surfaces. */
.ac-platform-warnings {
  margin-top: 10px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.ac-platform-warning {
  margin: 0;
  font-size: 12px;
  line-height: 1.4;
  padding: 6px 10px;
  border-radius: 6px;
  border: 1px solid transparent;
}
.ac-platform-warning.is-unstable {
  color: var(--color-warning);
  background: color-mix(in srgb, var(--color-warning) 10%, transparent);
  border-color: color-mix(in srgb, var(--color-warning) 30%, transparent);
}
.ac-platform-warning.is-down {
  color: var(--color-error);
  background: color-mix(in srgb, var(--color-error) 10%, transparent);
  border-color: color-mix(in srgb, var(--color-error) 30%, transparent);
}
.ac-platform-warnings-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

/* Smooth enter/leave for inline wizard messages (form errors + provider
   health warnings). Animates opacity + a small translate + max-height so
   the surrounding layout slides instead of snapping. max-height is capped
   generously to cover up to ~4 stacked warnings without clipping. */
.form-msg-enter-active,
.form-msg-leave-active {
  transition: opacity 0.22s ease, transform 0.22s ease, max-height 0.25s ease, margin-top 0.22s ease;
  overflow: hidden;
}
.form-msg-enter-from,
.form-msg-leave-to {
  opacity: 0;
  transform: translateY(-4px);
  max-height: 0;
  margin-top: 0;
}
.form-msg-enter-to,
.form-msg-leave-from {
  opacity: 1;
  max-height: 200px;
}
/* Per-item transition inside the warnings list (TransitionGroup) so each
   platform's warning fades in/out independently when the user toggles chips. */
.form-msg-item-enter-active,
.form-msg-item-leave-active {
  transition: opacity 0.2s ease, transform 0.2s ease, max-height 0.22s ease;
  overflow: hidden;
}
.form-msg-item-enter-from,
.form-msg-item-leave-to {
  opacity: 0;
  transform: translateY(-3px);
  max-height: 0;
}
.form-msg-item-enter-to,
.form-msg-item-leave-from {
  opacity: 1;
  max-height: 80px;
}

/* Form controls */
.form-group { margin-bottom: 24px; } /* T5 */
.form-group label, .form-legend {
  display: block; margin-bottom: 8px; font-weight: 400;
  color: var(--text-secondary); font-size: 13px; line-height: 1.4;
}
.form-fieldset { border: 0; padding: 0; min-width: 0; }
.form-group input, .form-group textarea {
  width: 100%; padding: 12px 16px;
  background-color: var(--surface-5);
  border: 1px solid var(--border); border-radius: 8px;
  box-sizing: border-box; color: var(--text-primary);
  font-family: inherit; font-size: 14px; line-height: 1.5;
  transition: border-color 0.2s, background-color 0.2s;
}
.form-group input { height: 44px; }
.form-group input::placeholder, .form-group textarea::placeholder { color: var(--text-muted); }
.form-group input:focus, .form-group textarea:focus { outline: none; border-color: var(--border); background-color: var(--hover); }
.form-group textarea { resize: none; min-height: 80px; }
.form-group textarea.rule-input {
  min-height: 44px; height: 44px; overflow: hidden;
  transition: height 0.2s ease, min-height 0.2s ease, border-color 0.2s, background-color 0.2s;
}
.form-group textarea.rule-input:focus,
.form-group textarea.rule-input:not(:placeholder-shown) { min-height: 120px; height: 120px; }

/* Unified option card (test type, extraction mode) */
.option-card {
  display: flex; align-items: center; gap: 12px; padding: 16px;
  background-color: var(--interactive-surface);
  border: 1px solid transparent; border-radius: 8px;
  cursor: pointer; transition: background-color 0.2s ease, border-color 0.2s ease;
}
.option-card:hover { background-color: var(--interactive-hover); }
.option-card.active { border-color: var(--interactive-selected-border); background-color: var(--interactive-selected); }
.option-card svg { color: var(--text-secondary); flex-shrink: 0; }
.option-card.active svg { color: var(--text-primary); }

/* Help trigger inside option card: visible on hover */
.help-trigger {
  display: flex; align-items: center; justify-content: center;
  width: 24px; height: 24px; padding: 0; margin-left: auto;
  background: transparent; border: none; border-radius: 50%;
  color: var(--text-muted); cursor: pointer;
  opacity: 0; pointer-events: none; transition: opacity 0.2s ease, color 0.2s ease;
  flex-shrink: 0;
}
.option-card:hover .help-trigger { opacity: 1; pointer-events: auto; }
.help-trigger:hover { color: var(--text-primary); }
.help-trigger svg { color: inherit !important; }

.mode-title { font-weight: 500; color: var(--text-primary); font-size: 13px; margin-bottom: 2px; }
.mode-description { color: var(--text-secondary); font-size: 12px; margin-bottom: 4px; }

/* Threshold option (CI alert bands - use purple hover) */
.threshold-option {
  flex: 1; display: flex; flex-direction: column; align-items: center;
  padding: 12px; background-color: var(--interactive-surface);
  border: 1px solid transparent; border-radius: 8px;
  cursor: pointer; transition: background-color 0.2s ease, border-color 0.2s ease;
}
.threshold-option:hover {
  background-color: rgba(167, 139, 250, 0.08);
  border-color: rgba(167, 139, 250, 0.4);
}
.threshold-option.active {
  background-color: rgba(167, 139, 250, 0.12);
  border-color: var(--ci-primary);
}
.band-label { font-weight: 500; color: var(--text-primary); font-size: 13px; }
.band-label.band-strong { color: #22c55e; }
.band-label.band-good { color: #3b82f6; }
.band-label.band-average { color: #f59e0b; }
.band-label.band-weak { color: #f97316; }

/* Submit button */
.create-submit {
  height: 44px; background-color: var(--bg-tertiary);
  color: var(--text-primary); border: none; padding: 12px 24px;
  border-radius: 8px; font-size: 13px; font-weight: 500;
  cursor: pointer; transition: background-color 0.2s, color 0.2s;
}
.create-submit:hover { background-color: rgba(34, 197, 94, 0.20); color: #22c55e; }
.create-submit:active { background-color: rgba(34, 197, 94, 0.35); color: #22c55e; }

/* Rule validation attention */
.rule-attention {
  margin-top: 12px; padding: 12px 16px;
  background-color: rgba(59, 130, 246, 0.06);
  border: 1px solid rgba(59, 130, 246, 0.15);
  border-radius: 8px;
}
.attention-header {
  display: flex; align-items: center; gap: 8px; margin-bottom: 4px;
}
.attention-icon { color: #3b82f6; flex-shrink: 0; }
.attention-title { font-size: 13px; font-weight: 500; color: var(--text-primary); }
.attention-reason {
  margin: 0 0 8px; font-size: 13px; line-height: 1.5; color: var(--text-secondary);
}
.attention-example {
  margin: 0 0 12px; font-size: 13px; line-height: 1.5; color: var(--text-secondary);
}
.attention-example em { color: var(--text-primary); font-style: normal; }
.allow-anyway-btn {
  padding: 6px 12px; background-color: transparent;
  color: var(--text-muted); border: 1px solid var(--border);
  border-radius: 6px; font-size: 12px; font-weight: 500;
  cursor: pointer; transition: background-color 0.2s, color 0.2s, border-color 0.2s;
}
.allow-anyway-btn:hover {
  background-color: var(--hover); color: var(--text-primary);
  border-color: var(--text-muted);
}

/* Error */
.error {
  background-color: rgba(239, 68, 68, 0.1); color: var(--error);
  padding: 12px 16px; border-radius: 8px; margin-bottom: 16px;
  border: 1px solid rgba(239, 68, 68, 0.2); font-size: 13px;
}

/* Market Context */
.market-context-group { margin-top: 16px; }
.market-context-dropdowns {
  display: flex; gap: 12px;
}
.market-select {
  flex: 1;
  padding: 10px 12px;
  background-color: var(--surface-5);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-primary);
  font-family: inherit;
  font-size: 14px;
  cursor: pointer;
  transition: border-color 0.2s, background-color 0.2s;
  appearance: none;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='12' height='12' viewBox='0 0 24 24' fill='none' stroke='%239ca3af' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpolyline points='6 9 12 15 18 9'%3E%3C/polyline%3E%3C/svg%3E");
  background-repeat: no-repeat;
  background-position: right 12px center;
  padding-right: 32px;
}
.market-select:hover { border-color: var(--text-muted); }
.market-select:focus { outline: none; border-color: var(--border); background-color: var(--hover); }
.market-select option {
  background-color: var(--surface-5);
  color: var(--text-primary);
}

/* URL highlight animation */
.url-highlighted input { border-color: var(--interactive-selected-border) !important; animation: pulse-border 1.5s ease-in-out infinite; }
@keyframes pulse-border {
  0%, 100% { box-shadow: 0 0 0 0 rgba(139, 92, 246, 0.4); }
  50% { box-shadow: 0 0 0 4px rgba(139, 92, 246, 0.1); }
}

/* AC Prompts list */
.ac-prompts-list { display: flex; flex-direction: column; gap: 8px; }
.ac-prompt-item {
  display: flex; align-items: center; gap: 10px;
  padding: 10px 12px; border-radius: 8px;
  background: var(--interactive-surface); border: 1px solid var(--border);
  transition: border-color 0.15s;
}
.ac-prompt-item:hover { border-color: var(--text-muted); }
.ac-prompt-item.ac-prompt-empty {
  border-style: dashed;
  background: transparent;
}
.ac-prompt-item.ac-prompt-empty:hover { border-color: #22c55e; }
.ac-prompt-index {
  flex-shrink: 0; width: 20px; height: 20px;
  display: flex; align-items: center; justify-content: center;
  font-size: 11px; font-weight: 600; color: var(--text-muted);
  background: var(--surface-5); border-radius: 4px;
}
.ac-prompt-text {
  flex: 1; font-size: 13px; color: var(--text-primary);
  cursor: text; min-width: 0; overflow: hidden;
  text-overflow: ellipsis; white-space: nowrap;
}
.ac-prompt-placeholder {
  flex: 1; display: flex; align-items: center; gap: 6px;
  font-size: 13px; color: var(--text-muted);
  cursor: pointer; transition: color 0.15s;
}
.ac-prompt-placeholder:hover { color: #22c55e; }
.ac-prompt-input {
  flex: 1; font-size: 13px; color: var(--text-primary);
  background: transparent; border: none; outline: none;
  font-family: inherit; min-width: 0;
}
.ac-prompt-actions { display: flex; gap: 4px; flex-shrink: 0; }
.ac-prompt-action {
  display: flex; align-items: center; justify-content: center;
  width: 24px; height: 24px; border-radius: 4px;
  color: var(--text-muted); background: transparent;
  border: none; cursor: pointer; transition: all 0.15s;
}
.ac-prompt-action:hover { background: var(--hover); color: var(--text-primary); }
.ac-prompt-action.confirm { color: #22c55e; }
.ac-prompt-action.confirm:hover { background: rgba(34, 197, 94, 0.15); color: #22c55e; }

/* Prompts header: title/counter on left, regenerate on right */
.ac-prompts-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 12px;
}
.ac-prompts-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
}
.ac-prompts-title-row label {
  margin-bottom: 0;
  line-height: 1;
}

/* Prompt counter: X/5 format */
.ac-prompt-counter {
  font-size: 11px;
  font-weight: 600;
  color: var(--text-muted);
  padding: 2px 6px;
  background: var(--surface-6);
  border-radius: 4px;
  line-height: 1;
}

/* Regenerate button */
.ac-regenerate-btn {
  display: flex;
  align-items: center;
  gap: 4px;
  padding: 6px 10px;
  background: transparent;
  border: 1px solid var(--border);
  border-radius: 6px;
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s;
}
.ac-regenerate-btn:hover {
  background: var(--hover);
  border-color: var(--text-muted);
  color: var(--text-primary);
}
.ac-regenerate-btn svg {
  color: var(--text-muted);
}

/* Prompts hint text: below prompts list */
.ac-prompts-hint {
  margin: 12px 0 0;
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.4;
}

/* Add prompt button */
.ac-add-prompt-btn {
  display: flex; align-items: center; justify-content: center; gap: 6px;
  width: 100%; padding: 10px 12px; border-radius: 8px;
  background: transparent; border: 1px dashed var(--border);
  color: var(--text-muted); font-size: 12px; font-weight: 500;
  cursor: pointer; transition: all 0.15s;
}
.ac-add-prompt-btn:hover {
  border-color: var(--text-muted); color: var(--text-secondary);
  background: var(--surface-2);
}

/* Prompts loading state */
.ac-prompts-loading {
  display: flex; align-items: center; justify-content: center; gap: 10px;
  padding: 32px 16px; border-radius: 8px;
  background: rgba(34, 197, 94, 0.05); border: 1px solid rgba(34, 197, 94, 0.2);
  color: var(--text-secondary); font-size: 13px;
}
.ac-prompts-loading svg { color: #22c55e; }

/* Page blocked warning */
.ac-blocked-warning {
  display: flex; gap: 12px; padding: 14px 16px; border-radius: 8px; margin-top: 12px;
  background: rgba(234, 179, 8, 0.08); border: 1px solid rgba(234, 179, 8, 0.25);
}
.ac-blocked-icon { color: #eab308; flex-shrink: 0; margin-top: 2px; }
.ac-blocked-content { display: flex; flex-direction: column; gap: 4px; }
.ac-blocked-title { margin: 0; font-size: 13px; font-weight: 600; color: var(--text-primary); }
.ac-blocked-text { margin: 0; font-size: 12px; line-height: 1.5; color: var(--text-secondary); }
.ac-blocked-link {
  color: var(--accent); text-decoration: none; font-weight: 500;
  display: inline-flex; align-items: center; gap: 3px;
}
.ac-blocked-link:hover { text-decoration: underline; }
.ac-blocked-link svg { flex-shrink: 0; }

/* Prompts empty state */
.ac-prompts-empty {
  display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
  padding: 32px 16px; border-radius: 8px;
  background: var(--interactive-surface); border: 1px dashed var(--border);
  color: var(--text-muted); font-size: 13px; text-align: center;
}
.ac-prompts-empty p { margin: 0; }

/* AI Platform Selector: matches ac-platform-tabs in App.vue */
.ac-platform-selector {
  display: flex; gap: 8px;
}
.ac-platform-btn {
  flex: 1; display: flex; align-items: center; justify-content: center; gap: 6px;
  padding: 10px 12px; border-radius: 8px;
  background: var(--bg-secondary); border: 1px solid var(--border);
  color: var(--text-secondary); font-size: 12px; font-weight: 500;
  cursor: pointer; transition: all 0.15s;
}
.ac-platform-btn:hover {
  border-color: var(--text-muted); background: var(--bg-tertiary);
}
.ac-platform-btn.active {
  border-color: var(--accent); background: rgba(99, 102, 241, 0.1);
  color: var(--text-primary);
}
.ac-platform-logo {
  width: 14px; height: 14px;
}
.ac-platform-btn.active .ac-platform-logo {
  color: var(--accent);
}
.ac-platform-all-icon {
  font-size: 10px; font-weight: 700; letter-spacing: 0.5px;
  padding: 2px 5px; border-radius: 3px;
  background: var(--text-muted); color: var(--bg-primary);
}
.ac-platform-btn.active .ac-platform-all-icon {
  background: var(--accent); color: white;
}

/* Competitors input with pills */
.competitors-input-wrapper {
  background: var(--input-bg); border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 10px; min-height: 42px;
  transition: border-color 0.15s;
}
.competitors-input-wrapper:focus-within { border-color: var(--interactive-selected-border); }
.competitors-pills {
  display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
}
.competitor-pill {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 4px 8px 4px 10px; border-radius: 6px;
  background: rgba(34, 197, 94, 0.15); border: 1px solid rgba(34, 197, 94, 0.3);
  color: #22c55e; font-size: 12px; font-weight: 500;
}
.competitor-remove {
  display: flex; align-items: center; justify-content: center;
  width: 16px; height: 16px; border-radius: 50%;
  background: transparent; border: none;
  color: rgba(34, 197, 94, 0.6); font-size: 14px; font-weight: 600;
  cursor: pointer; transition: all 0.15s; line-height: 1;
}
.competitor-remove:hover { background: rgba(34, 197, 94, 0.2); color: #22c55e; }
.competitor-input {
  flex: 1; min-width: 120px; background: transparent; border: none;
  color: var(--text-primary); font-size: 13px; outline: none;
  font-family: inherit;
}
/* When 4+ competitors, force input to new line */
.competitors-pills:has(.competitor-pill:nth-child(4)) .competitor-input {
  flex-basis: 100%; min-width: 100%; margin-top: 4px;
}
.competitor-input::placeholder { color: var(--text-muted); }
.label-hint { font-weight: 400; color: var(--text-muted); font-size: 12px; }
.label-counter {
  font-weight: 500;
  color: var(--text-muted);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
  transition: color 0.15s;
}
.label-counter.at-limit { color: #22c55e; }
.label-counter.limit-shake {
  animation: limit-shake 0.5s ease-in-out;
}
@keyframes limit-shake {
  0%, 100% { color: var(--text-muted); }
  10%, 30%, 50%, 70%, 90% { color: #ef4444; }
  20%, 40%, 60%, 80% { color: var(--text-muted); }
}
.form-hint { font-size: 11px; color: var(--text-muted); margin-top: 6px; }

/* Tags input with pills (similar to competitors, but purple accent) */
.tags-input-wrapper {
  background: var(--input-bg); border: 1px solid var(--border); border-radius: 8px;
  padding: 8px 10px; min-height: 42px;
  transition: border-color 0.15s;
}
.tags-input-wrapper:focus-within { border-color: var(--interactive-selected-border); }
.tags-pills {
  display: flex; flex-wrap: wrap; gap: 6px; align-items: center;
}
.tag-pill {
  display: inline-flex; align-items: center; gap: 4px;
  padding: 4px 8px 4px 10px; border-radius: 6px;
  background: rgba(168, 85, 247, 0.15); border: 1px solid rgba(168, 85, 247, 0.3);
  color: #a855f7; font-size: 12px; font-weight: 500;
}
.tag-remove {
  display: flex; align-items: center; justify-content: center;
  width: 16px; height: 16px; border-radius: 50%;
  background: transparent; border: none;
  color: rgba(168, 85, 247, 0.6); font-size: 14px; font-weight: 600;
  cursor: pointer; transition: all 0.15s; line-height: 1;
}
.tag-remove:hover { background: rgba(168, 85, 247, 0.2); color: #a855f7; }
.tag-input {
  flex: 1; min-width: 120px; background: transparent; border: none;
  color: var(--text-primary); font-size: 13px; outline: none;
  font-family: inherit;
}
/* When 4+ tags, force input to new line */
.tags-pills:has(.tag-pill:nth-child(4)) .tag-input {
  flex-basis: 100%; min-width: 100%; margin-top: 4px;
}
.tag-input::placeholder { color: var(--text-muted); }

/* URL validation error */
.form-group.has-error input {
  border-color: var(--danger);
}
.form-error {
  color: var(--danger);
  font-size: 12px;
  margin-top: 6px;
}

/* CI Step Wizard */
.ci-steps {
  display: flex;
  align-items: flex-start;
  gap: 0;
  margin-bottom: 32px;
  padding: 0 8px;
}
.ci-step {
  display: flex;
  flex-direction: column;
  align-items: center;
  align-self: flex-start;
  gap: 6px;
  background: none;
  border: none;
  padding: 4px 8px;
  cursor: default;
  transition: all 0.15s ease;
}
.ci-step:not(:disabled).completed {
  cursor: pointer;
}
.ci-step:not(:disabled).completed:hover .ci-step-number {
  background-color: var(--ci-primary);
  color: #000;
}
.ci-step-number {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background-color: var(--interactive-surface);
  border: 2px solid var(--border);
  color: var(--text-muted);
  font-size: 13px;
  font-weight: 600;
  transition: all 0.15s ease;
}
.ci-step.active .ci-step-number {
  border-color: var(--ci-primary);
  background-color: var(--ci-primary);
  color: #000;
}
.ci-step.completed .ci-step-number {
  border-color: var(--ci-primary);
  background-color: transparent;
  color: var(--ci-primary);
}
.ci-step-label {
  font-size: 11px;
  color: var(--text-muted);
  font-weight: 500;
  line-height: 1.15;
  text-align: center;
  transition: color 0.15s ease;
}
.ci-step.active .ci-step-label,
.ci-step.completed .ci-step-label {
  color: var(--text-secondary);
}
.ci-step-line {
  flex: 1;
  height: 2px;
  background-color: var(--border);
  margin: 19px 4px 0;
  transition: background-color 0.15s ease;
}
.ci-step-line.completed {
  background-color: var(--ci-primary);
}

/* CI Step Content */
.ci-step-content {
  animation: fadeSlideIn 0.15s ease-out;
}
@keyframes fadeSlideIn {
  from { opacity: 0; transform: translateY(8px); }
  to { opacity: 1; transform: translateY(0); }
}

/* CI Step Summary (clickable to go back) */
.ci-step-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  background-color: var(--interactive-surface);
  border-radius: 8px;
  margin-bottom: 24px;
  cursor: pointer;
  transition: background-color 0.15s ease;
}
/* Consecutive summaries: reduce gap between them */
.ci-step-summary + .ci-step-summary {
  margin-top: -16px;
}
.ci-step-summary:hover {
  background-color: var(--interactive-hover);
}
.ci-step-summary:hover .ci-summary-edit {
  opacity: 1;
}
.ci-summary-label {
  font-size: 12px;
  color: var(--text-muted);
  font-weight: 500;
}
.ci-summary-value {
  font-size: 13px;
  color: var(--text-primary);
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ci-summary-edit {
  color: var(--text-muted);
  opacity: 0;
  transition: opacity 0.15s ease;
}

/* CI Step Actions */
.ci-step-actions {
  display: flex;
  gap: 12px;
  margin-top: 24px;
}
.ci-step-actions.ci-final-actions {
  margin-top: 32px;
}
.ci-next-btn, .ci-back-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 12px 20px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s ease;
}
.ci-next-btn {
  background-color: var(--ci-primary);
  border: none;
  color: #000;
  margin-left: auto;
}
.ci-next-btn:hover {
  background-color: color-mix(in srgb, var(--ci-primary) 85%, white);
}
.ci-back-btn {
  background-color: transparent;
  border: 1px solid var(--border);
  color: var(--text-secondary);
}
.ci-back-btn:hover {
  background-color: rgba(167, 139, 250, 0.08);
  border-color: rgba(167, 139, 250, 0.4);
  color: var(--text-primary);
}

/* CI Frequency Options - Purple border, black text */
.ci-frequency-group { margin-bottom: 0; }

/* CI Step 2 Tags spacing */
.ci-step-content .form-group:has(.tags-input-wrapper) {
  margin-top: 24px;
}
.ci-frequency-options {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.ci-freq-btn {
  flex: 1;
  padding: 12px 16px;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s ease;
}
.ci-freq-btn:hover {
  background: rgba(167, 139, 250, 0.08);
  border-color: rgba(167, 139, 250, 0.4);
  color: var(--text-primary);
}
.ci-freq-btn.active {
  background: rgba(167, 139, 250, 0.12);
  border-color: var(--ci-primary);
  color: var(--text-primary);
}

/* CI Submit Button */
.ci-submit-btn {
  flex: 1;
  padding: 14px 24px;
  background-color: var(--ci-primary);
  border: none;
  border-radius: 10px;
  color: #000;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s ease;
}
.ci-submit-btn:hover {
  background-color: color-mix(in srgb, var(--ci-primary) 85%, white);
}

/* ===== AC (AI Visibility) Step Wizard ===== */
.ac-steps {
  display: flex;
  align-items: flex-start;
  gap: 0;
  margin-bottom: 32px;
  padding: 0 8px;
}
.ac-step-indicator {
  display: flex;
  flex-direction: column;
  align-items: center;
  align-self: flex-start;
  gap: 6px;
  background: none;
  border: none;
  padding: 4px 8px;
  cursor: default;
  transition: all 0.15s ease;
}
.ac-step-indicator:not(:disabled).completed {
  cursor: pointer;
}
.ac-step-indicator:not(:disabled).completed:hover .ac-step-number {
  background-color: #22c55e;
  color: #000;
}
.ac-step-number {
  width: 32px;
  height: 32px;
  flex: 0 0 32px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background-color: var(--interactive-surface);
  border: 2px solid var(--border);
  color: var(--text-muted);
  font-size: 13px;
  font-weight: 600;
  transition: all 0.15s ease;
}
.ac-step-indicator.active .ac-step-number {
  border-color: #22c55e;
  background-color: #22c55e;
  color: #000;
}
.ac-step-indicator.completed .ac-step-number {
  border-color: #22c55e;
  background-color: transparent;
  color: #22c55e;
}
.ac-step-label {
  font-size: 11px;
  color: var(--text-muted);
  font-weight: 500;
  line-height: 1.15;
  text-align: center;
  transition: color 0.15s ease;
}
.ac-step-indicator.active .ac-step-label,
.ac-step-indicator.completed .ac-step-label {
  color: var(--text-secondary);
}
.ac-step-line {
  flex: 1;
  height: 2px;
  background-color: var(--border);
  margin: 19px 4px 0;
  transition: background-color 0.15s ease;
}
.ac-step-line.completed {
  background-color: #22c55e;
}

/* AC Step Content */
.ac-step-content {
  animation: fadeSlideIn 0.15s ease-out;
}

/* AC Step Summary (clickable to go back) */
.ac-step-summary {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  background-color: var(--interactive-surface);
  border-radius: 8px;
  margin-bottom: 24px;
  cursor: pointer;
  transition: background-color 0.15s ease;
}
/* Consecutive summaries: reduce gap between them */
.ac-step-summary + .ac-step-summary {
  margin-top: -16px;
}
.ac-step-summary:hover {
  background-color: var(--interactive-hover);
}
.ac-step-summary:hover .ac-summary-edit {
  opacity: 1;
}
.ac-summary-label {
  font-size: 12px;
  color: var(--text-muted);
  font-weight: 500;
  min-width: 80px;
}
.ac-summary-value {
  font-size: 13px;
  color: var(--text-primary);
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.ac-summary-url {
  font-size: 11px;
  color: var(--text-muted);
}
.ac-summary-edit {
  color: var(--text-muted);
  opacity: 0;
  transition: opacity 0.15s ease;
}

/* AC Step Actions */
.ac-step-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-top: 24px;
}
.ac-step-actions.ac-final-actions {
  margin-top: 32px;
}
.ac-next-btn, .ac-back-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 12px 20px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s ease;
}
.ac-next-btn {
  background-color: #22c55e;
  border: none;
  color: #000;
  margin-left: auto;
}
.ac-next-btn:hover {
  background-color: #16a34a;
}
.ac-next-btn:disabled {
  background-color: rgba(34, 197, 94, 0.15);
  color: rgba(34, 197, 94, 0.5);
  cursor: not-allowed;
}
.ac-next-btn:disabled:hover {
  background-color: rgba(34, 197, 94, 0.15);
}
.ac-back-btn {
  background-color: transparent;
  border: 1px solid var(--border);
  color: var(--text-secondary);
}
.ac-back-btn:hover {
  background-color: rgba(34, 197, 94, 0.08);
  border-color: rgba(34, 197, 94, 0.4);
  color: var(--text-primary);
}

/* AC Platform Options - Green border, black text/logo */
.ac-platforms-group { margin-bottom: 0; }
.ac-platform-options {
  display: flex;
  gap: 8px;
  margin-top: 8px;
}
.ac-platform-btn-wizard {
  flex: 1;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 12px 16px;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s ease;
}
.ac-platform-btn-wizard:hover {
  background: rgba(34, 197, 94, 0.08);
  border-color: rgba(34, 197, 94, 0.4);
  color: var(--text-primary);
}
.ac-platform-btn-wizard.active {
  background: rgba(34, 197, 94, 0.12);
  border-color: #22c55e;
  color: var(--text-primary);
}
/* Glyph sized to match the AC result tab logos in App.vue. */
.ac-platform-btn-logo {
  width: 14px;
  height: 14px;
  flex-shrink: 0;
}

/* AC Frequency Options - Green border, black text */
.ac-frequency-group { margin-top: 24px; margin-bottom: 0; }
.ac-frequency-group .form-subtitle {
  font-size: 12px;
  color: var(--text-muted);
  margin: 4px 0 12px;
}
.ac-frequency-options {
  display: flex;
  gap: 8px;
}
.ac-freq-btn {
  flex: 1;
  padding: 12px 16px;
  background: var(--bg-secondary);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.15s ease;
}
.ac-freq-btn:hover {
  background: rgba(34, 197, 94, 0.08);
  border-color: rgba(34, 197, 94, 0.4);
  color: var(--text-primary);
}
.ac-freq-btn.active {
  background: rgba(34, 197, 94, 0.12);
  border-color: #22c55e;
  color: var(--text-primary);
}

/* AC Step 2 Tags spacing */
.ac-step-content .form-group:has(.tags-input-wrapper) {
  margin-top: 24px;
}

/* AC Review Header - matches form label styling for consistency */
.ac-review-header {
  font-size: 13px;
  font-weight: 400;
  color: var(--text-secondary);
  line-height: 1.4;
  margin: 0 0 16px;
}

/* CI Review Header - matches AC for consistency */
.ci-review-header {
  font-size: 13px;
  font-weight: 400;
  color: var(--text-secondary);
  line-height: 1.4;
  margin: 0 0 16px;
}

/* AC Submit Button */
.ac-submit-btn {
  flex: 1;
  padding: 14px 24px;
  background-color: #22c55e;
  border: none;
  border-radius: 10px;
  color: #000;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.15s ease;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
.ac-submit-btn:hover:not(:disabled) {
  background-color: #16a34a;
}
.ac-submit-btn:disabled {
  opacity: 0.7;
  cursor: not-allowed;
}

/* AC Prompt Status */
.ac-prompt-status {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  color: var(--text-secondary);
  margin-top: 12px;
  padding: 8px 12px;
  background: rgba(34, 197, 94, 0.08);
  border-radius: 8px;
}
.ac-prompt-status svg {
  color: #22c55e;
}

/* ═══════════════════════════════════════════════════════════════════════════ */
/* Mobile Responsive Fixes                                                      */
/* ═══════════════════════════════════════════════════════════════════════════ */
@media (max-width: 768px) {
  /* Wizard container - prevent overflow */
  .wizard-step,
  .ci-step-content,
  .ac-step-content {
    max-width: 100%;
    overflow-x: hidden;
  }

  /* Step indicators - smaller on mobile */
  .ci-steps,
  .ac-steps {
    justify-content: center;
    gap: 4px;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
    padding-bottom: 8px;
  }
  .ci-step-line,
  .ac-step-line {
    flex: 0 0 20px;
  }
  .ci-step,
  .ac-step-indicator {
    width: 64px;
    padding-left: 2px;
    padding-right: 2px;
  }
  .ci-step-label,
  .ac-step-label {
    font-size: 11px;
    max-width: 64px;
    white-space: normal;
  }

  /* Form inputs - full width */
  .form-group input,
  .form-group textarea {
    max-width: 100%;
  }

  /* Summary sections - allow text wrap */
  .ci-step-summary,
  .ac-step-summary {
    align-items: flex-start;
    word-break: break-word;
  }
  .ci-summary-label,
  .ac-summary-label {
    min-width: 0;
    flex: 0 0 auto;
  }
  .ci-summary-value,
  .ac-summary-value {
    word-break: break-word;
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
  }

  .ci-frequency-options,
  .ac-frequency-options,
  .ac-platform-options {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
  }

  .ci-freq-btn,
  .ac-freq-btn,
  .ac-platform-btn-wizard {
    min-width: 0;
    padding-left: 10px;
    padding-right: 10px;
  }

  .ac-platform-btn-wizard span {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* Step actions - stack on mobile */
  .ci-step-actions,
  .ac-step-actions {
    flex-wrap: wrap;
    gap: 8px;
  }
  .ci-next-btn,
  .ac-next-btn,
  .ci-back-btn,
  .ac-back-btn {
    flex: 1 1 auto;
    min-width: 100px;
    justify-content: center;
    margin-left: 0;
  }

  /* Prompts list */
  .ac-prompts-list {
    max-width: 100%;
  }
  .ac-prompt-item {
    flex-wrap: wrap;
  }
  .ac-prompt-text {
    word-break: break-word;
    flex: 1 1 100%;
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
  }

  .competitor-input,
  .tag-input {
    min-width: 0;
    width: 100%;
  }
}

</style>
