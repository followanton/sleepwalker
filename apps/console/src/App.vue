<template>
  <!-- Configuration problem: required settings are missing -->
  <div v-if="missingConfig.length" class="password-reset-fullscreen config-error-screen" role="alert">
    <div class="auth-logo">
      <img :src="logoSrc" alt="Sleepwalker" class="logo-img" />
    </div>
    <div class="password-reset-modal">
      <h2>Console is not configured</h2>
      <p class="modal-subtitle">Set these values and reload the page:</p>
      <ul class="config-error-list">
        <li v-for="name in missingConfig" :key="name"><code>{{ name }}</code></li>
      </ul>
      <p class="modal-subtitle">
        Use <code>.env.local</code> for local development or the container environment for the console image.
      </p>
    </div>
  </div>

  <!-- Password Reset Modal (shown over everything when in recovery flow) -->
  <div v-else-if="showPasswordResetModal" class="password-reset-fullscreen">
    <div class="auth-logo">
      <img :src="logoSrc" alt="Sleepwalker" class="logo-img" />
    </div>
    <div class="password-reset-modal">
      <h2>Set new password</h2>
      <p class="modal-subtitle">Enter your new password below.</p>
      <form @submit.prevent="handlePasswordUpdate" class="password-reset-form">
        <div class="form-group">
          <label for="new-password">New password</label>
          <div class="password-input">
            <input
              id="new-password"
              v-model="newPassword"
              :type="showNewPassword ? 'text' : 'password'"
              placeholder="••••••••"
              required
              :minlength="MIN_PASSWORD_LENGTH"
            />
            <button
              type="button"
              class="password-toggle"
              :aria-label="showNewPassword ? 'Hide password' : 'Show password'"
              :aria-pressed="showNewPassword"
              @click="showNewPassword = !showNewPassword"
              tabindex="-1"
            >
              <EyeOff v-if="showNewPassword" :size="16" />
              <Eye v-else :size="16" />
            </button>
          </div>
          <span class="password-hint">Minimum {{ MIN_PASSWORD_LENGTH }} characters</span>
        </div>
        <div class="form-group">
          <label for="confirm-password">Confirm password</label>
          <div class="password-input">
            <input
              id="confirm-password"
              v-model="confirmPassword"
              :type="showConfirmPassword ? 'text' : 'password'"
              placeholder="••••••••"
              required
              :minlength="MIN_PASSWORD_LENGTH"
            />
            <button
              type="button"
              class="password-toggle"
              :aria-label="showConfirmPassword ? 'Hide password' : 'Show password'"
              :aria-pressed="showConfirmPassword"
              @click="showConfirmPassword = !showConfirmPassword"
              tabindex="-1"
            >
              <EyeOff v-if="showConfirmPassword" :size="16" />
              <Eye v-else :size="16" />
            </button>
          </div>
        </div>
        <div v-if="passwordUpdateError" class="error">{{ passwordUpdateError }}</div>
        <button type="submit" class="submit-btn" :disabled="passwordUpdateLoading">
          <span v-if="passwordUpdateLoading">Updating...</span>
          <span v-else>Update password</span>
        </button>
        <button
          type="button"
          class="cancel-btn"
          :disabled="passwordUpdateLoading"
          @click="handlePasswordResetCancel"
        >
          Go back
        </button>
      </form>
    </div>
  </div>

  <!-- Show loading while checking auth state (prevents AuthScreen blink for logged-in users) -->
  <div v-else-if="isCheckingAuth" class="app-loading">
    <img :src="logoSrc" alt="Sleepwalker" class="app-loading-logo" />
  </div>

  <!-- Not authenticated → show login -->
  <AuthScreen v-else-if="!isAuthenticated" @authenticated="handleAuthenticated" :auth-error="authError" />

  <!-- Authenticated but still loading data → show loading -->
  <div v-else-if="isInitialLoading" class="app-loading">
    <img :src="logoSrc" alt="Sleepwalker" class="app-loading-logo" />
  </div>

  <!-- Authenticated and data loaded → show app -->
  <div v-else class="app">
    <!-- Notification -->
    <Transition name="slide">
      <div v-if="showNotification" class="notification">
        {{ notificationMessage || 'Notification' }}
      </div>
    </Transition>

    <!-- Top-left controls -->
    <div class="top-controls">
      <button
        class="top-brand-logo"
        type="button"
        title="Console"
        @click="selectConsoleView('console')"
      >
        <img :src="logoSrc" alt="Sleepwalker" />
      </button>

      <!-- Spacer to push right section -->
      <div class="flex-1" />

      <!-- Theme toggle + User Menu (right side) -->
      <div v-if="userProfile" class="top-right-section">
        <div class="theme-toggle" @click="toggleTheme" title="Toggle theme">
          <span :class="['theme-toggle-option', { active: theme === 'light' }]">
            <Sun :size="14" />
          </span>
          <span :class="['theme-toggle-option', { active: theme === 'dark' }]">
            <Moon :size="14" />
          </span>
        </div>
        <UserMenu
          :profile="userProfile"
          :credits-amount-label="creditAmountLabel"
          :locked="isCreditBalanceEmpty"
          @logout="handleLogout"
          @show-usage="selectConsoleView('usage')"
        />
      </div>
    </div>

    <AppNav
      :active-view="activeView"
      :active-quick-run="activeQuickRunType"
      :locked="isLockedFromRunning"
      @select-view="selectConsoleView"
      @quick-run="openCreateFormWithType"
    />

    <!-- Sidebar -->
    <Sidebar
      :isOpen="sidebarOpen"
      :tests="tests"
      :selectedTest="selectedTest"
      :isLocked="isLockedFromRunning"
      @selectTest="selectTest"
      @addTestToDomain="addTestToDomain"
      @deleteAllTestsForDomain="deleteAllTestsForDomain"
    />

    <!-- Main Content -->
    <div class="main-content">
      <InfrastructureOnboarding
        v-if="showInfrastructureOnboarding"
        v-show="activeView === 'console' && !showCreateForm && !selectedTest"
        :credits-label="creditAmountLabel"
        :has-api-key="apiKeys.length > 0"
        :has-mcp-connection="mcpTokens.length > 0"
        :saving="onboardingSaving"
        :error="onboardingSaveError"
        @open-view="openOnboardingSetupView"
        @complete="handleOnboardingComplete"
      />

      <section
        v-if="showWorkspaceLoadError"
        v-show="activeView === 'console' && !showCreateForm && !selectedTest"
        class="workspace-load-error"
        role="alert"
      >
        <AlertTriangle :size="20" aria-hidden="true" />
        <div>
          <h1>Could not load your workspace</h1>
          <p>{{ workspaceLoadErrorMessage }}</p>
        </div>
        <button type="button" :disabled="workspaceSetupRetrying" @click="retryWorkspaceSetup">
          {{ workspaceSetupRetrying ? 'Retrying...' : 'Retry' }}
        </button>
      </section>

      <!-- Welcome Screen (dashboard): v-show keeps component mounted to preserve state -->
      <WelcomeScreen
        v-show="activeView === 'console' && !isInitialLoading && !showCreateForm && !selectedTest && !showInfrastructureOnboarding && !showWorkspaceLoadError"
        :visible="activeView === 'console' && !isInitialLoading && !showCreateForm && !selectedTest && !showInfrastructureOnboarding && !showWorkspaceLoadError"
        :tests="tests"
        @start-new="openCreateForm"
        @select-test="selectTest"
        @select-run="selectInfrastructureRun"
        @delete-test="deleteTest"
        @select-template="handleTemplateSelectFromWelcome"
        @delete-tag="deleteTagGlobally"
      />

      <!-- Create Form -->
      <CreateForm
        v-show="showCreateForm"
        :newTest
        :tests="tests"
        ref="createFormRef"
        @submit="handleFormSubmit"
        @show-help="handleShowHelp"
      />

      <Transition name="console-panel">
        <div
          v-show="activeInfrastructureView"
          class="console-panel-stage"
        >
          <button
            v-if="showOnboardingReturn"
            class="onboarding-return-btn"
            type="button"
            @click="returnToOnboarding"
          >
            <ArrowLeft :size="14" aria-hidden="true" />
            <span>Back to setup</span>
          </button>

          <ActivityLogs
            v-if="hasVisitedInfrastructureView('activity_logs')"
            v-show="activeView === 'activity_logs'"
          />

          <UsagePanel
            v-if="hasVisitedInfrastructureView('usage')"
            v-show="activeView === 'usage'"
            :email="userProfile?.email"
          />

          <McpAccessPanel
            v-if="hasVisitedInfrastructureView('mcp_access')"
            v-show="activeView === 'mcp_access'"
          />

          <ApiAccessPanel
            v-if="hasVisitedInfrastructureView('api_access')"
            v-show="activeView === 'api_access'"
          />

          <CliAccessPanel
            v-if="hasVisitedInfrastructureView('cli_access')"
            v-show="activeView === 'cli_access'"
            @select-api="selectConsoleView('api_access')"
          />

          <DocsPanel
            v-if="hasVisitedInfrastructureView('docs')"
            v-show="activeView === 'docs'"
          />
        </div>
      </Transition>

      <!-- Test Details: v-if ensures mount when test selected, v-show handles visibility -->
      <div v-if="selectedTest" v-show="!showCreateForm" class="max-w-[var(--width-content-max)] max-md:max-w-full flex flex-col gap-6">
        <button type="button" class="result-back-btn" @click="returnToConsole">
          <ArrowLeft :size="14" />
          <span>Back</span>
        </button>

        <TestHeader
          :selectedTest="selectedTest"
          :testResult="activeExportResult"
          :isLocked="isLockedFromRunning || isSelectedInfrastructureRun"
          @runTest="runTest"
          @deleteTest="deleteTest"
          @updateSchedule="updateTestSchedule"
          @updateAlertThreshold="updateTestAlertThreshold"
          @updateNotify="handleUpdateNotify"
          @updateTestName="updateTestName"
          @updateTags="updateTestTags"
          @showToast="showToast"
        />

        <div class="rounded-lg bg-bg-primary p-4 pt-0">
          <div
            v-if="testResult"
            class="result-shell"
            ref="resultShellRef"
          >
            <div
              class="status-detail expanded"
            >
            <!-- AI Citations result -->
            <div v-if="selectedTest.testType === 'ai_citations'" class="result-report result-report-ac grid gap-6 pt-0 pb-2">
              <!-- AC Historical Timeline (always 5 slots): clickable to switch between runs -->
              <div class="result-history-card grid gap-3">
                <h4 class="ci-section-h4">Mention rates <span class="run-timeline-label">(last 5 runs, click to view)</span></h4>
                <div class="run-timeline flex items-start">
                  <template v-for="(entry, idx) in acTimelineSlots" :key="idx">
                    <div
                      class="flex flex-col items-center gap-2 min-w-12"
                      :class="{ 'cursor-pointer': entry.filled }"
                      @click="entry.filled && (selectedAcHistoryIndex = idx)"
                    >
                      <div class="flex items-center justify-center shrink-0" :title="entry.filled ? (entry.mention_rate != null ? entry.mention_rate + '%' : 'Unknown') : 'No run yet'">
                        <template v-if="entry.filled && entry.mention_rate != null">
                          <span class="timeline-pill" :class="[bandClass(visibilityRateToBand(entry.mention_rate)), { 'timeline-pill-selected': idx === selectedAcHistoryIndex }]">
                            {{ entry.mention_rate }}%
                          </span>
                        </template>
                        <span v-else class="timeline-pill timeline-pill-empty">-</span>
                      </div>
                      <span v-if="entry.filled" class="text-[11px] text-text-muted whitespace-nowrap">{{ formatShortDate(entry.date) }}</span>
                      <span v-else class="text-[11px] text-text-muted">&nbsp;</span>
                    </div>
                    <div v-if="idx < 4" class="run-timeline-connector ac-connector" />
                  </template>
                </div>
              </div>

              <!-- Platform Switcher -->
              <div class="ac-platform-tabs">
                <button
                  class="ac-platform-tab"
                  :class="{ active: acPlatformView === 'all' }"
                  @click="acPlatformView = 'all'"
                >All</button>
                <button
                  class="ac-platform-tab"
                  :class="{ active: acPlatformView === 'perplexity' }"
                  :disabled="!acAvailablePlatforms.has('perplexity')"
                  @click="acPlatformView = 'perplexity'"
                >
                  <svg class="ac-tab-logo" viewBox="0 0 28 36" fill="none" stroke="currentColor" stroke-miterlimit="10">
                    <path d="M23.566,1.398l-9.495,9.504h9.495V1.398v2.602V1.398Zm-9.496,9.504L4.574,1.398v9.504h9.496Zm-.021-10.902v36m9.517-15.596l-9.495-9.504v13.625l9.495,9.504v-13.625Zm-18.991,0l9.496-9.504v13.625l-9.496,9.504v-13.625ZM.5,10.9v13.57h4.074v-4.066l9.496-9.504H.5Zm13.57,0l9.495,9.504v4.066h4.075v-13.57h-13.57Z"/>
                  </svg>
                  Perplexity
                </button>
                <button
                  class="ac-platform-tab"
                  :class="{ active: acPlatformView === 'openai' }"
                  :disabled="!acAvailablePlatforms.has('openai')"
                  @click="acPlatformView = 'openai'"
                >
                  <svg class="ac-tab-logo" viewBox="0 0 320 320" fill="currentColor">
                    <path d="m297.06 130.97c7.26-21.79 4.76-45.66-6.85-65.48-17.46-30.4-52.56-46.04-86.84-38.68-15.25-17.18-37.16-26.95-60.13-26.81-35.04-.08-66.13 22.48-76.91 55.82-22.51 4.61-41.94 18.7-53.31 38.67-17.59 30.32-13.58 68.54 9.92 94.54-7.26 21.79-4.76 45.66 6.85 65.48 17.46 30.4 52.56 46.04 86.84 38.68 15.24 17.18 37.16 26.95 60.13 26.8 35.06.09 66.16-22.49 76.94-55.86 22.51-4.61 41.94-18.7 53.31-38.67 17.57-30.32 13.55-68.51-9.94-94.51zm-120.28 168.11c-14.03.02-27.62-4.89-38.39-13.88.49-.26 1.34-.73 1.89-1.07l63.72-36.8c3.26-1.85 5.26-5.32 5.24-9.07v-89.83l26.93 15.55c.29.14.48.42.52.74v74.39c-.04 33.08-26.83 59.9-59.91 59.97zm-128.84-55.03c-7.03-12.14-9.56-26.37-7.15-40.18.47.28 1.3.79 1.89 1.13l63.72 36.8c3.23 1.89 7.23 1.89 10.47 0l77.79-44.92v31.1c.02.32-.13.63-.38.83l-64.41 37.19c-28.69 16.52-65.33 6.7-81.92-21.95zm-16.77-139.09c7-12.16 18.05-21.46 31.21-26.29 0 .55-.03 1.52-.03 2.2v73.61c-.02 3.74 1.98 7.21 5.23 9.06l77.79 44.91-26.93 15.55c-.27.18-.61.21-.91.08l-64.42-37.22c-28.63-16.58-38.45-53.21-21.95-81.89zm221.26 51.49-77.79-44.92 26.93-15.54c.27-.18.61-.21.91-.08l64.42 37.19c28.68 16.57 38.51 53.26 21.94 81.94-7.01 12.14-18.05 21.44-31.2 26.28v-75.81c.03-3.74-1.96-7.2-5.2-9.06zm26.8-40.34c-.47-.29-1.3-.79-1.89-1.13l-63.72-36.8c-3.23-1.89-7.23-1.89-10.47 0l-77.79 44.92v-31.1c-.02-.32.13-.63.38-.83l64.41-37.16c28.69-16.55 65.37-6.7 81.91 22 6.99 12.12 9.52 26.31 7.15 40.1zm-168.51 55.43-26.94-15.55c-.29-.14-.48-.42-.52-.74v-74.39c.02-33.12 26.89-59.96 60.01-59.94 14.01 0 27.57 4.92 38.34 13.88-.49.26-1.33.73-1.89 1.07l-63.72 36.8c-3.26 1.85-5.26 5.31-5.24 9.06l-.04 89.79zm14.63-31.54 34.65-20.01 34.65 20v40.01l-34.65 20-34.65-20z"/>
                  </svg>
                  ChatGPT
                </button>
                <button
                  class="ac-platform-tab"
                  :class="{ active: acPlatformView === 'grok' }"
                  :disabled="!acAvailablePlatforms.has('grok')"
                  @click="acPlatformView = 'grok'"
                >
                  <svg class="ac-tab-logo" viewBox="0 0 34 33" fill="currentColor">
                    <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436"/>
                    <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341"/>
                  </svg>
                  Grok
                </button>
                <button
                  class="ac-platform-tab"
                  :class="{ active: acPlatformView === 'gemini' }"
                  :disabled="!acAvailablePlatforms.has('gemini')"
                  @click="acPlatformView = 'gemini'"
                >
                  <svg class="ac-tab-logo" viewBox="0 0 65 65" fill="currentColor">
                    <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
                  </svg>
                  Gemini
                </button>
              </div>

              <div v-if="activeAcCaResult?.summary" class="grid gap-4">
                <div class="ac-mention-summary-shell">
                  <!-- Mention Rate (color-coded): uses filtered stats based on selected platform -->
                  <div
                    :class="['ac-mention-rate', 'ac-mention-summary-card', bandClass(acMentionRateBand)]"
                    :style="{ '--ac-rate-fill': acFilteredSummary.mention_rate + '%' }"
                  >
                    <div class="ac-mention-summary-content">
                      <div class="ac-rate-label">{{ selectedAcPlatformMeta ? selectedAcPlatformMeta.label : 'Overall Mention Rate' }}</div>
                      <div class="ac-rate-value"><AnimatedNumber :value="acFilteredSummary.mention_rate" />%</div>
                      <div class="ac-rate-bar" aria-hidden="true">
                        <span :style="{ width: acFilteredSummary.mention_rate + '%' }"></span>
                      </div>
                      <div class="ac-rate-detail">
                        <AnimatedNumber :value="acFilteredSummary.mentioned_count" />/{{ acFilteredSummary.total_prompts }} brand mentions in tracked prompts
                      </div>
                      <div v-if="acFilteredSummary.errored_count > 0" class="ac-rate-detail ac-rate-detail-errored">
                        {{ acFilteredSummary.errored_count }} platform error{{ acFilteredSummary.errored_count === 1 ? '' : 's' }} excluded
                      </div>
                    </div>
                  </div>

                  <template v-if="false">
                  <div
                    v-for="platform in acPromptPlatformList"
                    :key="platform.key"
                    class="prompt-platform-row ac-platform-score-card"
                    :style="{ '--platform-color': platform.color }"
                  >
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
                        <svg v-else-if="platform.key === 'gemini'" class="prompt-platform-logo" viewBox="0 0 65 65" fill="currentColor">
                          <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
                        </svg>
                      </span>
                      <span>{{ platform.label }}</span>
                    </div>
                    <div class="prompt-platform-rate">
                      <span><AnimatedNumber :value="platform.mentionRate" />%</span>
                      <div class="prompt-platform-bar" aria-hidden="true">
                        <span :style="{ width: platform.mentionRate + '%', background: platform.color }"></span>
                      </div>
                    </div>
                    <div class="prompt-platform-metrics">
                      <span><AnimatedNumber :value="platform.mentionedCount" />/{{ platform.totalPrompts }} prompts</span>
                      <span v-if="platform.erroredCount > 0">{{ platform.erroredCount }} errors excluded</span>
                    </div>
                  </div>
                  </template>
                </div>

                <!-- PROMPT PERFORMANCE header: separates KPIs from filter cards -->
                <h4 class="ci-section-h4">Prompt performance <span class="run-timeline-label">(click to filter)</span></h4>

                <!-- Breakdown stats: clickable filter cards -->
                <div class="ac-stat-grid grid grid-cols-4 gap-3">
                  <div
                    :class="[
                      'ac-stat-card',
                      { 'ac-stat-brand-body': acFilteredSummary.brand_in_body_count > 0 },
                      { 'ac-stat-clickable': acFilteredSummary.brand_in_body_count > 0 },
                      { 'ac-stat-selected': acStatFilter === 'brand_in_body' }
                    ]"
                    @click="acFilteredSummary.brand_in_body_count > 0 && toggleAcStatFilter('brand_in_body')"
                  >
                    <div class="ac-stat-value"><AnimatedNumber :value="acFilteredSummary.brand_in_body_count" /></div>
                    <div class="ac-stat-label">Brand in Body</div>
                  </div>
                  <div
                    :class="[
                      'ac-stat-card',
                      { 'ac-stat-brand-citations': (acFilteredSummary.brand_in_citations_count || 0) > 0 },
                      { 'ac-stat-clickable': (acFilteredSummary.brand_in_citations_count || 0) > 0 },
                      { 'ac-stat-selected': acStatFilter === 'brand_in_citations' }
                    ]"
                    @click="(acFilteredSummary.brand_in_citations_count || 0) > 0 && toggleAcStatFilter('brand_in_citations')"
                  >
                    <div class="ac-stat-value"><AnimatedNumber :value="acFilteredSummary.brand_in_citations_count || 0" /></div>
                    <div class="ac-stat-label">Brand in Citations</div>
                  </div>
                  <div
                    :class="[
                      'ac-stat-card',
                      { 'ac-stat-url-citations': acFilteredSummary.url_in_citations_count > 0 },
                      { 'ac-stat-clickable': acFilteredSummary.url_in_citations_count > 0 },
                      { 'ac-stat-selected': acStatFilter === 'url_in_citations' }
                    ]"
                    @click="acFilteredSummary.url_in_citations_count > 0 && toggleAcStatFilter('url_in_citations')"
                  >
                    <div class="ac-stat-value"><AnimatedNumber :value="acFilteredSummary.url_in_citations_count" /></div>
                    <div class="ac-stat-label">Exact URL in Citations</div>
                  </div>
                  <div
                    :class="[
                      'ac-stat-card',
                      { 'ac-stat-domain-citations': acFilteredSummary.domain_in_citations_count > 0 },
                      { 'ac-stat-clickable': acFilteredSummary.domain_in_citations_count > 0 },
                      { 'ac-stat-selected': acStatFilter === 'domain_in_citations' }
                    ]"
                    @click="acFilteredSummary.domain_in_citations_count > 0 && toggleAcStatFilter('domain_in_citations')"
                  >
                    <div class="ac-stat-value"><AnimatedNumber :value="acFilteredSummary.domain_in_citations_count" /></div>
                    <div class="ac-stat-label">Domain in Citations</div>
                  </div>
                </div>

                <!-- Prompt Results: grouped by platform in "All" view -->
                <div v-if="acPlatformView === 'all'" class="grid gap-6">
                  <!-- Perplexity section -->
                  <div v-if="acResultsByPlatform.perplexity.length" class="grid gap-3">
                    <div class="ac-platform-header">
                      <svg class="ac-platform-logo" viewBox="0 0 28 36" fill="none" stroke="currentColor" stroke-miterlimit="10">
                        <path d="M23.566,1.398l-9.495,9.504h9.495V1.398v2.602V1.398Zm-9.496,9.504L4.574,1.398v9.504h9.496Zm-.021-10.902v36m9.517-15.596l-9.495-9.504v13.625l9.495,9.504v-13.625Zm-18.991,0l9.496-9.504v13.625l-9.496,9.504v-13.625ZM.5,10.9v13.57h4.074v-4.066l9.496-9.504H.5Zm13.57,0l9.495,9.504v4.066h4.075v-13.57h-13.57Z"/>
                      </svg>
                      <span>Perplexity</span>
                    </div>
                    <template v-for="(r, i) in acResultsByPlatform.perplexity" :key="'p-'+i">
                      <div :class="['ac-result-card', { 'green-border': r.mentioned, 'errored': acIsErrored(r) }]" :data-ac-result-key="'p-'+i">
                        <div class="ac-result-header" @click="toggleAcResult($event, 'p-'+i)">
                          <span :class="['ac-prompt-badge', acIsErrored(r) ? 'errored' : (r.mentioned ? 'mentioned' : 'not-mentioned')]">
                            {{ acIsErrored(r) ? '⚠' : (r.mentioned ? '✓' : '✗') }}
                          </span>
                          <div class="min-w-0 flex-1">
                            <div class="ac-prompt-text">{{ r.prompt }}</div>
                            <div class="ac-result-tags">
                              <span v-if="r.body_mentions?.brand_mentioned" class="ac-tag">Brand in body</span>
                              <span v-if="r.citation_mentions?.brand_mentioned" class="ac-tag">Brand in citations</span>
                              <span v-if="r.body_mentions?.url_mentioned" class="ac-tag">URL in body</span>
                              <span v-if="r.body_mentions?.domain_mentioned" class="ac-tag">Domain in body</span>
                              <span v-if="r.citation_mentions?.url_mentioned" class="ac-tag">Exact URL in citations</span>
                              <span v-if="r.citation_mentions?.domain_mentioned" class="ac-tag">Domain in citations</span>
                              <span v-if="acIsErrored(r)" class="ac-tag errored">Failed</span>
                              <span v-else-if="!r.mentioned" class="ac-tag muted">Not mentioned</span>
                            </div>
                          </div>
                          <span :class="['ac-result-chevron', { open: expandedAcResultIdx.has('p-'+i) }]">▾</span>
                        </div>
                        <div class="accordion-shell" :class="{ open: expandedAcResultIdx.has('p-'+i) }">
                          <div class="accordion-shell-inner">
                          <div class="ac-result-body" @click.stop>
                            <div v-if="acIsErrored(r)" class="ac-error-card">
                              <AlertTriangle :size="18" class="ac-error-icon" />
                              <div class="ac-error-body">
                                <div class="ac-error-title">{{ acPlatformLabel(r) }} servers returned an error</div>
                                <div class="ac-error-hint">Sleepwalker could not fetch data at this time. This prompt didn't count toward the Mention Rate. Re-run the test to try again.</div>
                              </div>
                            </div>
                            <div v-else class="ac-response-content" v-html="highlightMentions(r.response_text || '', activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '')"></div>
                            <div v-if="r.citations?.length" class="ac-response-citations">
                              <div class="ac-citations-label">Citations:</div>
                              <ul>
                                <li v-for="(cit, ci) in r.citations" :key="ci" v-html="highlightMentions(truncateCitation(cit), activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '', true)"></li>
                              </ul>
                            </div>
                            <SearchTracePanel v-if="!acIsErrored(r)" :trace="r.search_trace" :platform-label="acPlatformLabel(r)" :tracked-url="activeAcCaResult?.url || ''" :tracked-domain="activeAcCaResult?.domain || ''" />
                          </div>
                          </div>
                        </div>
                      </div>
                    </template>
                  </div>

                  <!-- OpenAI section -->
                  <div v-if="acResultsByPlatform.openai.length" class="grid gap-3">
                    <div class="ac-platform-header">
                      <svg class="ac-platform-logo" viewBox="0 0 320 320" fill="currentColor">
                        <path d="m297.06 130.97c7.26-21.79 4.76-45.66-6.85-65.48-17.46-30.4-52.56-46.04-86.84-38.68-15.25-17.18-37.16-26.95-60.13-26.81-35.04-.08-66.13 22.48-76.91 55.82-22.51 4.61-41.94 18.7-53.31 38.67-17.59 30.32-13.58 68.54 9.92 94.54-7.26 21.79-4.76 45.66 6.85 65.48 17.46 30.4 52.56 46.04 86.84 38.68 15.24 17.18 37.16 26.95 60.13 26.8 35.06.09 66.16-22.49 76.94-55.86 22.51-4.61 41.94-18.7 53.31-38.67 17.57-30.32 13.55-68.51-9.94-94.51zm-120.28 168.11c-14.03.02-27.62-4.89-38.39-13.88.49-.26 1.34-.73 1.89-1.07l63.72-36.8c3.26-1.85 5.26-5.32 5.24-9.07v-89.83l26.93 15.55c.29.14.48.42.52.74v74.39c-.04 33.08-26.83 59.9-59.91 59.97zm-128.84-55.03c-7.03-12.14-9.56-26.37-7.15-40.18.47.28 1.3.79 1.89 1.13l63.72 36.8c3.23 1.89 7.23 1.89 10.47 0l77.79-44.92v31.1c.02.32-.13.63-.38.83l-64.41 37.19c-28.69 16.52-65.33 6.7-81.92-21.95zm-16.77-139.09c7-12.16 18.05-21.46 31.21-26.29 0 .55-.03 1.52-.03 2.2v73.61c-.02 3.74 1.98 7.21 5.23 9.06l77.79 44.91-26.93 15.55c-.27.18-.61.21-.91.08l-64.42-37.22c-28.63-16.58-38.45-53.21-21.95-81.89zm221.26 51.49-77.79-44.92 26.93-15.54c.27-.18.61-.21.91-.08l64.42 37.19c28.68 16.57 38.51 53.26 21.94 81.94-7.01 12.14-18.05 21.44-31.2 26.28v-75.81c.03-3.74-1.96-7.2-5.2-9.06zm26.8-40.34c-.47-.29-1.3-.79-1.89-1.13l-63.72-36.8c-3.23-1.89-7.23-1.89-10.47 0l-77.79 44.92v-31.1c-.02-.32.13-.63.38-.83l64.41-37.16c28.69-16.55 65.37-6.7 81.91 22 6.99 12.12 9.52 26.31 7.15 40.1zm-168.51 55.43-26.94-15.55c-.29-.14-.48-.42-.52-.74v-74.39c.02-33.12 26.89-59.96 60.01-59.94 14.01 0 27.57 4.92 38.34 13.88-.49.26-1.33.73-1.89 1.07l-63.72 36.8c-3.26 1.85-5.26 5.31-5.24 9.06l-.04 89.79zm14.63-31.54 34.65-20.01 34.65 20v40.01l-34.65 20-34.65-20z"/>
                      </svg>
                      <span>ChatGPT</span>
                    </div>
                    <template v-for="(r, i) in acResultsByPlatform.openai" :key="'o-'+i">
                      <div :class="['ac-result-card', { 'green-border': r.mentioned, 'errored': acIsErrored(r) }]" :data-ac-result-key="'o-'+i">
                        <div class="ac-result-header" @click="toggleAcResult($event, 'o-'+i)">
                          <span :class="['ac-prompt-badge', acIsErrored(r) ? 'errored' : (r.mentioned ? 'mentioned' : 'not-mentioned')]">
                            {{ acIsErrored(r) ? '⚠' : (r.mentioned ? '✓' : '✗') }}
                          </span>
                          <div class="min-w-0 flex-1">
                            <div class="ac-prompt-text">{{ r.prompt }}</div>
                            <div class="ac-result-tags">
                              <span v-if="r.body_mentions?.brand_mentioned" class="ac-tag">Brand in body</span>
                              <span v-if="r.citation_mentions?.brand_mentioned" class="ac-tag">Brand in citations</span>
                              <span v-if="r.body_mentions?.url_mentioned" class="ac-tag">URL in body</span>
                              <span v-if="r.body_mentions?.domain_mentioned" class="ac-tag">Domain in body</span>
                              <span v-if="r.citation_mentions?.url_mentioned" class="ac-tag">Exact URL in citations</span>
                              <span v-if="r.citation_mentions?.domain_mentioned" class="ac-tag">Domain in citations</span>
                              <span v-if="acIsErrored(r)" class="ac-tag errored">Failed</span>
                              <span v-else-if="!r.mentioned" class="ac-tag muted">Not mentioned</span>
                            </div>
                          </div>
                          <span :class="['ac-result-chevron', { open: expandedAcResultIdx.has('o-'+i) }]">▾</span>
                        </div>
                        <div class="accordion-shell" :class="{ open: expandedAcResultIdx.has('o-'+i) }">
                          <div class="accordion-shell-inner">
                          <div class="ac-result-body" @click.stop>
                            <div v-if="acIsErrored(r)" class="ac-error-card">
                              <AlertTriangle :size="18" class="ac-error-icon" />
                              <div class="ac-error-body">
                                <div class="ac-error-title">{{ acPlatformLabel(r) }} servers returned an error</div>
                                <div class="ac-error-hint">Sleepwalker could not fetch data at this time. This prompt didn't count toward the Mention Rate. Re-run the test to try again.</div>
                              </div>
                            </div>
                            <div v-else class="ac-response-content" v-html="highlightMentions(r.response_text || '', activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '')"></div>
                            <div v-if="r.citations?.length" class="ac-response-citations">
                              <div class="ac-citations-label">Citations:</div>
                              <ul>
                                <li v-for="(cit, ci) in r.citations" :key="ci" v-html="highlightMentions(truncateCitation(cit), activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '', true)"></li>
                              </ul>
                            </div>
                            <SearchTracePanel v-if="!acIsErrored(r)" :trace="r.search_trace" :platform-label="acPlatformLabel(r)" :tracked-url="activeAcCaResult?.url || ''" :tracked-domain="activeAcCaResult?.domain || ''" />
                          </div>
                          </div>
                        </div>
                      </div>
                    </template>
                  </div>

                  <!-- Grok section -->
                  <div v-if="acResultsByPlatform.grok.length" class="grid gap-3">
                    <div class="ac-platform-header">
                      <svg class="ac-platform-logo" viewBox="0 0 34 33" fill="currentColor">
                        <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436"/>
                        <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341"/>
                      </svg>
                      <span>Grok</span>
                    </div>
                    <template v-for="(r, i) in acResultsByPlatform.grok" :key="'g-'+i">
                      <div :class="['ac-result-card', { 'green-border': r.mentioned, 'errored': acIsErrored(r) }]" :data-ac-result-key="'g-'+i">
                        <div class="ac-result-header" @click="toggleAcResult($event, 'g-'+i)">
                          <span :class="['ac-prompt-badge', acIsErrored(r) ? 'errored' : (r.mentioned ? 'mentioned' : 'not-mentioned')]">
                            {{ acIsErrored(r) ? '⚠' : (r.mentioned ? '✓' : '✗') }}
                          </span>
                          <div class="min-w-0 flex-1">
                            <div class="ac-prompt-text">{{ r.prompt }}</div>
                            <div class="ac-result-tags">
                              <span v-if="r.body_mentions?.brand_mentioned" class="ac-tag">Brand in body</span>
                              <span v-if="r.citation_mentions?.brand_mentioned" class="ac-tag">Brand in citations</span>
                              <span v-if="r.body_mentions?.url_mentioned" class="ac-tag">URL in body</span>
                              <span v-if="r.body_mentions?.domain_mentioned" class="ac-tag">Domain in body</span>
                              <span v-if="r.citation_mentions?.url_mentioned" class="ac-tag">Exact URL in citations</span>
                              <span v-if="r.citation_mentions?.domain_mentioned" class="ac-tag">Domain in citations</span>
                              <span v-if="acIsErrored(r)" class="ac-tag errored">Failed</span>
                              <span v-else-if="!r.mentioned" class="ac-tag muted">Not mentioned</span>
                            </div>
                          </div>
                          <span :class="['ac-result-chevron', { open: expandedAcResultIdx.has('g-'+i) }]">▾</span>
                        </div>
                        <div class="accordion-shell" :class="{ open: expandedAcResultIdx.has('g-'+i) }">
                          <div class="accordion-shell-inner">
                          <div class="ac-result-body" @click.stop>
                            <div v-if="acIsErrored(r)" class="ac-error-card">
                              <AlertTriangle :size="18" class="ac-error-icon" />
                              <div class="ac-error-body">
                                <div class="ac-error-title">{{ acPlatformLabel(r) }} servers returned an error</div>
                                <div class="ac-error-hint">Sleepwalker could not fetch data at this time. This prompt didn't count toward the Mention Rate. Re-run the test to try again.</div>
                              </div>
                            </div>
                            <div v-else class="ac-response-content" v-html="highlightMentions(r.response_text || '', activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '')"></div>
                            <div v-if="r.citations?.length" class="ac-response-citations">
                              <div class="ac-citations-label">Citations:</div>
                              <ul>
                                <li v-for="(cit, ci) in r.citations" :key="ci" v-html="highlightMentions(truncateCitation(cit), activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '', true)"></li>
                              </ul>
                            </div>
                            <SearchTracePanel v-if="!acIsErrored(r)" :trace="r.search_trace" :platform-label="acPlatformLabel(r)" :tracked-url="activeAcCaResult?.url || ''" :tracked-domain="activeAcCaResult?.domain || ''" />
                          </div>
                          </div>
                        </div>
                      </div>
                    </template>
                  </div>

                  <!-- Gemini section -->
                  <div v-if="acResultsByPlatform.gemini.length" class="grid gap-3">
                    <div class="ac-platform-header">
                      <svg class="ac-platform-logo" viewBox="0 0 65 65" fill="currentColor">
                        <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
                      </svg>
                      <span>Gemini</span>
                    </div>
                    <template v-for="(r, i) in acResultsByPlatform.gemini" :key="'gm-'+i">
                      <div :class="['ac-result-card', { 'green-border': r.mentioned, 'errored': acIsErrored(r) }]" :data-ac-result-key="'gm-'+i">
                        <div class="ac-result-header" @click="toggleAcResult($event, 'gm-'+i)">
                          <span :class="['ac-prompt-badge', acIsErrored(r) ? 'errored' : (r.mentioned ? 'mentioned' : 'not-mentioned')]">
                            {{ acIsErrored(r) ? '⚠' : (r.mentioned ? '✓' : '✗') }}
                          </span>
                          <div class="min-w-0 flex-1">
                            <div class="ac-prompt-text">{{ r.prompt }}</div>
                            <div class="ac-result-tags">
                              <span v-if="r.body_mentions?.brand_mentioned" class="ac-tag">Brand in body</span>
                              <span v-if="r.citation_mentions?.brand_mentioned" class="ac-tag">Brand in citations</span>
                              <span v-if="r.body_mentions?.url_mentioned" class="ac-tag">URL in body</span>
                              <span v-if="r.body_mentions?.domain_mentioned" class="ac-tag">Domain in body</span>
                              <span v-if="r.citation_mentions?.url_mentioned" class="ac-tag">Exact URL in citations</span>
                              <span v-if="r.citation_mentions?.domain_mentioned" class="ac-tag">Domain in citations</span>
                              <span v-if="acIsErrored(r)" class="ac-tag errored">Failed</span>
                              <span v-else-if="!r.mentioned" class="ac-tag muted">Not mentioned</span>
                            </div>
                          </div>
                          <span :class="['ac-result-chevron', { open: expandedAcResultIdx.has('gm-'+i) }]">▾</span>
                        </div>
                        <div class="accordion-shell" :class="{ open: expandedAcResultIdx.has('gm-'+i) }">
                          <div class="accordion-shell-inner">
                          <div class="ac-result-body" @click.stop>
                            <div v-if="acIsErrored(r)" class="ac-error-card">
                              <AlertTriangle :size="18" class="ac-error-icon" />
                              <div class="ac-error-body">
                                <div class="ac-error-title">{{ acPlatformLabel(r) }} servers returned an error</div>
                                <div class="ac-error-hint">Sleepwalker could not fetch data at this time. This prompt didn't count toward the Mention Rate. Re-run the test to try again.</div>
                              </div>
                            </div>
                            <div v-else class="ac-response-content" v-html="highlightMentions(r.response_text || '', activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '')"></div>
                            <div v-if="r.citations?.length" class="ac-response-citations">
                              <div class="ac-citations-label">Citations:</div>
                              <ul>
                                <li v-for="(cit, ci) in r.citations" :key="ci" v-html="highlightMentions(truncateCitation(cit), activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '', true)"></li>
                              </ul>
                            </div>
                            <SearchTracePanel v-if="!acIsErrored(r)" :trace="r.search_trace" :platform-label="acPlatformLabel(r)" :tracked-url="activeAcCaResult?.url || ''" :tracked-domain="activeAcCaResult?.domain || ''" />
                          </div>
                          </div>
                        </div>
                      </div>
                    </template>
                  </div>
                </div>

                <!-- Single platform view (Perplexity, OpenAI, Grok, or Gemini) -->
                <div v-else class="grid gap-3">
                  <div class="ac-platform-header">
                    <svg v-if="acPlatformView === 'perplexity'" class="ac-platform-logo" viewBox="0 0 28 36" fill="none" stroke="currentColor" stroke-miterlimit="10">
                      <path d="M23.566,1.398l-9.495,9.504h9.495V1.398v2.602V1.398Zm-9.496,9.504L4.574,1.398v9.504h9.496Zm-.021-10.902v36m9.517-15.596l-9.495-9.504v13.625l9.495,9.504v-13.625Zm-18.991,0l9.496-9.504v13.625l-9.496,9.504v-13.625ZM.5,10.9v13.57h4.074v-4.066l9.496-9.504H.5Zm13.57,0l9.495,9.504v4.066h4.075v-13.57h-13.57Z"/>
                    </svg>
                    <svg v-else-if="acPlatformView === 'openai'" class="ac-platform-logo" viewBox="0 0 320 320" fill="currentColor">
                      <path d="m297.06 130.97c7.26-21.79 4.76-45.66-6.85-65.48-17.46-30.4-52.56-46.04-86.84-38.68-15.25-17.18-37.16-26.95-60.13-26.81-35.04-.08-66.13 22.48-76.91 55.82-22.51 4.61-41.94 18.7-53.31 38.67-17.59 30.32-13.58 68.54 9.92 94.54-7.26 21.79-4.76 45.66 6.85 65.48 17.46 30.4 52.56 46.04 86.84 38.68 15.24 17.18 37.16 26.95 60.13 26.8 35.06.09 66.16-22.49 76.94-55.86 22.51-4.61 41.94-18.7 53.31-38.67 17.57-30.32 13.55-68.51-9.94-94.51zm-120.28 168.11c-14.03.02-27.62-4.89-38.39-13.88.49-.26 1.34-.73 1.89-1.07l63.72-36.8c3.26-1.85 5.26-5.32 5.24-9.07v-89.83l26.93 15.55c.29.14.48.42.52.74v74.39c-.04 33.08-26.83 59.9-59.91 59.97zm-128.84-55.03c-7.03-12.14-9.56-26.37-7.15-40.18.47.28 1.3.79 1.89 1.13l63.72 36.8c3.23 1.89 7.23 1.89 10.47 0l77.79-44.92v31.1c.02.32-.13.63-.38.83l-64.41 37.19c-28.69 16.52-65.33 6.7-81.92-21.95zm-16.77-139.09c7-12.16 18.05-21.46 31.21-26.29 0 .55-.03 1.52-.03 2.2v73.61c-.02 3.74 1.98 7.21 5.23 9.06l77.79 44.91-26.93 15.55c-.27.18-.61.21-.91.08l-64.42-37.22c-28.63-16.58-38.45-53.21-21.95-81.89zm221.26 51.49-77.79-44.92 26.93-15.54c.27-.18.61-.21.91-.08l64.42 37.19c28.68 16.57 38.51 53.26 21.94 81.94-7.01 12.14-18.05 21.44-31.2 26.28v-75.81c.03-3.74-1.96-7.2-5.2-9.06zm26.8-40.34c-.47-.29-1.3-.79-1.89-1.13l-63.72-36.8c-3.23-1.89-7.23-1.89-10.47 0l-77.79 44.92v-31.1c-.02-.32.13-.63.38-.83l64.41-37.16c28.69-16.55 65.37-6.7 81.91 22 6.99 12.12 9.52 26.31 7.15 40.1zm-168.51 55.43-26.94-15.55c-.29-.14-.48-.42-.52-.74v-74.39c.02-33.12 26.89-59.96 60.01-59.94 14.01 0 27.57 4.92 38.34 13.88-.49.26-1.33.73-1.89 1.07l-63.72 36.8c-3.26 1.85-5.26 5.31-5.24 9.06l-.04 89.79zm14.63-31.54 34.65-20.01 34.65 20v40.01l-34.65 20-34.65-20z"/>
                    </svg>
                    <svg v-else-if="acPlatformView === 'grok'" class="ac-platform-logo" viewBox="0 0 34 33" fill="currentColor">
                      <path d="M13.2371 21.0407L24.3186 12.8506C24.8619 12.4491 25.6384 12.6057 25.8973 13.2294C27.2597 16.5185 26.651 20.4712 23.9403 23.1851C21.2297 25.8989 17.4581 26.4941 14.0108 25.1386L10.2449 26.8843C15.6463 30.5806 22.2053 29.6665 26.304 25.5601C29.5551 22.3051 30.562 17.8683 29.6205 13.8673L29.629 13.8758C28.2637 7.99809 29.9647 5.64871 33.449 0.844576C33.5314 0.730667 33.6139 0.616757 33.6964 0.5L29.1113 5.09055V5.07631L13.2343 21.0436"/>
                      <path d="M10.9503 23.0313C7.07343 19.3235 7.74185 13.5853 11.0498 10.2763C13.4959 7.82722 17.5036 6.82767 21.0021 8.2971L24.7595 6.55998C24.0826 6.07017 23.215 5.54334 22.2195 5.17313C17.7198 3.31926 12.3326 4.24192 8.67479 7.90126C5.15635 11.4239 4.0499 16.8403 5.94992 21.4622C7.36924 24.9165 5.04257 27.3598 2.69884 29.826C1.86829 30.7002 1.0349 31.5745 0.36364 32.5L10.9474 23.0341"/>
                    </svg>
                    <svg v-else-if="acPlatformView === 'gemini'" class="ac-platform-logo" viewBox="0 0 65 65" fill="currentColor">
                      <path d="M57.8647 29.0109C52.865 26.8587 48.4905 23.9061 44.7393 20.1567C40.99 16.4074 38.0373 12.031 35.8851 7.03132C35.0589 5.11516 34.395 3.14552 33.886 1.12608C33.72 0.465846 33.128 0.00109863 32.4475 0.00109863C31.7669 0.00109863 31.1749 0.465846 31.009 1.12608C30.4999 3.14552 29.836 5.11332 29.0098 7.03132C26.8576 12.031 23.905 16.4074 20.1556 20.1567C16.4063 23.9061 12.0299 26.8587 7.03022 29.0109C5.11406 29.8371 3.14442 30.501 1.12498 31.0101C0.464747 31.176 0 31.768 0 32.4486C0 33.1291 0.464747 33.7211 1.12498 33.8871C3.14442 34.3961 5.11222 35.06 7.03022 35.8862C12.0299 38.0384 16.4045 40.9911 20.1556 44.7404C23.9068 48.4897 26.8576 52.8661 29.0098 57.8658C29.836 59.782 30.4999 61.7516 31.009 63.771C31.1749 64.4313 31.7669 64.896 32.4475 64.896C33.128 64.896 33.72 64.4313 33.886 63.771C34.395 61.7516 35.0589 59.7838 35.8851 57.8658C38.0373 52.8661 40.99 48.4916 44.7393 44.7404C48.4886 40.9911 52.865 38.0384 57.8647 35.8862C59.7809 35.06 61.7505 34.3961 63.7699 33.8871C64.4302 33.7211 64.8949 33.1291 64.8949 32.4486C64.8949 31.768 64.4302 31.176 63.7699 31.0101C61.7505 30.501 59.7827 29.8371 57.8647 29.0109Z"/>
                    </svg>
                    <span>{{ acPlatformView === 'perplexity' ? 'Perplexity' : acPlatformView === 'openai' ? 'ChatGPT' : acPlatformView === 'grok' ? 'Grok' : 'Gemini' }}</span>
                  </div>
                  <template v-for="(r, i) in acFilteredResults" :key="i">
                    <div :class="['ac-result-card', { 'green-border': r.mentioned, 'errored': acIsErrored(r) }]" :data-ac-result-key="i">
                      <div class="ac-result-header" @click="toggleAcResult($event, i)">
                        <span :class="['ac-prompt-badge', acIsErrored(r) ? 'errored' : (r.mentioned ? 'mentioned' : 'not-mentioned')]">
                          {{ acIsErrored(r) ? '⚠' : (r.mentioned ? '✓' : '✗') }}
                        </span>
                        <div class="min-w-0 flex-1">
                          <div class="ac-prompt-text">{{ r.prompt }}</div>
                          <div class="ac-result-tags">
                            <span v-if="r.body_mentions?.brand_mentioned" class="ac-tag">Brand in body</span>
                            <span v-if="r.citation_mentions?.brand_mentioned" class="ac-tag">Brand in citations</span>
                            <span v-if="r.body_mentions?.url_mentioned" class="ac-tag">URL in body</span>
                            <span v-if="r.body_mentions?.domain_mentioned" class="ac-tag">Domain in body</span>
                            <span v-if="r.citation_mentions?.url_mentioned" class="ac-tag">Exact URL in citations</span>
                            <span v-if="r.citation_mentions?.domain_mentioned" class="ac-tag">Domain in citations</span>
                            <span v-if="acIsErrored(r)" class="ac-tag errored">Failed</span>
                            <span v-else-if="!r.mentioned" class="ac-tag muted">Not mentioned</span>
                          </div>
                        </div>
                        <span :class="['ac-result-chevron', { open: expandedAcResultIdx.has(i) }]">▾</span>
                      </div>
                      <div class="accordion-shell" :class="{ open: expandedAcResultIdx.has(i) }">
                        <div class="accordion-shell-inner">
                        <div class="ac-result-body" @click.stop>
                          <div v-if="acIsErrored(r)" class="ac-error-card">
                            <AlertTriangle :size="18" class="ac-error-icon" />
                            <div class="ac-error-body">
                              <div class="ac-error-title">{{ acPlatformLabel(r) }} servers returned an error</div>
                              <div class="ac-error-hint">Sleepwalker could not fetch data at this time. This prompt didn't count toward the Mention Rate. Re-run the test to try again.</div>
                            </div>
                          </div>
                          <div v-else class="ac-response-content" v-html="highlightMentions(r.response_text || '', activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '')"></div>
                          <div v-if="r.citations?.length" class="ac-response-citations">
                            <div class="ac-citations-label">Citations:</div>
                            <ul>
                              <li v-for="(cit, ci) in r.citations" :key="ci" v-html="highlightMentions(truncateCitation(cit), activeAcCaResult?.brand_name || '', activeAcCaResult?.url || '', activeAcCaResult?.domain || '', true)"></li>
                            </ul>
                          </div>
                          <SearchTracePanel v-if="!acIsErrored(r)" :trace="r.search_trace" :platform-label="acPlatformLabel(r)" :tracked-url="activeAcCaResult?.url || ''" :tracked-domain="activeAcCaResult?.domain || ''" />
                        </div>
                        </div>
                      </div>
                    </div>
                  </template>
                </div>
              </div>

              <div v-if="activeAcCaResult" class="ac-result-cards-row">
                <!-- Cited Domains: aggregated from all prompts (paginated) -->
                <div v-if="acAllCitedDomains.length" class="ac-cited-domains-card">
                  <div class="ac-cited-domains-header">
                    <svg class="ac-cited-domains-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                      <circle cx="12" cy="12" r="10"/>
                      <path d="M2 12h20M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>
                    </svg>
                    <span>Cited Domains</span>
                    <span class="ac-cited-domains-total">Total: {{ acAllCitedDomains.length }}</span>
                  </div>
                  <div class="ac-cited-domains-list">
                    <div v-for="(item, idx) in acTopCitedDomains" :key="item.domain" class="ac-cited-domain-row">
                      <span class="ac-cited-domain-rank">{{ acCitedDomainsPage * AC_DOMAINS_PER_PAGE + idx + 1 }}</span>
                      <img
                        :src="`https://www.google.com/s2/favicons?domain=${item.domain}&sz=32`"
                        :alt="item.domain"
                        class="ac-cited-domain-favicon"
                      />
                      <span class="ac-cited-domain-name">{{ item.domain }}</span>
                      <span class="ac-cited-domain-count">{{ item.count }}</span>
                    </div>
                  </div>
                  <div v-if="acCitedDomainsTotalPages > 1" class="ac-cited-domains-pagination">
                    <button class="ac-domains-page-btn" :disabled="acCitedDomainsPage === 0" @click="acCitedDomainsPage--">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
                    </button>
                    <span class="ac-domains-page-info">{{ acCitedDomainsPage + 1 }} / {{ acCitedDomainsTotalPages }}</span>
                    <button class="ac-domains-page-btn" :disabled="acCitedDomainsPage >= acCitedDomainsTotalPages - 1" @click="acCitedDomainsPage++">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 18l6-6-6-6"/></svg>
                    </button>
                  </div>
                </div>

                <!-- Competitor Mentions: if competitors were tracked -->
                <div v-if="acCompetitorStats && Object.keys(acCompetitorStats).length" class="ac-competitor-card">
                  <div class="ac-competitor-header">
                    <svg class="ac-competitor-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
                      <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/>
                      <circle cx="9" cy="7" r="4"/>
                      <path d="M23 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>
                    </svg>
                    <span>Competitor Mentions</span>
                    <span class="ac-competitor-total">Total: {{ acCompetitorsTracked.length }}</span>
                  </div>
                  <div class="ac-competitor-list">
                    <div v-for="(comp, idx) in acPaginatedCompetitorsTracked" :key="comp" class="ac-competitor-row">
                      <span class="ac-competitor-rank">{{ acCompetitorsPage * AC_COMPETITORS_PER_PAGE + idx + 1 }}</span>
                      <span class="ac-competitor-name">{{ comp }}</span>
                      <div class="ac-competitor-stats">
                        <span class="recent-status-pill" :class="'pill-ci-' + (visibilityRateToBand(getCompetitorMentionRate(comp)) || 'weak').toLowerCase()">
                          {{ getCompetitorMentionRate(comp) }}%
                        </span>
                        <span class="ac-competitor-stat" :class="{ 'has-mentions-green': (acCompetitorStats[comp]?.in_body ?? 0) > 0 }">
                          <span class="ac-stat-number">{{ acCompetitorStats[comp]?.in_body ?? 0 }}</span><span class="ac-stat-desktop-label"> in response</span><span class="ac-stat-mobile-label">Responses</span>
                        </span>
                        <span class="ac-competitor-stat" :class="{ 'has-mentions-blue': (acCompetitorStats[comp]?.in_citations ?? 0) > 0 }">
                          <span class="ac-stat-number">{{ acCompetitorStats[comp]?.in_citations ?? 0 }}</span><span class="ac-stat-desktop-label"> in citations</span><span class="ac-stat-mobile-label">Citations</span>
                        </span>
                      </div>
                    </div>
                  </div>
                  <div v-if="acCompetitorsTotalPages > 1" class="ac-cited-domains-pagination">
                    <button class="ac-domains-page-btn" :disabled="acCompetitorsPage === 0" @click="acCompetitorsPage--">
                      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M15 18l-6-6 6-6"/></svg>
                    </button>
                    <span class="ac-domains-page-info">{{ acCompetitorsPage + 1 }} / {{ acCompetitorsTotalPages }}</span>
                    <button class="ac-domains-page-btn" :disabled="acCompetitorsPage >= acCompetitorsTotalPages - 1" @click="acCompetitorsPage++">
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
                    <div class="ac-result-empty-title">No competitors tracked yet</div>
                    <p>Add competitors in your next AI Visibility test to see how often they appear in responses and citations alongside your brand.</p>
                  </div>
                </div>
              </div>

              <!-- AC → CI Bridge (temporarily hidden)
              <div class="grid gap-3">
                <div class="flex items-center justify-between gap-2">
                  <div>
                    <h4 class="ci-section-h4">Content analysis</h4>
                    <p class="text-[13px] text-text-muted mt-1">Deep-dive into how this page ranks for AI-discovered trends</p>
                  </div>
                  <button class="track-in-ci-btn" @click="trackInCI" title="Analyze content for these prompts">
                    <TrendingUp :size="14" />
                    <span>Analyse Page</span>
                  </button>
                </div>
              </div>
              -->

              <div v-if="!testResult.ca_result?.summary" class="text-sm text-text-muted py-4">{{ testResult.explanation }}</div>

              <p v-if="acRunDetailsLine" class="ac-run-details">{{ acRunDetailsLine }}</p>
            </div>

            <!-- Content Intelligence report -->
            <div v-else class="result-report result-report-ci grid gap-6 pt-0 pb-2">
              <!-- CI Historical Timeline (always 5 slots): clickable to switch between runs -->
              <div class="result-history-card grid gap-3">
                <h4 class="ci-section-h4">Content score <span class="run-timeline-label">(last 5 runs, click to view)</span></h4>
                <div class="run-timeline flex items-start">
                  <template v-for="(entry, idx) in ciTimelineSlots" :key="idx">
                    <div
                      class="flex flex-col items-center gap-2 min-w-12"
                      :class="{ 'cursor-pointer': entry.filled }"
                      @click="entry.filled && (selectedCiHistoryIndex = idx)"
                    >
                      <div class="flex items-center justify-center shrink-0" :title="entry.filled ? (entry.overall_band === 'denied' ? 'Denied' : entry.overall_band === 'site_error' ? 'Site Error' : getDisplayBand(entry.overall_band, entry.overall_score) || 'Unknown') : 'No run yet'">
                        <template v-if="entry.filled">
                          <ShieldX v-if="entry.overall_band === 'denied'" :size="18" class="text-denied" />
                          <AlertTriangle v-else-if="entry.overall_band === 'site_error'" :size="18" class="text-site-error" />
                          <span v-else class="timeline-pill" :class="[bandClass(getDisplayBand(entry.overall_band, entry.overall_score)), { 'timeline-pill-selected-ci': idx === selectedCiHistoryIndex }]">
                            {{ bandLetter(getDisplayBand(entry.overall_band, entry.overall_score)) }}
                          </span>
                        </template>
                        <span v-else class="timeline-pill timeline-pill-empty">-</span>
                      </div>
                      <span v-if="entry.filled" class="text-[11px] text-text-muted whitespace-nowrap">{{ formatShortDate(entry.date) }}</span>
                      <span v-else class="text-[11px] text-text-muted">&nbsp;</span>
                    </div>
                    <div v-if="idx < 4" class="run-timeline-connector ci-connector" />
                  </template>
                </div>
              </div>

              <!-- Denied / Site Error: no analysis to show -->
              <div v-if="activeCiResult?.overall_band === 'denied' || activeCiResult?.overall_band === 'site_error'" class="grid gap-6">
                <div :class="['tm-summary-card', activeCiResult?.overall_band === 'denied' ? 'tm-denied' : 'tm-site_error']">
                  <div class="flex items-start justify-between gap-4 max-md:flex-col">
                    <div class="grid gap-2">
                      <p class="tm-eyebrow">Content Intelligence</p>
                      <div class="text-lg font-semibold text-text-primary">{{ activeCiResult?.overall_band === 'denied' ? 'Access Denied' : 'Site Error' }}</div>
                      <p class="m-0 text-sm leading-relaxed text-text-secondary">
                        {{ activeCiResult?.overall_band === 'denied'
                          ? 'Your website blocked Sleepwalker from analyzing this page.'
                          : 'Content analysis cannot be performed on this page.' }}
                      </p>
                    </div>
                    <div :class="['tm-status-pill', activeCiResult?.overall_band === 'denied' ? 'tm-denied' : 'tm-site_error']">
                      <ShieldX v-if="activeCiResult?.overall_band === 'denied'" :size="16" />
                      <AlertTriangle v-else :size="16" />
                      <span>{{ activeCiResult?.overall_band === 'denied' ? 'Denied' : 'Site Error' }}</span>
                    </div>
                  </div>
                </div>

                <div class="tm-card">
                  <h4>Details</h4>
                  <p class="tm-card-copy">{{ activeCiResult?.explanation }}</p>
                  <p v-if="activeCiResult?.overall_band === 'denied'" class="tm-card-copy mt-3">
                    To enable Content Intelligence, allow requests from your Sleepwalker engine in the site's firewall or bot protection settings.
                  </p>
                </div>
              </div>
              <!-- Overall Band -->
              <div
                v-else-if="activeCiResult?.overall_score != null"
                :class="['ci-score-card', bandClass(getDisplayBand(activeCiResult?.overall_band, activeCiResult?.overall_score))]"
              >
                <div class="ci-score-card-eyebrow">Content Score</div>
                <div class="ci-score-main">
                  <span class="ci-score-value ci-score-band-value">{{ getDisplayBand(activeCiResult?.overall_band, activeCiResult?.overall_score) }}</span>
                  <span
                    v-if="getOverallBandChangeDirection() && getOverallBandChangeDirection() !== 'same'"
                    class="delta-badge"
                    :class="`delta-${getOverallBandChangeDirection()}`"
                    :title="getOverallBandChangeLabel()"
                  >
                    <TrendingUp v-if="getOverallBandChangeDirection() === 'up'" :size="13" />
                    <TrendingDown v-else :size="13" />
                  </span>
                </div>
                <p v-if="activeCiResult?.ca_result?.scores?.scope" class="ci-score-label">{{ activeCiResult.ca_result.scores.scope }}</p>
              </div>

              <!-- Page Type & Industry -->
              <div v-if="activeCiResult?.ca_result?.scores?.page_type || activeCiResult?.ca_result?.trends?.industry" class="flex items-center flex-wrap gap-2 text-[13px] leading-relaxed">
                <span v-if="activeCiResult?.ca_result?.scores?.page_type" class="inline-flex items-baseline gap-1">
                  <span class="text-text-muted">Page type</span>
                  <span class="text-text-primary font-semibold capitalize">{{ activeCiResult.ca_result.scores.page_type.replace('_', ' ') }}</span>
                </span>
                <span v-if="activeCiResult?.ca_result?.scores?.page_type && activeCiResult?.ca_result?.trends?.industry" class="text-text-muted mx-0.5">·</span>
                <span v-if="activeCiResult?.ca_result?.trends?.industry" class="inline-flex items-baseline gap-1">
                  <span class="text-text-muted">Industry</span>
                  <span class="text-text-primary font-semibold capitalize">{{ activeCiResult.ca_result.trends.industry }}</span>
                </span>
              </div>

              <!-- Sufficiency & Freshness -->
              <div v-if="activeCiResult?.ca_result?.scores" class="grid grid-cols-2 gap-4 max-md:grid-cols-1">
                <div v-if="activeCiResult.ca_result.scores.sufficiency?.score != null" class="ci-dimension ci-highlight">
                  <div class="flex justify-between items-center mb-2">
                    <span class="dim-label">Content Depth</span>
                    <span :class="['dim-score', bandClass(scoreToBand(activeCiResult.ca_result.scores.sufficiency.score))]">
                      {{ scoreToBand(activeCiResult.ca_result.scores.sufficiency.score) }}
                    </span>
                  </div>
                  <div v-if="activeCiResult.ca_result.scores.sufficiency.reasoning" class="dim-detail">{{ formatReasoning(activeCiResult.ca_result.scores.sufficiency.reasoning) }}</div>
                </div>
                <div v-if="activeCiResult.ca_result.scores.freshness?.score != null" class="ci-dimension ci-highlight">
                  <div class="flex justify-between items-center mb-2">
                    <span class="dim-label">Content Freshness</span>
                    <span :class="['dim-score', bandClass(scoreToBand(activeCiResult.ca_result.scores.freshness.score))]">
                      {{ scoreToBand(activeCiResult.ca_result.scores.freshness.score) }}
                    </span>
                  </div>
                  <div v-if="activeCiResult.ca_result.scores.freshness.reasoning" class="dim-detail">{{ formatReasoning(activeCiResult.ca_result.scores.freshness.reasoning) }}</div>
                </div>
              </div>

              <!-- Recommendations -->
              <div v-if="activeCiResult?.ca_result?.scores?.top_recommendations?.length" class="ci-dimension ci-recommendations-card ci-highlight" data-ci-recommendations-card="true">
                <div class="flex justify-between items-center mb-3">
                  <span class="dim-label">Recommendations</span>
                </div>
                <ul class="ci-recommendations">
                  <li v-for="(rec, i) in activeCiResult.ca_result.scores.top_recommendations" :key="'r'+i">
                    {{ rec }}
                  </li>
                </ul>
              </div>

              <!-- Matching AI Prompts (AI visibility opportunities) - ABOVE trends -->
              <div v-if="activeCiResult?.ca_result?.prompt_satisfaction?.length" class="ci-section-frame">
                <div class="flex items-start justify-between gap-2 mb-3">
                  <div>
                    <h4 class="ci-section-h4">Matching AI prompts</h4>
                    <p class="text-[13px] text-text-muted mt-1">How this page could appear in AI responses</p>
                  </div>
                  <button
                    :class="['track-in-ac-btn', { 'is-locked': isLockedFromRunning }]"
                    :disabled="isLockedFromRunning"
                    @click="trackInAC"
                    :title="isLockedFromRunning ? 'Add credits to run new analysis' : 'Track these prompts in AI Citations'"
                  >
                    <Radar :size="14" />
                    <span>Start Tracking</span>
                  </button>
                </div>
                <div class="grid gap-2">
                  <div v-for="(item, i) in activeCiResult.ca_result.prompt_satisfaction" :key="'ps'+i" class="ci-trend-card">
                    <div class="prompt-card-header" @click="togglePrompt($event, Number(i))">
                      <span class="trend-name">{{ item.prompt }}</span>
                      <span class="trend-chevron" :class="{ open: isPromptExpanded(Number(i)) }">▾</span>
                    </div>
                    <div class="accordion-shell" :class="{ open: isPromptExpanded(Number(i)) }">
                      <div class="accordion-shell-inner">
                      <div class="trend-card-body">
                        <div v-if="item.match_reason" class="prompt-match-reason">{{ item.match_reason }}</div>
                        <div v-if="item.gap" class="trend-section">
                          <span class="trend-pill trend-pill-gap">Gap</span>
                          <p class="trend-section-text">{{ item.gap }}</p>
                        </div>
                        <div v-if="item.action" class="trend-section">
                          <span class="trend-pill trend-pill-action">Action</span>
                          <p class="trend-section-text">{{ item.action }}</p>
                        </div>
                      </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

              <!-- Recent Content Trends (strategic opportunities) -->
              <div v-if="activeCiResult?.ca_result?.scores?.trend_scores?.length" class="ci-section-frame">
                <div class="mb-3">
                  <h4 class="ci-section-h4">Recent content trends</h4>
                  <p class="text-[13px] text-text-muted mt-1">How this page aligns with current industry trends</p>
                </div>
                <div class="grid gap-2">
                  <div v-for="(trend, i) in activeCiResult.ca_result.scores.trend_scores" :key="'t'+i" class="ci-trend-card" :class="{ 'trend-new': isNewMeaningfulTrend(trend.canonical_id) }" :data-ci-trend-key="`trend-${i}`">
                    <div class="trend-card-header" @click="toggleTrend($event, Number(i))">
                      <span v-if="isNewMeaningfulTrend(trend.canonical_id)" class="new-badge"><Sparkles :size="11" /> NEW</span>
                      <span class="trend-name">{{ trend.topic }}</span>
                      <span class="trend-chevron" :class="{ open: isTrendExpanded(Number(i)) }">▾</span>
                    </div>
                    <div class="accordion-shell" :class="{ open: isTrendExpanded(Number(i)) }">
                      <div class="accordion-shell-inner">
                      <div class="trend-card-body">
                        <div v-if="findTrendDescription(trend.topic)" class="trend-description">{{ findTrendDescription(trend.topic) }}</div>
                        <div v-if="trend.gap" class="trend-section">
                          <span class="trend-pill trend-pill-gap">Gap</span>
                          <p class="trend-section-text">{{ trend.gap }}</p>
                        </div>
                        <div v-if="trend.recommendation" class="trend-section">
                          <span class="trend-pill trend-pill-action">Action</span>
                          <p class="trend-section-text">{{ trend.recommendation }}</p>
                        </div>
                      </div>
                      </div>
                    </div>
                  </div>
                </div>
              </div>

            </div>
          </div>
          </div>

          <!-- CI Running Animation -->
          <div v-else-if="selectedTest.status === 'running' && selectedTest.testType === 'content_intelligence'" class="running-workflow ci-workflow">
            <div class="workflow-header">
              <div class="workflow-pulse ci-pulse"></div>
              <div class="workflow-header-text">
                <span class="workflow-title">Analyzing Content...</span>
                <span v-if="ciRunMetaText" class="workflow-meta">{{ ciRunMetaText }}</span>
              </div>
            </div>
            <div class="workflow-steps">
              <div class="workflow-step active">
                <div class="step-icon ci-icon"><Globe :size="16" /></div>
                <div class="step-content">
                  <span class="step-label">Crawling page</span>
                  <span class="step-desc">Extracting context</span>
                </div>
              </div>
              <div class="workflow-connector ci-connector"></div>
              <div class="workflow-step active">
                <div class="step-icon ci-icon"><Search :size="16" /></div>
                <div class="step-content">
                  <span class="step-label">Scoring signals</span>
                  <span class="step-desc">Evaluating page content</span>
                </div>
              </div>
              <div class="workflow-connector ci-connector"></div>
              <div class="workflow-step pending">
                <div class="step-icon"><Sparkles :size="16" /></div>
                <div class="step-content">
                  <span class="step-label">Generating report</span>
                  <span class="step-desc">Building recommendations</span>
                </div>
              </div>
            </div>
          </div>

          <!-- AC Running Animation -->
          <div v-else-if="selectedTest.status === 'running' && selectedTest.testType === 'ai_citations'" class="running-workflow ac-workflow">
            <div class="workflow-header">
              <div class="workflow-pulse ac-pulse"></div>
              <div class="workflow-header-text">
                <span class="workflow-title">{{ acRunWorkloadText }}</span>
                <span v-if="acRunMetaText" class="workflow-meta">{{ acRunMetaText }}</span>
              </div>
            </div>
            <div class="workflow-steps">
              <div class="workflow-step active">
                <div class="step-icon ac-icon"><BotMessageSquare :size="16" /></div>
                <div class="step-content">
                  <span class="step-label">Sending prompts</span>
                  <span class="step-desc">Querying multiple AI platforms</span>
                </div>
              </div>
              <div class="workflow-connector ac-connector"></div>
              <div class="workflow-step active">
                <div class="step-icon ac-icon"><Radar :size="16" /></div>
                <div class="step-content">
                  <span class="step-label">Detecting citations</span>
                  <span class="step-desc">Scanning responses for mentions</span>
                </div>
              </div>
              <div class="workflow-connector ac-connector"></div>
              <div class="workflow-step pending">
                <div class="step-icon"><Clock3 :size="16" /></div>
                <div class="step-content">
                  <span class="step-label">Compiling results</span>
                  <span class="step-desc">Calculating mention rates</span>
                </div>
              </div>
            </div>
          </div>

          <!-- Height-stable placeholder during a test→test switch. selectTest
               clears testResult synchronously and snapshots the previous
               panel height into reservedResultHeight; this div holds the
               layout until the new run lands and v-if="testResult" wins. -->
          <div
            v-else-if="reservedResultHeight"
            :style="{ height: reservedResultHeight + 'px' }"
            aria-hidden="true"
          />

        </div>
      </div>

    </div>

    <!-- CI Help Modal -->
    <CIHelpPanel
      v-if="showCIHelpPanel"
      @close="showCIHelpPanel = false"
    />

    <!-- App Footer -->
    <footer class="app-footer">
      <!-- Provider health indicators (account-wide AI provider status).
           Hover any dot to see the underlying error rate / sample size. -->
      <div class="provider-health-strip" aria-label="AI provider status">
        <span class="provider-health-prefix">Platform status:</span>
        <span
          v-for="p in footerProviderPlatforms"
          :key="p"
          :class="['provider-health-item', `status-${providerHealth.getStatus(p).status}`]"
          :aria-label="providerStatusTooltip(p)"
        >
          <span class="provider-health-dot" aria-hidden="true"></span>
          <span class="provider-health-label">{{ providerHealth.platformLabel(p) }}</span>
          <span class="provider-health-tooltip" role="tooltip">{{ providerStatusTooltip(p) }}</span>
        </span>
      </div>
      <span
        v-if="userProfile"
        :class="['usage-pill', 'footer-credits-pill', { 'over-limit': isCreditBalanceEmpty }]"
      >
        {{ creditBalanceLabel }}
      </span>
    </footer>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import Sidebar from '@/components/sidebar/Sidebar.vue'
import AppNav, { type ConsoleView } from '@/components/navigation/AppNav.vue'
import WelcomeScreen from '@/components/WelcomeScreen.vue'
import InfrastructureOnboarding from '@/components/onboarding/InfrastructureOnboarding.vue'
import CreateForm from '@/components/CreateForm.vue'
import AnimatedNumber from '@/components/AnimatedNumber.vue'
import SearchTracePanel from '@/components/SearchTracePanel.vue'
import ActivityLogs from '@/components/console/ActivityLogs.vue'
import UsagePanel from '@/components/console/UsagePanel.vue'
import McpAccessPanel from '@/components/access/McpAccessPanel.vue'
import ApiAccessPanel from '@/components/access/ApiAccessPanel.vue'
import CliAccessPanel from '@/components/access/CliAccessPanel.vue'
import DocsPanel from '@/components/docs/DocsPanel.vue'

import CIHelpPanel from '@/components/CIHelpPanel.vue'
import AuthScreen from '@/components/AuthScreen.vue'
import UserMenu from '@/components/UserMenu.vue'
import type { ITest, TestType } from '@/types/test/ITest'
import { useProviderHealth, type ProviderId } from '@/composables/useProviderHealth'
import {
  apiKeys,
  apiKeysError,
  apiKeysLoaded,
  clearAccessCredentials,
  mcpTokens,
  mcpTokensError,
  mcpTokensLoaded,
  preloadAccessCredentials,
} from '@/composables/useAccessCredentials'
import { clearUsageSummary, loadUsageSummary } from '@/composables/useUsageSummary'
import {
  clearVisibilityPlatforms,
  configuredVisibilityPlatforms,
  loadVisibilityPlatforms,
} from '@/composables/useVisibilityPlatforms'
import {
	  ShieldX,
	  AlertTriangle,
	  TrendingUp,
	  TrendingDown,
	  Minus,
	  Sparkles,
	  BotMessageSquare,
	  Radar,
	  Globe,
	  Search,
	  Clock3,
	  FileText,
	  Sun,
	  Moon,
	  Eye,
	  EyeOff,
	  ArrowLeft,
	} from 'lucide-vue-next'
import TestHeader from './components/TestView/TestHeader.vue'
import { marked } from 'marked'
import { openLinksInNewTab, sanitizeRenderedHtml } from './lib/aiMarkdown'
import { supabaseAuth, supabaseDb, setAccessToken, getAccessToken, dbTestToITest, MIN_PASSWORD_LENGTH, DB_PROFILE_COLUMNS, type DbTest, type DbRun, type DbProfile } from '@/lib/supabase'
import { fetchEngineJson, getEngineApiBase } from '@/lib/engineApi'
import { getMissingRequiredConfig } from '@/lib/runtimeConfig'
import { creditNumber, formatCreditBalance, formatCredits } from '@/lib/credits'
import { SavedTestCreateError } from '@/lib/savedTests'
import { availablePlatformIds } from '@/lib/visibilityPlatforms'
import { CURRENT_ONBOARDING_VERSION, shouldStartInfrastructureOnboarding } from '@/lib/onboarding'
import { bandClass, bandLetter, bandRank, normalizeBand, scoreToBand, visibilityRateToBand } from '@/lib/ciBands'
import {
  isPublicLoggedOutRoute,
  normalizeConsolePath,
  parseConsoleRoute,
  pathForConsoleView,
  pathForNewTest,
  pathForResult,
  type ConsoleResultType,
  type RoutableConsoleView,
} from '@/lib/consoleRoutes'
import { routeHistoryState, SessionResultRegistry } from '@/lib/consoleNavigation'
import {
  beginUserSession,
  getUserSessionSnapshot,
  invalidateUserSession,
  isUserSessionCurrent,
  type UserSessionSnapshot,
} from '@/lib/sessionState'
import type { User } from '@supabase/supabase-js'

interface TestResult {
	  status: string
	  explanation: string
	  url: string
	  rule: string | null
	  timestamp: string
	  code_snippet?: string
	  // Web/SaaS engine API may also return the server run directory
		  run_dir?: string
		  // Opaque identifier returned by the engine, used for per-run ZIP download
		  run_id?: string
		  // Content Intelligence fields
		  overall_score?: number | null
		  overall_band?: string | null
		  ca_result?: Record<string, any> | null
		}

interface AcPromptFocus {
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

type InfrastructureActivityRunKind = 'saved_test_run' | 'visibility_run' | 'content_run'

interface InfrastructureActivityRun {
  activity_id: string
  kind: InfrastructureActivityRunKind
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

interface VisibilityRunStatusPayload {
  run_id: string
  status: string
  source?: string | null
  created_at?: string | null
  completed_at?: string | null
  url: string
  target_entity: string
  language?: string | null
  country?: string | null
  requested_probe_count?: number | null
  succeeded_probe_count?: number | null
  summary?: Record<string, any> | null
  ca_result?: Record<string, any> | null
  probes?: Array<Record<string, any>>
}

interface ContentRunStatusPayload {
  run_id: string
  status: string
  source?: string | null
  created_at?: string | null
  completed_at?: string | null
  url: string
  language?: string | null
  country?: string | null
  analysis_depth?: string | null
  overall_score?: number | null
  overall_band?: string | null
  explanation?: string | null
  ca_result?: Record<string, any> | null
}

type ResultNavigationTarget =
  | { kind: 'saved_test'; testId: string; focus?: AcPromptFocus | CiDashboardFocus }
  | { kind: 'infrastructure_run'; run: InfrastructureActivityRun }

// Required settings that are missing (shown instead of the app)
const missingConfig = getMissingRequiredConfig()

// Auth state
const isCheckingAuth = ref(true)  // True until we know if user has a session
const isAuthenticated = ref(false)
const currentUser = ref<User | null>(null)

// Profile and credit state
const userProfile = ref<DbProfile | null>(null)
const availableCreditUnits = ref<number | null>(null)
const profileLoadError = ref('')

// Onboarding state
const onboardingSessionActive = ref(false)
const onboardingSaving = ref(false)
const onboardingSaveError = ref('')
const workspaceSetupRetrying = ref(false)

// Theme state (dark/light)
const theme = ref<'dark' | 'light'>(
  (localStorage.getItem('sleepwalker-theme') as 'dark' | 'light') || 'dark'
)

// Apply theme to document
function applyTheme(t: 'dark' | 'light') {
  document.documentElement.dataset.theme = t === 'light' ? 'light' : ''
  localStorage.setItem('sleepwalker-theme', t)
}

// Toggle theme
function toggleTheme() {
  theme.value = theme.value === 'dark' ? 'light' : 'dark'
  applyTheme(theme.value)
}

// Initialize theme on mount
onMounted(() => {
  applyTheme(theme.value)
})

const creditBalanceLabel = computed(() => {
  return `Credits: ${creditAmountLabel.value}`
})

const creditAmountLabel = computed(() => formatCreditBalance(availableCreditUnits.value))

const activeQuickRunType = computed(() => {
  if (!showCreateForm.value) return null
  if (newTest.value.testType === 'ai_citations' || newTest.value.testType === 'content_intelligence') {
    return newTest.value.testType
  }
  return null
})

const infrastructureViews: ConsoleView[] = [
  'activity_logs',
  'usage',
  'mcp_access',
  'api_access',
  'cli_access',
  'docs',
]

const activeInfrastructureView = computed<ConsoleView | null>(() => {
  if (showCreateForm.value || selectedTest.value) return null
  return infrastructureViews.includes(activeView.value) ? activeView.value : null
})

const isCreditBalanceEmpty = computed(() => availableCreditUnits.value !== null && availableCreditUnits.value <= 0)

// Existing results remain viewable; only new run affordances are gated.
const isLockedFromRunning = computed(() => isCreditBalanceEmpty.value)

// Reactive state
const isInitialLoading = ref(true)
const tests = ref<ITest[]>([])
const testsLoaded = ref(false)
const testsLoadError = ref('')
const selectedTest = ref<ITest | null>(null)
const isSelectedInfrastructureRun = computed(() => isInfrastructureTestId(selectedTest.value?.id))
const pendingAcPromptFocus = ref<AcPromptFocus | null>(null)
const pendingCiDashboardFocus = ref<CiDashboardFocus | null>(null)
const showCreateForm = ref(false)
const activeView = ref<ConsoleView>('console')
const visitedInfrastructureViews = ref<Set<ConsoleView>>(new Set())
const resultNavigationRegistry = new SessionResultRegistry<ResultNavigationTarget>()
let skipNextSelectedResultReload = false
let skipNextInfrastructureResultReload = false
let resultNavigationSeq = 0
let unsubscribeFromAuth: (() => void) | null = null
const showNotification = ref(false)
const notificationMessage = ref<string>('')
const onboardingSetupViews: ConsoleView[] = ['mcp_access', 'api_access', 'cli_access']

const showInfrastructureOnboarding = computed(() => {
  return onboardingSessionActive.value
    && tests.value.length === 0
    && Number(userProfile.value?.onboarding_version || 0) < CURRENT_ONBOARDING_VERSION
})

const workspaceLoadErrorMessage = computed(() => {
  if (profileLoadError.value) return profileLoadError.value
  if (testsLoadError.value) return testsLoadError.value
  if (testsLoaded.value && tests.value.length === 0) {
    if (apiKeysError.value) return 'Could not load API keys. Retry before continuing.'
    if (mcpTokensError.value) return 'Could not load MCP connections. Retry before continuing.'
  }
  return ''
})

const showWorkspaceLoadError = computed(() => Boolean(workspaceLoadErrorMessage.value))
const showOnboardingReturn = computed(() => {
  return showInfrastructureOnboarding.value
    && onboardingSetupViews.includes(activeView.value)
})

watch(
  [
    () => userProfile.value?.onboarding_version,
    testsLoaded,
    testsLoadError,
    () => tests.value.length,
    apiKeysLoaded,
    apiKeysError,
    () => apiKeys.value.length,
    mcpTokensLoaded,
    mcpTokensError,
    () => mcpTokens.value.length,
  ],
  () => {
    if (onboardingSessionActive.value || !userProfile.value) return
    onboardingSessionActive.value = shouldStartInfrastructureOnboarding({
      onboardingVersion: Number(userProfile.value.onboarding_version || 0),
      testsLoaded: testsLoaded.value,
      testsLoadError: testsLoadError.value,
      testCount: tests.value.length,
      apiKeysLoaded: apiKeysLoaded.value,
      apiKeysLoadError: apiKeysError.value,
      apiKeyCount: apiKeys.value.length,
      mcpTokensLoaded: mcpTokensLoaded.value,
      mcpTokensLoadError: mcpTokensError.value,
      mcpTokenCount: mcpTokens.value.length,
    })
  },
  { immediate: true },
)

const MAX_ACTIVE_USER_RUNS = 3
const ACTIVE_RUN_LIMIT_MESSAGE = 'Please wait for one of your runs to finish.'
// Single shared timer so rapidly-stacked toasts don't hide each other early.
// Every call to setNotification() cancels the previous hide before scheduling
// a new one: prevents the race where a 2s "Starting run..." toast hides a
// 5s error message that replaced it mid-flight.
let toastTimerId: ReturnType<typeof setTimeout> | null = null
function setNotification(message: string, durationMs = 3000) {
  if (toastTimerId !== null) clearTimeout(toastTimerId)
  notificationMessage.value = message
  showNotification.value = true
  toastTimerId = setTimeout(() => {
    showNotification.value = false
    toastTimerId = null
  }, durationMs)
}

watch(activeInfrastructureView, (view) => {
  if (!view || visitedInfrastructureViews.value.has(view)) return
  const nextViews = new Set(visitedInfrastructureViews.value)
  nextViews.add(view)
  visitedInfrastructureViews.value = nextViews
}, { immediate: true })

function hasVisitedInfrastructureView(view: ConsoleView): boolean {
  return activeView.value === view || visitedInfrastructureViews.value.has(view)
}

function activeRunCount(excludingTestId?: string) {
  return tests.value.filter((test: ITest) => test.status === 'running' && test.id !== excludingTestId).length
}

function canStartRun(excludingTestId?: string) {
  return activeRunCount(excludingTestId) < MAX_ACTIVE_USER_RUNS
}

function notifyActiveRunLimit() {
  setNotification(ACTIVE_RUN_LIMIT_MESSAGE, 4000)
}
const testResult = ref<TestResult | null>(null)
const showPasswordResetModal = ref(false)
const newPassword = ref('')
const confirmPassword = ref('')
const showNewPassword = ref(false)
const showConfirmPassword = ref(false)
const passwordUpdateLoading = ref(false)
const passwordUpdateError = ref('')
const authError = ref<string | null>(null)
// True when the user arrived via a successful signup-confirmation redirect;
// consumed once the session loads to show a one-time welcome notification.
const signupConfirmedPending = ref(false)

// Logo for the loading, password reset and configuration screens
const logoSrc = computed(() =>
  theme.value === 'dark'
    ? '/brand/sw_new_full_white.svg'
    : '/brand/sw_new_full_black.svg'
)

async function handlePasswordUpdate() {
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return
  if (newPassword.value.length < MIN_PASSWORD_LENGTH) {
    passwordUpdateError.value = `Password must be at least ${MIN_PASSWORD_LENGTH} characters`
    return
  }
  if (newPassword.value !== confirmPassword.value) {
    passwordUpdateError.value = 'Passwords do not match'
    return
  }

  passwordUpdateLoading.value = true
  passwordUpdateError.value = ''

  try {
    const { error } = await supabaseAuth.auth.updateUser({ password: newPassword.value })
    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) {
      passwordUpdateError.value = error.message
    } else {
      showPasswordResetModal.value = false
      newPassword.value = ''
      confirmPassword.value = ''
      setNotification('✅ Password updated successfully!', 5000)
      // Reload to complete sign-in
      isAuthenticated.value = true
      if (currentUser.value) {
        await loadProfile(currentUser.value.id, sessionSnapshot)
        if (!isUserSessionCurrent(sessionSnapshot)) return
        void loadCreditBalance({ force: true })
        void loadVisibilityPlatforms()
        await loadTests(sessionSnapshot)
        if (isUserSessionCurrent(sessionSnapshot)) await applyCurrentConsoleRoute()
      }
    }
  } catch (e) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    passwordUpdateError.value = 'Failed to update password'
    console.error(e)
  } finally {
    if (isUserSessionCurrent(sessionSnapshot)) passwordUpdateLoading.value = false
  }
}

// User abandons the password reset flow (regretted it or remembered their password).
// The recovery link granted a short-lived session; sign out so they're returned to the
// login screen cleanly. SIGNED_OUT handler clears isAuthenticated + currentUser.
async function handlePasswordResetCancel() {
  if (passwordUpdateLoading.value) return
  passwordUpdateLoading.value = true
  try {
    await supabaseAuth.auth.signOut()
  } catch (e) {
    console.error('[Auth] Sign out during password reset cancel failed', e)
  } finally {
    passwordUpdateLoading.value = false
    showPasswordResetModal.value = false
    newPassword.value = ''
    confirmPassword.value = ''
    passwordUpdateError.value = ''
    showNewPassword.value = false
    showConfirmPassword.value = false
  }
}

const isSelectedResultLoading = ref(false)
const reservedResultHeight = ref<number | null>(null)
const expandedTrends = ref<Record<string, Record<string, boolean>>>({})
const expandedPrompts = ref<Record<string, Record<string, boolean>>>({})
// Saved-test sidebar default: keep collapsed now that infrastructure navigation
// owns the left rail.
// Decision is made once so later refreshes preserve user toggles.
const sidebarOpen = ref(false)
const sidebarDefaultApplied = ref(false)

// Historical run timeline for CI tests (last 5 runs): stores full result for historical switching
interface CiRunHistoryEntry {
  overall_score: number | null
  overall_band: string | null
  explanation: string | null
  ca_result: any  // Full ca_result to display scores, trends, recommendations
  date: string
}
const ciRunHistory = ref<CiRunHistoryEntry[]>([])

// Selected historical run index for CI (last index = most recent, in chronological order)
const selectedCiHistoryIndex = ref(0)

// Active CI result: returns the selected historical entry's data
// This allows switching between historical runs while keeping the view reactive
const activeCiResult = computed(() => {
  const history = ciRunHistory.value
  if (!history.length) return null
  const idx = Math.min(selectedCiHistoryIndex.value, history.length - 1)
  return history[idx] ?? null
})

interface CiTimelineSlot {
  filled: boolean
  overall_score: number | null
  overall_band: string | null
  date: string
}
const ciTimelineSlots = computed<CiTimelineSlot[]>(() => {
  const slots: CiTimelineSlot[] = ciRunHistory.value.map(e => ({ filled: true, overall_score: e.overall_score, overall_band: e.overall_band, date: e.date }))
  while (slots.length < 5) {
    slots.push({ filled: false, overall_score: null, overall_band: null, date: '' })
  }
  return slots
})

// Historical run timeline for AC tests (last 5 runs)
interface AcRunHistoryEntry {
  date: string
  ca_result: any // Full ca_result to compute platform-specific rates
}
const acRunHistory = ref<AcRunHistoryEntry[]>([])

// Selected historical run index for AC (last index = most recent, in chronological order)
const selectedAcHistoryIndex = ref(0)

// Active AC ca_result: returns the selected historical entry's ca_result
// This allows switching between historical runs while keeping all computed properties working
const activeAcCaResult = computed(() => {
  const history = acRunHistory.value
  if (!history.length) return null
  const idx = Math.min(selectedAcHistoryIndex.value, history.length - 1)
  return history[idx]?.ca_result ?? null
})

function caResultWithAnalysisDate(caResult: any, analyzedAt: string) {
  if (!caResult) return caResult
  const next = { ...caResult }
  if (!next.analysis_date) next.analysis_date = analyzedAt
  if (next.scores && !next.scores.analysis_date) {
    next.scores = { ...next.scores, analysis_date: analyzedAt }
  }
  return next
}

// Export menu data must match the run currently shown in the timeline.
// `testResult` is the latest persisted run; AC/CI timelines can select older
// entries, so build an export-shaped result from the active historical entry.
const activeExportResult = computed<TestResult | null>(() => {
  const base = testResult.value
  const currentTest = selectedTest.value
  if (!base || !currentTest) return base

  if (currentTest.testType === 'content_intelligence') {
    const active = activeCiResult.value
    if (!active) return base

    return {
      ...base,
      status: active.overall_band || base.status,
      explanation: active.explanation || base.explanation || '',
      url: base.url || currentTest.url,
      timestamp: active.date,
      overall_score: active.overall_score,
      overall_band: active.overall_band,
      ca_result: caResultWithAnalysisDate(active.ca_result, active.date),
    }
  }

  if (currentTest.testType === 'ai_citations') {
    const history = acRunHistory.value
    if (!history.length) return base
    const idx = Math.min(selectedAcHistoryIndex.value, history.length - 1)
    const active = history[idx]
    if (!active) return base

    return {
      ...base,
      url: base.url || currentTest.url,
      timestamp: active.date,
      ca_result: caResultWithAnalysisDate(active.ca_result, active.date),
    }
  }

  return base
})

interface AcTimelineSlot {
  filled: boolean
  mention_rate: number | null
  date: string
}

// Compute AC timeline slots with platform filtering
const acTimelineSlots = computed<AcTimelineSlot[]>(() => {
  const slots: AcTimelineSlot[] = acRunHistory.value.map(e => {
    // Calculate mention rate based on current platform filter, excluding
    // errored prompts (deriveAcRate handles the math + product rounding rule).
    const results = e.ca_result?.results || []
    const filtered = acPlatformView.value === 'all'
      ? results
      : results.filter((r: any) => r.platform === acPlatformView.value)
    const { rate } = deriveAcRate(filtered)
    return { filled: true, mention_rate: rate, date: e.date }
  })
  while (slots.length < 5) {
    slots.push({ filled: false, mention_rate: null, date: '' })
  }
  return slots
})

const createFormRef = ref<InstanceType<typeof CreateForm>>()
const resultShellRef = ref<HTMLElement | null>(null)

const newTest = ref({
	  url: '',
	  testType: 'content_intelligence' as 'content_intelligence' | 'ai_citations'
})

let selectedIdRef: string | null = null

// CI Help panel state (closed by default)
const showCIHelpPanel = ref(false)

// Provider health (account-wide AI provider status, polled every 60s).
// Used by the footer dots; tooltip helper formats the underlying numbers.
const providerHealth = useProviderHealth()
// Only platforms the engine has a provider key for (all while the list is unknown).
const footerProviderPlatforms = computed<ProviderId[]>(() => availablePlatformIds(configuredVisibilityPlatforms.value))
function providerStatusTooltip(p: ProviderId): string {
  const s = providerHealth.getStatus(p)
  const name = providerHealth.platformLabel(p)
  if (s.status === 'unknown') {
    return s.sample_size > 0
      ? `${name}: not enough recent data`
      : `${name}: no recent data yet`
  }
  const pct = s.error_rate != null ? Math.round(s.error_rate * 100) : 0
  if (s.status === 'operational') {
    return pct === 0
      ? `${name}: fully operational, no errors in recent runs`
      : `${name}: fully operational, ${pct}% error rate in recent runs`
  }
  const labels: Record<string, string> = {
    unstable: 'unstable',
    down: 'down',
  }
  return `${name}: ${labels[s.status]}, ${pct}% error rate in recent runs`
}

// AC expanded result state: set of expanded per-prompt result keys (e.g., 'p-0', 'o-1', or index number).
// Multiple cards may be open at once. Reset on test switch (see watch(selectedTest)).
const expandedAcResultIdx = ref<Set<string | number>>(new Set())

type AcPlatformKey = 'perplexity' | 'openai' | 'grok' | 'gemini'
type AcPlatformView = 'all' | AcPlatformKey

const AC_RESULT_PLATFORM_DEFS: Array<{ key: AcPlatformKey; label: string; color: string }> = [
  { key: 'perplexity', label: 'Perplexity', color: '#22c55e' },
  { key: 'openai', label: 'ChatGPT', color: '#10b981' },
  { key: 'grok', label: 'Grok', color: '#16a34a' },
  { key: 'gemini', label: 'Gemini', color: '#0ea5e9' },
]

// AC platform view state: 'all' shows aggregated KPIs, individual ids show platform-specific prompts
const acPlatformView = ref<AcPlatformView>('all')

// AC stat filter state: filter prompts by mention type (resets on platform switch)
// Stored per-test so each test remembers its own selection; switching tests does not inherit.
type AcStatFilterType = 'none' | 'brand_in_body' | 'brand_in_citations' | 'url_in_citations' | 'domain_in_citations'
const acStatFilterByTest = ref<Record<string, AcStatFilterType>>({})
const acStatFilter = computed<AcStatFilterType>({
  get: () => {
    const id = selectedTest.value?.id
    return id ? (acStatFilterByTest.value[id] ?? 'none') : 'none'
  },
  set: (val) => {
    const id = selectedTest.value?.id
    if (!id) return
    acStatFilterByTest.value = { ...acStatFilterByTest.value, [id]: val }
  },
})

// Reset stat filter when platform changes (for the currently-selected test)
watch(acPlatformView, () => {
  acStatFilter.value = 'none'
})

// Toggle stat filter (click same filter to deselect)
function toggleAcStatFilter(filter: AcStatFilterType) {
  acStatFilter.value = acStatFilter.value === filter ? 'none' : filter
}

// AC Cited Domains pagination state: show 5 at a time
const acCitedDomainsPage = ref(0)
const AC_DOMAINS_PER_PAGE = 5
const acCompetitorsPage = ref(0)
const AC_COMPETITORS_PER_PAGE = 5

// Helper: apply stat filter to an array of results
function applyStatFilter(results: any[]): any[] {
  const filter = acStatFilter.value
  if (filter === 'none') return results
  return results.filter((r: any) => {
    switch (filter) {
      case 'brand_in_body': return r.body_mentions?.brand_mentioned
      case 'brand_in_citations': return r.citation_mentions?.brand_mentioned
      case 'url_in_citations': return r.citation_mentions?.url_mentioned
      case 'domain_in_citations': return r.citation_mentions?.domain_mentioned
      default: return true
    }
  })
}

// Computed: set of AI platforms that actually have results in the current run.
// Used to disable platform tabs that weren't included in this test (e.g., a
// Perplexity-only run disables the OpenAI tab). Derived from data rather than
// from the test's ai_platforms config so that silent platform errors also
// disable the tab. Future-proof for Grok/Gemini: new values appear automatically.
// Uses activeAcCaResult to support historical run switching.
const acAvailablePlatforms = computed<Set<string>>(() => {
  const results = activeAcCaResult.value?.results || []
  return new Set(results.map((r: any) => r?.platform).filter(Boolean))
})

// Defensive: if the currently-selected platform tab becomes unavailable (e.g.,
// user switches from a dual-platform test to a Perplexity-only test while on
// the OpenAI tab), fall back to 'all' so they don't see an empty view.
watch(acAvailablePlatforms, (available) => {
  if (acPlatformView.value !== 'all' && !available.has(acPlatformView.value)) {
    acPlatformView.value = 'all'
  }
})

const selectedAcPlatformMeta = computed(() => {
  if (acPlatformView.value === 'all') return null
  return AC_RESULT_PLATFORM_DEFS.find(platform => platform.key === acPlatformView.value) ?? null
})

const acPromptPlatformList = computed(() => {
  const results = activeAcCaResult.value?.results || []
  const platformDefs = acPlatformView.value === 'all'
    ? AC_RESULT_PLATFORM_DEFS.filter(platform => acAvailablePlatforms.value.has(platform.key))
    : AC_RESULT_PLATFORM_DEFS.filter(platform => platform.key === acPlatformView.value && acAvailablePlatforms.value.has(platform.key))

  return platformDefs.map(platform => {
    const platformResults = results.filter((r: any) => r?.platform === platform.key)
    const { rate, mentioned, total, errored } = deriveAcRate(platformResults)
    return {
      ...platform,
      mentionRate: rate ?? 0,
      mentionedCount: mentioned,
      totalPrompts: total,
      erroredCount: errored,
    }
  })
})

// Computed: filter AC results by platform (for summary stats, not stat-filtered)
// Uses activeAcCaResult to support historical run switching
const acPlatformFilteredResults = computed(() => {
  const results = activeAcCaResult.value?.results || []
  if (acPlatformView.value === 'all') return results
  return results.filter((r: any) => r.platform === acPlatformView.value)
})

// Computed: filter AC results by platform AND stat filter (for prompt list)
const acFilteredResults = computed(() => {
  return applyStatFilter(acPlatformFilteredResults.value)
})

// Computed: group results by platform for "All" view (with stat filter applied)
// Uses activeAcCaResult to support historical run switching
const acResultsByPlatform = computed(() => {
  const results = activeAcCaResult.value?.results || []
  const perplexity = applyStatFilter(results.filter((r: any) => r.platform === 'perplexity'))
  const openai = applyStatFilter(results.filter((r: any) => r.platform === 'openai'))
  const grok = applyStatFilter(results.filter((r: any) => r.platform === 'grok'))
  const gemini = applyStatFilter(results.filter((r: any) => r.platform === 'gemini'))
  return { perplexity, openai, grok, gemini }
})

// Computed: one-line, muted run-details caption shown at the bottom of the AC
// result body. Its job is to state which model answered on each platform. The
// resolved model per platform is stored on ca_result.platform_results[key].model
// (the flat results[] items do not carry a model: that field is null there).
// platform_results is an untyped JSON blob here, so read defensively; runs that
// never recorded a model are simply not captioned. Console-only by nature:
// API/MCP callers receive JSON and never render this.
const acRunDetailsLine = computed<string | null>(() => {
  const ca = activeAcCaResult.value
  const results = (ca?.results || []) as any[]
  if (!results.length) return null

  const platformResults = (ca?.platform_results || {}) as Record<string, any>
  const modelFor = (key: string): string =>
    (platformResults[key]?.model ?? '').toString().trim()

  const activePlatforms = AC_RESULT_PLATFORM_DEFS.filter(p => acAvailablePlatforms.value.has(p.key))
  // The caption exists to name the model; if no run recorded one, show nothing.
  if (!activePlatforms.some(p => modelFor(p.key))) return null

  const parts = activePlatforms.map(p => {
    const model = modelFor(p.key)
    return model ? `${p.label} (${model})` : p.label
  })
  if (!parts.length) return null
  const platformsText = parts.length > 1
    ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`
    : parts[0]

  // Prompt count comes from the run's own rows, not the test definition: a
  // historical run keeps its true count even if the prompt list was edited
  // later. Each prompt yields one result row per platform (errored included),
  // so the per-platform row count IS the prompt count; take the max in case a
  // platform is missing rows. (summary.total_prompts is unsuitable: it counts
  // the flat cross-platform list and excludes errored rows.)
  const promptCount = Math.max(
    0,
    ...activePlatforms.map(p => results.filter((r: any) => r?.platform === p.key).length),
  )
  const promptText = promptCount === 1 ? '1 prompt' : `${promptCount} prompts`

  const idx = Math.min(selectedAcHistoryIndex.value, acRunHistory.value.length - 1)
  const runDate = acRunHistory.value[idx]?.date || testResult.value?.timestamp || ''
  const parsed = runDate ? new Date(runDate) : null
  // en-US to match the console's date convention (formatDate/formatShortDate).
  const dateText = parsed && !isNaN(parsed.getTime())
    ? parsed.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' })
    : ''

  // run_id belongs to the latest run only; omit it on historical selections.
  const isLatest = idx === acRunHistory.value.length - 1
  const runId = isLatest ? (testResult.value?.run_id || '') : ''

  let sentence = promptCount
    ? `Ran ${promptText} on ${platformsText}`
    : `Checked on ${platformsText}`
  if (dateText) sentence += ` on ${dateText}`
  sentence += '.'
  if (runId) sentence += ` Run ${runId}.`
  return sentence
})

// AC Run UX helpers: elapsed timer + simple platform-based estimate.
// Estimate is based purely on platform count:
//   1 platform  = ~20s
//   2 platforms = ~40s
//   3 platforms = ~60s
//   4 platforms = ~90s
// Running-test timer state.
//
// Important: this is keyed by test id, not by product type. A single global
// clock drives the visible timer for whichever running test is selected. This
// avoids resets when two AC runs or two CI runs are active at the same time and
// the user navigates between them.
const runClockNow = ref(Date.now())
let runClockTimerId: ReturnType<typeof setInterval> | null = null
const runStartedAtByTestId = new Map<string, number>()

function ensureRunClock() {
  if (runClockTimerId === null) {
    runClockTimerId = setInterval(() => {
      runClockNow.value = Date.now()
    }, 1000)
  }
}

function stopRunClockIfIdle() {
  if (runStartedAtByTestId.size === 0 && runClockTimerId !== null) {
    clearInterval(runClockTimerId)
    runClockTimerId = null
  }
}

function markRunStarted(testId: string, startedAt = Date.now()) {
  if (!runStartedAtByTestId.has(testId)) {
    runStartedAtByTestId.set(testId, startedAt)
  }
  runClockNow.value = Date.now()
  ensureRunClock()
}

function clearRunStarted(testId?: string) {
  if (testId) {
    runStartedAtByTestId.delete(testId)
  } else {
    runStartedAtByTestId.clear()
  }
  runClockNow.value = Date.now()
  stopRunClockIfIdle()
}

function selectedRunElapsedSeconds(): number | null {
  // Touch reactive clock so computed meta text refreshes every second even
  // though the Map itself is intentionally non-reactive.
  const now = runClockNow.value
  const t = selectedTest.value
  if (!t || t.status !== 'running') return null
  const startedAt = runStartedAtByTestId.get(t.id)
  if (startedAt == null) return null
  return Math.floor(Math.max(0, now - startedAt) / 1000)
}

function startAcRunTimer(testId: string, startedAt = Date.now()) {
  markRunStarted(testId, startedAt)
}

function stopAcRunTimer(testId?: string) {
  clearRunStarted(testId)
}

// Legacy `'all'` wire value = perplexity + openai (see ITest.AIPlatform comment).
function parseAcPlatformList(raw: string | null | undefined): string[] {
  if (!raw) return []
  if (raw === 'all') return ['perplexity', 'openai']
  return raw.split(',').map(p => p.trim()).filter(Boolean)
}

const acRunWorkloadText = computed(() => {
  const t = selectedTest.value
  if (!t || t.testType !== 'ai_citations') return 'Querying AI Models...'
  const promptCount = t.prompts?.length ?? 0
  const platformCount = parseAcPlatformList(t.aiPlatforms).length
  if (promptCount === 0 || platformCount === 0) return 'Querying AI Models...'
  const promptWord = promptCount === 1 ? 'prompt' : 'prompts'
  const platformWord = platformCount === 1 ? 'platform' : 'platforms'
  return `Running ${promptCount} ${promptWord} across ${platformCount} ${platformWord}`
})

const acRunEstimateSeconds = computed(() => {
  const t = selectedTest.value
  if (!t || t.testType !== 'ai_citations') return 0
  const platforms = parseAcPlatformList(t.aiPlatforms)
  const count = platforms.length
  if (count === 0) return 0
  // Simple fixed estimates by platform count
  if (count >= 4) return 90
  if (count === 3) return 60
  if (count === 2) return 40
  return 20
})

const acRunMetaText = computed(() => {
  if (selectedTest.value?.testType !== 'ai_citations') return ''
  const elapsedSec = selectedRunElapsedSeconds()
  if (elapsedSec == null) return ''
  const mins = Math.floor(elapsedSec / 60)
  const secs = elapsedSec % 60
  const elapsedStr = `${mins}:${String(secs).padStart(2, '0')}`
  const estimate = acRunEstimateSeconds.value
  if (!estimate) return elapsedStr
  // Flip to "longer than usual" once elapsed exceeds 1.5× estimate so we never
  // keep insisting on a number the run has already blown past.
  if (elapsedSec > estimate * 1.5) {
    return `${elapsedStr} · longer than usual`
  }
  return `${elapsedStr} · typically ~${estimate}s`
})

// CI Run UX helpers: elapsed timer + fixed estimate.
// CI pipeline: page extraction (~5s) + Perplexity trends (~15s) + GPT scoring (~15s)
// Estimate is fixed at 45s (worst-case) since there are no variable inputs like prompts.
const CI_RUN_ESTIMATE_SECONDS = 45

function startCiRunTimer(testId: string, startedAt = Date.now()) {
  markRunStarted(testId, startedAt)
}

function stopCiRunTimer(testId?: string) {
  clearRunStarted(testId)
}

const ciRunMetaText = computed(() => {
  if (selectedTest.value?.testType !== 'content_intelligence') return ''
  const elapsedSec = selectedRunElapsedSeconds()
  if (elapsedSec == null) return ''
  const mins = Math.floor(elapsedSec / 60)
  const secs = elapsedSec % 60
  const elapsedStr = `${mins}:${String(secs).padStart(2, '0')}`
  // Flip to "longer than usual" once elapsed exceeds 1.5× estimate
  if (elapsedSec > CI_RUN_ESTIMATE_SECONDS * 1.5) {
    return `${elapsedStr} · longer than usual`
  }
  return `${elapsedStr} · typically ~${CI_RUN_ESTIMATE_SECONDS}s`
})

// Computed: platform-specific summary stats (not affected by the stat filter, keeps KPIs stable).
// Recomputes per-platform because the backend `summary` is always all-platforms;
// the platform tab in the UI needs a per-platform view. Math is identical to
// backend `_build_summary` (sleepwalker/ac_query.py): errored prompts are
// excluded from the denominator and breakdown counts and surfaced separately
// via `errored_count`.
const acFilteredSummary = computed(() => {
  const all = acPlatformFilteredResults.value  // Use platform-only filtered results
  const { rate, mentioned, total, errored } = deriveAcRate(all)
  const successful = all.filter((r: any) => !acIsErrored(r))
  const brandInBody = successful.filter((r: any) => r.body_mentions?.brand_mentioned).length
  const brandInCitations = successful.filter((r: any) => r.citation_mentions?.brand_mentioned).length
  const urlInCitations = successful.filter((r: any) => r.citation_mentions?.url_mentioned).length
  const domainInCitations = successful.filter((r: any) => r.citation_mentions?.domain_mentioned).length
  return {
    total_prompts: total,           // successful only, matches denominator
    mentioned_count: mentioned,
    errored_count: errored,         // platform errors (Grok 503, Gemini timeout, etc.)
    attempted_count: all.length,    // total + errored, what the user actually requested
    mention_rate: rate ?? 0,        // 0 when nothing successful (caller renders accordingly)
    brand_in_body_count: brandInBody,
    brand_in_citations_count: brandInCitations,
    url_in_citations_count: urlInCitations,
    domain_in_citations_count: domainInCitations,
  }
})

// Computed: All cited domains aggregated from AC results (sorted by count)
const acAllCitedDomains = computed(() => {
  const results = acFilteredResults.value
  const domainCounts: Record<string, number> = {}

  for (const r of results) {
    const citations = r.citations || []
    for (const url of citations) {
      try {
        const domain = new URL(url).hostname.replace(/^www\./, '')
        domainCounts[domain] = (domainCounts[domain] || 0) + 1
      } catch { /* skip invalid URLs */ }
    }
  }

  // Sort by count descending
  return Object.entries(domainCounts)
    .sort((a, b) => b[1] - a[1])
    .map(([domain, count]) => ({ domain, count }))
})

// Computed: Paginated cited domains for display
const acTopCitedDomains = computed(() => {
  const all = acAllCitedDomains.value
  const start = acCitedDomainsPage.value * AC_DOMAINS_PER_PAGE
  return all.slice(start, start + AC_DOMAINS_PER_PAGE)
})

// Computed: Total pages for cited domains
const acCitedDomainsTotalPages = computed(() => {
  return Math.ceil(acAllCitedDomains.value.length / AC_DOMAINS_PER_PAGE)
})

// Computed: Competitor stats from filtered results (recomputed based on stat filter)
// Uses activeAcCaResult to support historical run switching
const acCompetitorStats = computed(() => {
  const competitors: string[] = activeAcCaResult.value?.summary?.competitors_tracked || []
  if (!competitors.length) return null

  const results = acFilteredResults.value  // Uses stat-filtered results
  const stats: Record<string, { total_mentions: number; in_body: number; in_citations: number }> = {}

  // Initialize all competitors with zeros
  for (const comp of competitors) {
    stats[comp] = { total_mentions: 0, in_body: 0, in_citations: 0 }
  }

  // Aggregate from filtered results
  for (const result of results) {
    const compMentions = result.competitor_mentions || {}
    for (const comp of (compMentions.in_body || [])) {
      if (stats[comp]) {
        stats[comp].in_body += 1
        stats[comp].total_mentions += 1
      }
    }
    for (const comp of (compMentions.in_citations || [])) {
      if (stats[comp]) {
        stats[comp].in_citations += 1
        // Only increment total if not already counted from body
        if (!(compMentions.in_body || []).includes(comp)) {
          stats[comp].total_mentions += 1
        }
      }
    }
  }

  return stats
})

// Computed: Competitors tracked list - sorted by combined mentions + citations (descending)
// If all have 0 mentions, maintain original entry order
// Uses activeAcCaResult to support historical run switching.
const acCompetitorsTracked = computed(() => {
  const original: string[] = activeAcCaResult.value?.summary?.competitors_tracked || []
  const stats = acCompetitorStats.value
  if (!stats || original.length === 0) return original

  // Calculate combined score for each competitor
  const withScores = original.map((comp, idx) => ({
    name: comp,
    score: (stats[comp]?.in_body || 0) + (stats[comp]?.in_citations || 0),
    originalIndex: idx,
  }))

  // Check if all scores are 0 - if so, maintain original order
  const allZero = withScores.every(c => c.score === 0)
  if (allZero) return original

  // Sort by score descending; ties keep relative order (stable sort)
  withScores.sort((a, b) => b.score - a.score)

  return withScores.map(c => c.name)
})

// Computed: Paginated competitors for display, matching cited domains layout
const acPaginatedCompetitorsTracked = computed(() => {
  const all = acCompetitorsTracked.value
  const start = acCompetitorsPage.value * AC_COMPETITORS_PER_PAGE
  return all.slice(start, start + AC_COMPETITORS_PER_PAGE)
})

const acCompetitorsTotalPages = computed(() => {
  return Math.ceil(acCompetitorsTracked.value.length / AC_COMPETITORS_PER_PAGE)
})

// Helper: Calculate mention rate for a competitor
// Uses IDENTICAL logic to brand mention rate: (unique_prompts_with_competitor / total_prompts) * 100
function getCompetitorMentionRate(compName: string): number {
  const stats = acCompetitorStats.value
  if (!stats || !stats[compName]) return 0
  const totalPrompts = acFilteredResults.value.length
  if (totalPrompts === 0) return 0
  // total_mentions counts unique prompts (already avoids double-counting body + citations).
  // Round UP to nearest whole percent so it's consistent with brand mention rate.
  return Math.ceil((stats[compName].total_mentions / totalPrompts) * 100)
}

// Handle template selection from WelcomeScreen
function handleTemplateSelectFromWelcome(template: any) {
  newTest.value.testType = template.testType
  openCreateFormWithType(template.testType)
  nextTick(() => {
    createFormRef.value?.applyTemplate(template)
  })
}

// Handle help panel trigger from CreateForm option cards
function handleShowHelp(type: 'ci') {
  showCIHelpPanel.value = true
}

// Load the signed-in user's profile row (RLS limits it to the user's own row).
async function loadProfile(
  userId: string,
  sessionSnapshot: UserSessionSnapshot | null = getUserSessionSnapshot(),
) {
  if (!sessionSnapshot || sessionSnapshot.userId !== userId || !isUserSessionCurrent(sessionSnapshot)) return
  profileLoadError.value = ''

  // Load profile. The suspension fields are not readable, so name the columns.
  const { data: profile, error: profileError } = await supabaseDb
    .from('profiles')
    .select(DB_PROFILE_COLUMNS)
    .eq('id', userId)
    .single()

  if (!isUserSessionCurrent(sessionSnapshot)) return
  if (profileError || !profile) {
    profileLoadError.value = 'Could not load your account profile. Retry before continuing.'
    userProfile.value = null
    return
  }

  userProfile.value = profile as DbProfile
}

async function loadCreditBalance(options: { force?: boolean } = {}) {
  const sessionSnapshot = getUserSessionSnapshot()
  if (!sessionSnapshot) return
  try {
    const summary = await loadUsageSummary({ force: options.force === true })
    if (!isUserSessionCurrent(sessionSnapshot)) return
    availableCreditUnits.value = creditNumber(summary.credits?.available_credit_units)
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.warn('Failed to load credit balance:', err)
    availableCreditUnits.value = null
  }
}

async function completeOnboarding(): Promise<void> {
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot || !userProfile.value) {
    throw new Error('Could not save onboarding progress. Sign in again and retry.')
  }
  if (onboardingSaving.value) {
    throw new Error('Onboarding progress is already being saved.')
  }

  onboardingSaving.value = true
  onboardingSaveError.value = ''
  try {
    const { data, error } = await supabaseDb
      .from('profiles')
      .update({ onboarding_version: CURRENT_ONBOARDING_VERSION })
      .eq('id', sessionSnapshot.userId)
      .select('onboarding_version')
      .single()

    if (!isUserSessionCurrent(sessionSnapshot)) {
      throw new Error('Your account changed. Retry in the current session.')
    }
    if (error || !data) {
      throw new Error('Could not save onboarding progress. Retry before continuing.')
    }

    userProfile.value = {
      ...userProfile.value,
      onboarding_version: Number(data.onboarding_version || CURRENT_ONBOARDING_VERSION),
    }
    onboardingSessionActive.value = false
  } catch (error) {
    const message = error instanceof Error
      ? error.message
      : 'Could not save onboarding progress. Retry before continuing.'
    if (isUserSessionCurrent(sessionSnapshot)) onboardingSaveError.value = message
    throw new Error(message)
  } finally {
    if (isUserSessionCurrent(sessionSnapshot)) onboardingSaving.value = false
  }
}

async function handleOnboardingComplete() {
  try {
    await completeOnboarding()
  } catch {
    // The onboarding surface displays the stored error.
  }
}

async function retryWorkspaceSetup() {
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot || workspaceSetupRetrying.value) return
  workspaceSetupRetrying.value = true
  try {
    await loadProfile(sessionSnapshot.userId, sessionSnapshot)
    if (!isUserSessionCurrent(sessionSnapshot)) return
    await Promise.all([
      loadCreditBalance({ force: true }),
      loadTests(sessionSnapshot),
      preloadAccessCredentials({ force: true }),
      loadVisibilityPlatforms({ force: true }),
    ])
  } finally {
    if (isUserSessionCurrent(sessionSnapshot)) workspaceSetupRetrying.value = false
  }
}

function activateUserSession(userId: string): UserSessionSnapshot {
  const activeSession = getUserSessionSnapshot()
  if (activeSession?.userId === userId) return activeSession

  const nextSession = beginUserSession(userId)
  resultNavigationRegistry.startSession()
  return nextSession
}

function getCurrentUserSession(): UserSessionSnapshot | null {
  const sessionSnapshot = getUserSessionSnapshot()
  if (
    !sessionSnapshot ||
    !isUserSessionCurrent(sessionSnapshot) ||
    currentUser.value?.id !== sessionSnapshot.userId
  ) return null
  return sessionSnapshot
}

function replaceConsoleRoute(path: string): void {
  window.history.replaceState(routeHistoryState(), '', path)
}

function pushConsoleRoute(path: string): void {
  if (
    normalizeConsolePath(window.location.pathname) === path &&
    window.location.search === '' &&
    window.location.hash === ''
  ) {
    replaceConsoleRoute(path)
    return
  }
  window.history.pushState(routeHistoryState(), '', path)
}

function clearResultPanelState(): void {
  resultNavigationSeq += 1
  selectedTest.value = null
  testResult.value = null
  pendingAcPromptFocus.value = null
  pendingCiDashboardFocus.value = null
  reservedResultHeight.value = null
  isSelectedResultLoading.value = false
  ciRunHistory.value = []
  acRunHistory.value = []
}

function applyConsoleViewState(view: RoutableConsoleView): void {
  activeView.value = view
  showCreateForm.value = false
  clearResultPanelState()
}

function applyCreateRouteState(testType: 'content_intelligence' | 'ai_citations'): void {
  activeView.value = 'console'
  clearResultPanelState()
  newTest.value.testType = testType
  showCreateForm.value = true
  nextTick(() => createFormRef.value?.setTestType?.(testType))
}

function resultTypeForTest(test: ITest): ConsoleResultType | null {
  if (test.testType === 'content_intelligence') return 'content'
  if (test.testType === 'ai_citations') return 'visibility'
  return null
}

function pushSavedTestResultRoute(test: ITest, focus?: AcPromptFocus | CiDashboardFocus): void {
  const resultType = resultTypeForTest(test)
  if (!resultType) {
    pushConsoleRoute('/')
    return
  }

  const currentRoute = parseConsoleRoute(window.location.pathname)
  if (!focus && currentRoute.kind === 'result' && currentRoute.resultType === resultType) {
    const currentTarget = resultNavigationRegistry.resolve(resultType, window.history.state)
    if (currentTarget?.kind === 'saved_test' && currentTarget.testId === test.id) return
  }

  const state = resultNavigationRegistry.register(resultType, {
    kind: 'saved_test',
    testId: test.id,
    focus,
  })
  window.history.pushState(state, '', pathForResult(resultType))
}

function pushInfrastructureResultRoute(run: InfrastructureActivityRun): void {
  const resultType = run.kind === 'visibility_run'
    ? 'visibility'
    : run.kind === 'content_run'
      ? 'content'
      : null
  if (!resultType) return

  const state = resultNavigationRegistry.register(resultType, {
    kind: 'infrastructure_run',
    run,
  })
  window.history.pushState(state, '', pathForResult(resultType))
}

async function applyCurrentConsoleRoute(): Promise<void> {
  const route = parseConsoleRoute(window.location.pathname)

  if (!isAuthenticated.value) {
    if (!isPublicLoggedOutRoute(route)) {
      replaceConsoleRoute('/')
    } else if (route.path !== window.location.pathname || window.location.search || window.location.hash) {
      replaceConsoleRoute(route.path)
    }
    return
  }

  if (route.kind === 'unknown') {
    applyConsoleViewState('console')
    replaceConsoleRoute('/')
    return
  }

  if (route.kind === 'view') {
    applyConsoleViewState(route.view)
    replaceConsoleRoute(route.path)
    return
  }

  if (route.kind === 'new') {
    if (isLockedFromRunning.value) {
      applyConsoleViewState('usage')
      replaceConsoleRoute(pathForConsoleView('usage'))
      return
    }
    applyCreateRouteState(route.testType)
    replaceConsoleRoute(route.path)
    return
  }

  const target = resultNavigationRegistry.resolve(route.resultType, window.history.state)
  if (!target) {
    applyConsoleViewState('console')
    replaceConsoleRoute('/')
    return
  }

  if (target.kind === 'saved_test') {
    const test = tests.value.find(item => item.id === target.testId)
    if (!test || resultTypeForTest(test) !== route.resultType) {
      applyConsoleViewState('console')
      replaceConsoleRoute('/')
      return
    }
    selectTest(test, target.focus, { history: 'restore' })
    return
  }

  const expectedKind = route.resultType === 'visibility' ? 'visibility_run' : 'content_run'
  if (target.run.kind !== expectedKind) {
    applyConsoleViewState('console')
    replaceConsoleRoute('/')
    return
  }
  await selectInfrastructureRun(target.run, { history: 'restore' })
}

function handleConsolePopState(): void {
  void applyCurrentConsoleRoute()
}

// Auth handlers
// handleAuthenticated() is intentionally a no-op.
// The actual session setup happens in onAuthStateChange('SIGNED_IN') below.
// This prevents a race condition where handleAuthenticated() would try to
// call loadProfile() before setAccessToken() was called.
function handleAuthenticated() {
  // No-op: auth state change listener handles everything
}

// Reset every ref that holds user-scoped data. Called from the
// user-initiated logout path AND the SIGNED_OUT listener (which also
// fires on session expiry / password reset / cross-tab signout). Without
// this, App.vue's setup-scope refs persist across an in-tab account
// switch; for example `newTest.url` would pre-fill the wizard for the next
// signed-in user with the previous user's draft URL.
function clearUserScopedState() {
  invalidateUserSession()
  resultNavigationRegistry.clearSession()
  currentUser.value = null
  isAuthenticated.value = false
  userProfile.value = null
  availableCreditUnits.value = null
  profileLoadError.value = ''
  clearAccessCredentials()
  clearUsageSummary()
  clearVisibilityPlatforms()
  tests.value = []
  clearResultPanelState()
  testsLoaded.value = false
  testsLoadError.value = ''
  // Sidebar default is re-armed for the next signed-in user
  sidebarDefaultApplied.value = false
  sidebarOpen.value = false
  // Wizard draft (URL + testType), shared across CI and AC; read by
  // CreateForm on mount via the :newTest prop.
  newTest.value = { url: '', testType: 'content_intelligence' }
  showCreateForm.value = false
  // Per-test cached run timelines (CI / AC)
  ciRunHistory.value = []
  acRunHistory.value = []
  // Per-test UI state keyed by test id: clear so stale ids don't linger
  expandedTrends.value = {}
  expandedPrompts.value = {}
  expandedAcResultIdx.value = new Set()
  acStatFilterByTest.value = {}
  pendingAcPromptFocus.value = null
  pendingCiDashboardFocus.value = null
  // AC view preferences
  acPlatformView.value = 'all'
  acCitedDomainsPage.value = 0
  acCompetitorsPage.value = 0
  // Misc UI panels / transient layout reservations
  showCIHelpPanel.value = false
  onboardingSessionActive.value = false
  onboardingSaving.value = false
  onboardingSaveError.value = ''
  workspaceSetupRetrying.value = false
  showPasswordResetModal.value = false
  newPassword.value = ''
  confirmPassword.value = ''
  passwordUpdateLoading.value = false
  passwordUpdateError.value = ''
  showNewPassword.value = false
  showConfirmPassword.value = false
  reservedResultHeight.value = null
  isSelectedResultLoading.value = false
  stopAcRunTimer()
  stopCiRunTimer()
}

async function handleLogout() {
  await supabaseAuth.auth.signOut()
  clearUserScopedState()
  replaceConsoleRoute('/')
}

function subscribeToAuthChanges(): void {
  if (unsubscribeFromAuth) return

  // Supabase warns against awaiting work directly in this callback. Defer
  // loaders to the next task while applying token/session invalidation now.
  const { data: authListener } = supabaseAuth.auth.onAuthStateChange((event, session) => {
    console.log('[Auth] onAuthStateChange:', event, session?.user?.email)

    const activeSession = getUserSessionSnapshot()
    const isDifferentUser = Boolean(session?.user && activeSession && activeSession.userId !== session.user.id)
    if (isDifferentUser && (event === 'SIGNED_IN' || event === 'PASSWORD_RECOVERY')) {
      clearUserScopedState()
    }

    if (event === 'PASSWORD_RECOVERY' && session?.user) {
      console.log('[Auth] PASSWORD_RECOVERY event - showing modal')
      activateUserSession(session.user.id)
      setAccessToken(session.access_token)
      currentUser.value = session.user
      showPasswordResetModal.value = true
    } else if (event === 'SIGNED_IN' && session?.user) {
      const sessionSnapshot = activateUserSession(session.user.id)
      setAccessToken(session.access_token)
      currentUser.value = session.user

      if (showPasswordResetModal.value) {
        console.log('[Auth] SIGNED_IN during password recovery - keeping modal open')
        return
      }

      const isFreshSignIn = !isAuthenticated.value || isDifferentUser
      isAuthenticated.value = true
      if (isFreshSignIn) {
        isInitialLoading.value = true
        setTimeout(async () => {
          await loadProfile(session.user.id, sessionSnapshot)
          if (!isUserSessionCurrent(sessionSnapshot)) return
          await Promise.all([
            loadCreditBalance(),
            loadTests(sessionSnapshot),
            preloadAccessCredentials(),
            loadVisibilityPlatforms(),
          ])
          if (!isUserSessionCurrent(sessionSnapshot)) return
          isInitialLoading.value = false
          await applyCurrentConsoleRoute()
        }, 0)
      }
    } else if (event === 'TOKEN_REFRESHED') {
      setAccessToken(session?.access_token ?? null)
    } else if (event === 'SIGNED_OUT') {
      setAccessToken(null)
      clearUserScopedState()
      void applyCurrentConsoleRoute()
    }
  })
  unsubscribeFromAuth = () => authListener.subscription.unsubscribe()
}

onMounted(async () => {
  if (missingConfig.length) {
    // The configuration message replaces the app; there is no backend to talk to.
    console.error(`Sleepwalker console is missing configuration: ${missingConfig.join(', ')}`)
    isCheckingAuth.value = false
    isInitialLoading.value = false
    return
  }

  // `purpose` is set on the emailRedirectTo URL at send time (signup vs. recovery)
  // so we can tell the flows apart even when Supabase's error redirect strips
  // everything but error_code. Corporate link scanners pre-consume the token,
  // so the user's click lands here with an error despite the account being
  // confirmed successfully by the scanner's pre-fetch.
  const initialSearch = new URLSearchParams(window.location.search)
  const purpose = initialSearch.get('purpose')

  const hash = window.location.hash
  if (hash.includes('error=')) {
    const hashParams = new URLSearchParams(hash.substring(1))
    const errorCode = hashParams.get('error_code')
    const errorDesc = hashParams.get('error_description')

    // Close the password reset modal on any auth error so the user sees the
    // login screen with the explanatory message instead of a blank modal.
    showPasswordResetModal.value = false

    if (errorCode === 'otp_expired') {
      if (purpose === 'signup') {
        authError.value = 'Your email is confirmed. Please sign in below.'
      } else if (purpose === 'recovery') {
        authError.value = 'This password reset link has expired or has already been used. Please request a new one.'
      } else {
        authError.value = 'This email link has expired or has already been used. If your account is confirmed, you can sign in below.'
      }
    } else if (errorDesc) {
      authError.value = errorDesc.replace(/\+/g, ' ')
    }
    // Error branch: strip both query and hash, we do not want Supabase to
    // re-process a consumed/expired token, and the error is already surfaced.
    window.history.replaceState({}, '', window.location.pathname)
  } else {
    // Success path: Supabase's detectSessionInUrl will consume the hash
    // (access_token / refresh_token) on the next getSession() call, so we
    // must preserve `window.location.hash` here. Only strip the purpose
    // query param; keep query + hash otherwise.
    if (purpose === 'signup') {
      signupConfirmedPending.value = true
    }
    if (purpose) {
      initialSearch.delete('purpose')
      const qs = initialSearch.toString()
      window.history.replaceState(
        {},
        '',
        window.location.pathname + (qs ? `?${qs}` : '') + window.location.hash
      )
    }
  }

  // Detect password recovery flow from URL hash BEFORE Supabase processes it
  // This handles cases where PASSWORD_RECOVERY event might not fire properly
  if (hash.includes('type=recovery') && !hash.includes('error=')) {
    console.log('[Auth] Detected recovery flow from URL hash')
    showPasswordResetModal.value = true
  }

  const { data: { session } } = await supabaseAuth.auth.getSession()
  subscribeToAuthChanges()
  window.addEventListener('popstate', handleConsolePopState)

  if (session?.user) {
    const sessionSnapshot = activateUserSession(session.user.id)
    setAccessToken(session.access_token)
    currentUser.value = session.user
    isAuthenticated.value = true
    isCheckingAuth.value = false  // Auth check complete - user is logged in
    await loadProfile(session.user.id, sessionSnapshot)
    if (!isUserSessionCurrent(sessionSnapshot)) return
    await Promise.all([
      loadCreditBalance(),
      loadTests(sessionSnapshot),
      preloadAccessCredentials(),
      loadVisibilityPlatforms(),
    ])
    if (isUserSessionCurrent(sessionSnapshot)) {
      isInitialLoading.value = false
      await applyCurrentConsoleRoute()
    }
    // Fire a one-time welcome if the user just came from a signup-confirm link
    if (isUserSessionCurrent(sessionSnapshot) && signupConfirmedPending.value) {
      signupConfirmedPending.value = false
      setNotification('🎉 Welcome! Your email is confirmed.', 5000)
    }
  } else {
    invalidateUserSession()
    resultNavigationRegistry.clearSession()
    isCheckingAuth.value = false  // Auth check complete - no session
    isInitialLoading.value = false
    await applyCurrentConsoleRoute()
  }

})

onUnmounted(() => {
  window.removeEventListener('popstate', handleConsolePopState)
  unsubscribeFromAuth?.()
  unsubscribeFromAuth = null
  invalidateUserSession()
  resultNavigationRegistry.clearSession()
})

watch(selectedTest, (newVal) => {
	  selectedIdRef = newVal ? newVal.id : null
})

// Load test result when selecting a test that has been run.
// Metadata-only updates (alerts, schedule, name, tags) also replace the
// selectedTest object, but they must not reset historical run indices or refetch
// results: that caused the timeline to briefly jump to the oldest run.
watch(selectedTest, async (newTestVal, oldTestVal) => {
  const sameTestIdentity = Boolean(
    newTestVal && oldTestVal &&
    newTestVal.id === oldTestVal.id
  )
  if (skipNextInfrastructureResultReload) {
    skipNextInfrastructureResultReload = false
    isSelectedResultLoading.value = false
    reservedResultHeight.value = null
    return
  }
  if (skipNextSelectedResultReload) {
    const shouldSkip = Boolean(
      sameTestIdentity &&
      newTestVal?.lastRun &&
      newTestVal.status !== 'running' &&
      newTestVal.status !== 'idle'
    )
    skipNextSelectedResultReload = false
    if (shouldSkip) return
  }
  const sameRenderedRun = Boolean(
    newTestVal && oldTestVal &&
    sameTestIdentity &&
    newTestVal.testType === oldTestVal.testType &&
    newTestVal.status === oldTestVal.status &&
    newTestVal.lastRun === oldTestVal.lastRun
  )
  if (sameRenderedRun) return

  // Reset AC pagination state on test change
  acCitedDomainsPage.value = 0
  acCompetitorsPage.value = 0
  // Reset AC expanded-result state on test change so positional keys (p-0, o-1, etc.)
  // from a previous test don't bleed into the new test's cards.
  expandedAcResultIdx.value = new Set()
  // On live run completion, selectedTest is replaced before the watcher refetches
  // history. Keep the current newest slot selected so the timeline does not
  // briefly jump to the oldest run before settling back on the latest result.
  selectedAcHistoryIndex.value = sameTestIdentity ? Math.max(0, acRunHistory.value.length - 1) : 0
  selectedCiHistoryIndex.value = sameTestIdentity ? Math.max(0, ciRunHistory.value.length - 1) : 0

  // If switching to a running test (e.g. scheduled run, or user navigated away
  // and back), start the timer so the countdown appears. Without this, the timer
  // only starts when runTest() is called while viewing that test.
  // The start functions are idempotent - they won't reset if already running for the same test.
  if (newTestVal?.status === 'running') {
    if (newTestVal.testType === 'ai_citations') {
      startAcRunTimer(newTestVal.id)
    } else if (newTestVal.testType === 'content_intelligence') {
      startCiRunTimer(newTestVal.id)
    }

    // Same selected CI/AC test entering running state should not erase its
    // existing timeline. runTest() will append the completed run locally, and
    // clearing here leaves only that newest run visible after completion.
    if (
      sameTestIdentity &&
      (newTestVal.testType === 'content_intelligence' || newTestVal.testType === 'ai_citations')
    ) {
      isSelectedResultLoading.value = false
      reservedResultHeight.value = null
      testResult.value = null
      return
    }
  }

  if (!newTestVal || !newTestVal.lastRun || newTestVal.status === 'running' || newTestVal.status === 'idle') {
    isSelectedResultLoading.value = false
    reservedResultHeight.value = null
    testResult.value = null
    ciRunHistory.value = []
    acRunHistory.value = []
    return
  }

  const requestedTestId = newTestVal.id
  const requestSeq = resultNavigationSeq
  const sessionSnapshot = getUserSessionSnapshot()
  if (!sessionSnapshot) return
  isSelectedResultLoading.value = true

  try {
    // History column set depends on test type. We fetch the latest run AND
    // the last-5 timeline in parallel and commit them together so the panel
    // never renders with one populated and the other still empty/stale.
    let historyColumns = 'created_at'
    if (newTestVal.testType === 'content_intelligence') historyColumns = 'overall_score, overall_band, explanation, ca_result, created_at'
    else if (newTestVal.testType === 'ai_citations') historyColumns = 'ca_result, created_at'

    const runReq = supabaseDb
      .from('runs')
      .select('*')
      .eq('test_id', newTestVal.id)
      .order('created_at', { ascending: false })
      .limit(1)
      .single()
    const histReq = supabaseDb
      .from('runs')
      .select(historyColumns)
      .eq('test_id', newTestVal.id)
      .order('created_at', { ascending: false })
      .limit(5)

    const [runRes, histRes] = await Promise.all([runReq, histReq])

    if (requestSeq !== resultNavigationSeq || !isUserSessionCurrent(sessionSnapshot) || selectedIdRef !== requestedTestId) {
      return
    }

    const { data, error } = runRes
    if (error || !data) {
      testResult.value = null
      isSelectedResultLoading.value = false
      // Drop the placeholder height so the panel collapses to its empty
      // state instead of leaving a phantom block at the previous test's size.
      reservedResultHeight.value = null
      return
    }

    const run = data as DbRun
    const nextResult: TestResult = {
      status: run.status,
      explanation: run.explanation || '',
      url: run.url,
      rule: run.rule || newTestVal.rule || null,
      timestamp: run.created_at,
      code_snippet: (run as DbRun & { code_snippet?: string | null }).code_snippet || undefined,
      run_dir: run.run_dir || undefined,
      run_id: run.run_id || undefined,
      overall_score: run.overall_score,
      overall_band: run.overall_band,
      ca_result: run.ca_result,
    }

    // histRes is ordered descending (newest first), reverse for chronological display
    // (oldest left → newest right). After reverse, index 0 = oldest, last index = most recent.
    const histRows = ((histRes.data as any[]) || []).slice().reverse()
    let nextCi: CiRunHistoryEntry[] = []
    let nextAc: AcRunHistoryEntry[] = []
    if (newTestVal.testType === 'content_intelligence') {
      nextCi = histRows.map((r: any) => ({
        overall_score: r.overall_score,
        overall_band: r.overall_band,
        explanation: r.explanation,
        ca_result: r.ca_result,
        date: r.created_at,
      }))
    } else if (newTestVal.testType === 'ai_citations') {
      nextAc = histRows.map((r: any) => ({ ca_result: r.ca_result, date: r.created_at }))
    }

    // Atomic commit: result + both history arrays in the same tick.
    testResult.value = nextResult
    ciRunHistory.value = nextCi
    acRunHistory.value = nextAc
    // Default selection to most recent run (last index after chronological sort),
    // unless dashboard Prompt Performance asked us to open a specific recent run.
    selectedCiHistoryIndex.value = Math.max(0, nextCi.length - 1)
    selectedAcHistoryIndex.value = getFocusedAcHistoryIndex(requestedTestId, nextAc)
    isSelectedResultLoading.value = false
    await nextTick()
    if (requestSeq !== resultNavigationSeq || !isUserSessionCurrent(sessionSnapshot)) return
    await applyPendingAcPromptFocus(requestedTestId)
    await applyPendingCiDashboardFocus(requestedTestId)
    if (selectedIdRef === requestedTestId && !isSelectedResultLoading.value) {
      reservedResultHeight.value = null
    }
  } catch (err) {
    if (requestSeq !== resultNavigationSeq || !isUserSessionCurrent(sessionSnapshot) || selectedIdRef !== requestedTestId) {
      return
    }

    console.error('Failed to load test result from Supabase:', err)
    testResult.value = null
    isSelectedResultLoading.value = false
    reservedResultHeight.value = null
    ciRunHistory.value = []
    acRunHistory.value = []
  }
})

// Diagnostic: detect AC results that arrive in a broken/incomplete state.
// Fires on any testResult assignment (live run + Supabase re-fetch).
// Console-only: no user-facing toast. Open DevTools → Console to inspect.
// Catches the failure mode where "completed" status renders with 0% mentions
// and no prompts/citations until platform tabs are toggled.
watch(testResult, (newResult) => {
  if (!newResult) return
  if (selectedTest.value?.testType !== 'ai_citations') return
  if (newResult.status !== 'completed') return

  const ca: any = newResult.ca_result || {}
  const results: any[] = Array.isArray(ca.results) ? ca.results : []
  const summary: any = ca.summary || {}
  const totalPrompts = Number(summary.total_prompts) || 0
  const testId = selectedTest.value?.id
  const baseCtx = {
    testId,
    status: newResult.status,
    summary,
    resultsCount: results.length,
    platforms: results.map((r: any) => r?.platform),
    caKeys: Object.keys(ca),
  }

  // Case A: summary claims prompts ran, but results array is empty.
  if (totalPrompts > 0 && results.length === 0) {
    console.error('[AC-DIAG] Summary claims prompts ran but results array is empty', baseCtx)
    return
  }

  // Case B: results exist but none have a prompt field populated.
  const anyPrompt = results.some((r: any) => typeof r?.prompt === 'string' && r.prompt.trim().length > 0)
  if (results.length > 0 && !anyPrompt) {
    console.error('[AC-DIAG] Results array has items but no prompts populated', {
      ...baseCtx,
      firstResult: results[0],
    })
    return
  }

  // Case C: results exist but none carry a renderable platform tag, they will not render under any tab.
  const renderablePlatforms = new Set(['perplexity', 'openai', 'grok', 'gemini'])
  const anyRenderablePlatform = results.some((r: any) => renderablePlatforms.has(r?.platform))
  if (results.length > 0 && !anyRenderablePlatform) {
    console.error('[AC-DIAG] Results missing platform tags, will not render under any tab', baseCtx)
    return
  }

  // Case D: results exist but zero citations AND zero body mentions across the board.
  // Legitimate edge case (AI refused to search); log at info level.
  const totalCitations = results.reduce((sum: number, r: any) => sum + (Array.isArray(r?.citations) ? r.citations.length : 0), 0)
  const anyBodyMention = results.some((r: any) => r?.body_mentions?.brand_mentioned)
  if (results.length > 0 && totalCitations === 0 && !anyBodyMention) {
    console.info('[AC-DIAG] Results have no citations and no body mentions, may be a legitimate zero-signal response', baseCtx)
  }
})

async function loadTests(sessionSnapshot: UserSessionSnapshot | null = getUserSessionSnapshot()) {
  if (
    !sessionSnapshot ||
    currentUser.value?.id !== sessionSnapshot.userId ||
    !isUserSessionCurrent(sessionSnapshot)
  ) return

  try {
    testsLoaded.value = false
    testsLoadError.value = ''

    const { data, error } = await supabaseDb
      .from('tests')
      .select('*')
      .order('created_at', { ascending: false })

    if (!isUserSessionCurrent(sessionSnapshot)) return

    if (error) {
      console.error('Failed to load tests from Supabase:', error)
      testsLoadError.value = 'Could not load saved tests. Retry before continuing.'
      return
    }

    // Preserve existing sidebar summaries while their refreshes are pending.
    const existingCachedData = new Map<string, { lastBand?: string; lastScore?: number; lastMentionRate?: number }>()
    for (const test of tests.value) {
      if (test.testType === 'content_intelligence' && (test.lastBand || test.lastScore !== undefined)) {
        existingCachedData.set(test.id, {
          lastBand: test.lastBand ?? undefined,
          lastScore: test.lastScore ?? undefined,
        })
      } else if (test.testType === 'ai_citations' && test.lastMentionRate !== undefined) {
        existingCachedData.set(test.id, {
          lastMentionRate: test.lastMentionRate ?? undefined,
        })
      }
    }

    // Technical Monitoring is retired: the engine refuses to run those tests,
    // so the console does not list them.
    tests.value = (data as DbTest[]).filter(dbTest => dbTest.test_type !== 'technical_monitoring').map((dbTest) => {
      const test = dbTestToITest(dbTest)
      const baseTest = test.status === 'running' ? { ...test, status: 'idle' as const } : test
      const existingData = existingCachedData.get(baseTest.id)
      return existingData ? { ...baseTest, ...existingData } : baseTest
    })

    await loadCiScores(sessionSnapshot)
    await loadAcMentionRates(sessionSnapshot)
    if (!isUserSessionCurrent(sessionSnapshot)) return
    testsLoaded.value = true

    // Keep the saved-test list collapsed beside the infrastructure navigation.
    if (!sidebarDefaultApplied.value) {
      sidebarDefaultApplied.value = true
      sidebarOpen.value = false
    }
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to load tests:', err)
    testsLoadError.value = 'Could not load saved tests. Retry before continuing.'
  }
}

/** Fetch the latest CI summary for all CI tests and merge into tests array. */
async function loadCiScores(sessionSnapshot: UserSessionSnapshot | null = getUserSessionSnapshot()) {
  if (!sessionSnapshot || !isUserSessionCurrent(sessionSnapshot)) return
  const ciTestIds = tests.value
    .filter(t => t.testType === 'content_intelligence' && t.lastRun)
    .map(t => t.id)
  if (!ciTestIds.length) return

  try {
    // Window matches the dashboard's max range (WelcomeScreen.loadHistoricalData
    // uses the same 90-day cut). Tests whose latest run is older than 90 days
    // simply lose their sidebar badge until clicked: the per-test selectedTest
    // watcher fetches their latest run on demand with no time filter.
    const ninetyDaysAgo = new Date()
    ninetyDaysAgo.setUTCDate(ninetyDaysAgo.getUTCDate() - 90)
    ninetyDaysAgo.setUTCHours(0, 0, 0, 0)
    // Use a single query with test_id.in filter, ordered so we can pick the latest per test
    const { data, error } = await supabaseDb
      .from('runs')
      .select('test_id, overall_score, overall_band')
      .in('test_id', ciTestIds)
      .gte('created_at', ninetyDaysAgo.toISOString())
      .order('created_at', { ascending: false })

    if (!isUserSessionCurrent(sessionSnapshot) || error || !data) return

    const scoreMap = new Map<string, { lastScore?: number | null; lastBand?: string | null }>()
    for (const row of data) {
      if (!scoreMap.has(row.test_id)) {
        scoreMap.set(row.test_id, {
          lastScore: row.overall_score,
          lastBand: row.overall_band,
        })
      }
    }

    // Merge latest CI summary into tests
    tests.value = tests.value.map(t =>
      scoreMap.has(t.id) ? { ...t, ...scoreMap.get(t.id) } : t
    )
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to load CI scores:', err)
  }
}

/** Fetch the latest AC mention rate for all AC tests and merge into tests array. */
async function loadAcMentionRates(sessionSnapshot: UserSessionSnapshot | null = getUserSessionSnapshot()) {
  if (!sessionSnapshot || !isUserSessionCurrent(sessionSnapshot)) return
  const acTestIds = tests.value
    .filter(t => t.testType === 'ai_citations' && t.lastRun)
    .map(t => t.id)
  if (!acTestIds.length) return

  try {
    // Window matches the dashboard's max range. ca_result blobs are heavy
    // (50 to 200 KB each), so without this filter login latency grows linearly
    // with run history. Older tests still appear in the list; their badge
    // hydrates on demand via the per-test selectedTest watcher (no filter).
    const ninetyDaysAgo = new Date()
    ninetyDaysAgo.setUTCDate(ninetyDaysAgo.getUTCDate() - 90)
    ninetyDaysAgo.setUTCHours(0, 0, 0, 0)
    // Use the dashboard RPC so bulk sidebar hydration doesn't pull full response
    // bodies. The RPC preserves prompt text and adds __has_response for the
    // deriveAcRate/acIsErrored path below.
    const rpcResult = await supabaseDb.rpc('get_runs_dashboard', {
      test_ids: acTestIds,
      since: ninetyDaysAgo.toISOString(),
    })
    let data = rpcResult.data
    let error = rpcResult.error
    let usedFallback = false

    if (!isUserSessionCurrent(sessionSnapshot)) return

    if (error) {
      console.warn('Dashboard RPC failed; falling back to direct AC runs fetch:', error.message)
      const fallback = await supabaseDb
        .from('runs')
        .select('test_id, ca_result')
        .in('test_id', acTestIds)
        .gte('created_at', ninetyDaysAgo.toISOString())
        .order('created_at', { ascending: false })
      data = fallback.data
      error = fallback.error
      usedFallback = true
      if (!isUserSessionCurrent(sessionSnapshot)) return
    }

    if (error || !data) return

    const rateMap = new Map<string, { lastMentionRate?: number | null; lastTotalPrompts?: number | null; lastMentionedCount?: number | null }>()
    for (const row of data) {
      // RPC rows are ascending, fallback rows are descending. Keep the previous
      // sidebar behaviour for fallback (first/latest wins) and make latest win
      // for RPC by overwriting while iterating ascending rows.
      if (usedFallback && rateMap.has(row.test_id)) continue
      const { rate, mentioned, total } = deriveAcRate(row.ca_result?.results)
      rateMap.set(row.test_id, {
        lastMentionRate: rate,
        lastTotalPrompts: total,
        lastMentionedCount: mentioned,
      })
    }

    // Merge latest AC mention rate and counts into tests
    tests.value = tests.value.map(t =>
      rateMap.has(t.id) ? { ...t, ...rateMap.get(t.id) } : t
    )
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to load AC mention rates:', err)
  }
}

const addTestToDomain = (domain: string, testType?: 'content_intelligence' | 'ai_citations') => {
  const resolvedType = testType || 'content_intelligence'
  openCreateFormWithType(resolvedType)
  newTest.value.url = domain
  // Imperative sync: see openCreateFormWithType for rationale. The prop-watch
  // doesn't fire when the testType is unchanged from the previous session,
  // which can leave the wizard on a stale reset default.
  nextTick(() => createFormRef.value?.setTestType?.(resolvedType))
  console.log('Adding test to domain:', domain, 'type:', testType)
}

async function handleFormSubmit(formData: any) {
  const effectiveScheduleMode = formData.scheduleMode
  const willStartRun = effectiveScheduleMode === 'manual' || effectiveScheduleMode === 'daily' || effectiveScheduleMode === 'weekly'
  const sessionSnapshot = getUserSessionSnapshot()

  try {
    if (!currentUser.value || !sessionSnapshot || !isUserSessionCurrent(sessionSnapshot)) {
      throw new Error('Not authenticated')
    }

    if (willStartRun && !canStartRun()) {
      notifyActiveRunLimit()
      return
    }

    const isScheduledTest = effectiveScheduleMode !== 'manual'
    // The backend never fires alerts with a null threshold, so scheduled tests
    // get a default band unless the user picked one: AC Moderate drop (20) /
    // CI Average floor (55).
    const defaultAlertThreshold = (formData.testType || 'content_intelligence') === 'ai_citations' ? 20 : 55

    const insertData: Record<string, any> = {
      user_id: currentUser.value.id,
      name: formData.testName.trim(),
      url: formData.url.trim(),
      rule: formData.rule?.trim() || null,
      extraction_mode: formData.extractionMode || 'ssr',
      schedule: effectiveScheduleMode === 'manual' ? null : effectiveScheduleMode,
      status: 'idle',
      test_type: formData.testType || 'content_intelligence',
      alert_threshold: formData.alertThreshold ?? (isScheduledTest ? defaultAlertThreshold : null),
      notify: isScheduledTest, // Scheduling is a monitoring opt-in: alerts on for daily/weekly, off for manual tests
      brand_name: formData.brandName?.trim() || null,
      prompts: formData.prompts?.length ? formData.prompts : null,
      ai_platforms: formData.aiPlatforms || 'perplexity',
      competitors: formData.competitors?.length ? formData.competitors : null,
      tags: formData.tags?.length ? formData.tags : null,
      language: formData.language || 'en',
      country: formData.country || 'US',
    }

    const { data, error } = await supabaseDb
      .from('tests')
      .insert(insertData)
      .select()
      .single()

    if (!isUserSessionCurrent(sessionSnapshot)) return

    if (error || !data) {
      // The database caps saved tests per user ("saved test limit reached").
      throw new SavedTestCreateError(error)
    }

    const builtTest = dbTestToITest(data as DbTest)
    tests.value.unshift(builtTest)

    selectTest(builtTest)

    setNotification('Test created', 3000)

    // Reset form
    if (createFormRef.value) {
      createFormRef.value.reset()
    }
    showCreateForm.value = false

    if (effectiveScheduleMode === 'manual') {
      const runningTest = { ...builtTest, status: 'running' as const }
      tests.value = tests.value.map((t: ITest) => (t.id === builtTest.id ? runningTest : t))
      selectedTest.value = runningTest
      setNotification('Starting run...', 2000)
      await runTest(runningTest)
    } else if (effectiveScheduleMode === 'daily' || effectiveScheduleMode === 'weekly') {
      const runningTest = { ...builtTest, status: 'running' as const }
      tests.value = tests.value.map((t: ITest) => (t.id === builtTest.id ? runningTest : t))
      selectedTest.value = runningTest
      setNotification(`Scheduled ${effectiveScheduleMode}. Running first test now...`, 3000)
      await runTest(runningTest)
    }
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to create test:', err)
    const message = err instanceof SavedTestCreateError ? err.message : 'Failed to create test'
    createFormRef.value?.showSubmitError?.(message)
    setNotification(message, err instanceof SavedTestCreateError && err.limitReached ? 8000 : 3000)
  }
}

async function getEngineAuthHeaders(): Promise<Record<string, string>> {
  const headers: Record<string, string> = {
    'Content-Type': 'application/json'
  }

  // Use the cached access token: maintained by the onAuthStateChange listener.
  // This avoids calling getSession() which acquires the auth lock and can
  // cause silent hangs when the token refresh HTTP call is in-flight.
  const token = getAccessToken()

  if (!token) {
    throw new Error('Please log in to run tests.')
  }

  headers['Authorization'] = `Bearer ${token}`
  return headers
}

class InsufficientCreditsError extends Error {
  requiredCredits?: number
  availableCredits?: number

  constructor(message: string, requiredCredits?: number, availableCredits?: number) {
    super(message)
    this.name = 'InsufficientCreditsError'
    this.requiredCredits = requiredCredits
    this.availableCredits = availableCredits
  }
}

async function runTestViaHttp(test: ITest): Promise<TestResult> {
  const engineApiBase = getEngineApiBase()
  if (!engineApiBase) {
    throw new Error('The engine API URL is not configured (VITE_ENGINE_API_URL).')
  }

  const headers = await getEngineAuthHeaders()
  const isCI = test.testType === 'content_intelligence'
  const isAC = test.testType === 'ai_citations'

  const resp = await fetch(`${engineApiBase}/v1/tests/${encodeURIComponent(test.id)}/run`, {
    method: 'POST',
    headers,
  })

  if (!resp.ok) {
    let detail = `Engine API error ${resp.status}`
    const contentType = resp.headers.get('content-type') || ''

    if (contentType.includes('application/json')) {
      const payload = await resp.json().catch(() => null)
      // Backend returns `detail` as either a string or a structured object.
      // Prefer the structured `message`; fall back to the string form.
      if (payload?.detail && typeof payload.detail === 'object') {
        const d = payload.detail as {
          message?: string
          error?: string
          required_credits?: number
          available_credits?: number
        }
        if (resp.status === 402 && d.error === 'insufficient_credits') {
          const required = Number(d.required_credits ?? 0)
          const available = Number(d.available_credits ?? 0)
          const requiredLabel = Number.isFinite(required) ? formatCredits(required) : '--'
          const availableLabel = Number.isFinite(available) ? formatCredits(available) : '--'
          throw new InsufficientCreditsError(
            `Not enough credits. Required: ${requiredLabel}. Available: ${availableLabel}. An administrator can grant more credits.`,
            required,
            available,
          )
        }
        if (typeof d.message === 'string' && d.message.trim()) {
          detail = d.message.trim()
        }
      } else if (typeof payload?.detail === 'string' && payload.detail.trim()) {
        detail = payload.detail.trim()
      }
    } else {
      const text = (await resp.text()).trim()
      if (text) {
        detail = text.slice(0, 180)
      }
    }

    throw new Error(detail)
  }

  const data = await resp.json()
  const timestamp = data.timestamp || new Date().toISOString()

  if (isAC) {
    return {
      status: data.status || 'completed',
      explanation: data.explanation || 'AI Citations analysis completed',
      url: data.url,
      rule: null,
      timestamp,
      ca_result: data.ca_result ?? null,
    }
  }

  if (isCI) {
    const result: TestResult = {
      status: data.status || data.overall_band?.toLowerCase() || 'completed',
      explanation: data.explanation || 'Analysis completed',
      url: data.url,
      rule: null,
      timestamp,
      overall_score: data.overall_score ?? null,
      overall_band: data.overall_band ?? null,
      ca_result: data.ca_result ?? null,
    }

    return result
  }

  // Only AI Visibility and Content Intelligence tests can run.
  throw new Error('This test type is no longer supported.')
}

async function runTest(test: ITest) {
  const sessionSnapshot = getUserSessionSnapshot()
  if (!sessionSnapshot || !isUserSessionCurrent(sessionSnapshot)) return
  if (isInfrastructureTestId(test.id)) {
    setNotification('Use MCP or API to run this surface again.', 4000)
    return
  }
  if (!canStartRun(test.id)) {
    notifyActiveRunLimit()
    return
  }

  testResult.value = null

  const updatedTest = { ...test, status: 'running' as const }
  const exists = tests.value.some((t: ITest) => t.id === test.id)
  if (exists) {
    tests.value = tests.value.map((t: ITest) => (t.id === test.id ? updatedTest : t))
  } else {
    tests.value.push(updatedTest)
  }
  if (selectedTest.value && selectedTest.value.id === test.id) {
    selectedTest.value = updatedTest
  }

  // Honest elapsed timer for the running panel. Always register the start time,
  // even for background runs. The visible timer is derived from selectedTest, so
  // background runs do not claim the UI, but switching to them later shows the
  // correct elapsed time instead of starting at 00:00.
  const trackAcRunTimer = test.testType === 'ai_citations'
  const trackCiRunTimer = test.testType === 'content_intelligence'
  if (trackAcRunTimer) startAcRunTimer(test.id)
  if (trackCiRunTimer) startCiRunTimer(test.id)

  try {
    const result = await runTestViaHttp(test)
    if (!isUserSessionCurrent(sessionSnapshot)) return

    // CI and AC tests report the band or 'completed'.
    const status = result.status || 'completed'

    // Re-derive AC mention metrics from results so the optimistic local update
    // matches loadAcMentionRates and the in-app computed properties exactly.
    // Backend `summary` is now correct, but going through `deriveAcRate` keeps
    // a single source of truth for rounding/error-exclusion on the frontend.
    const acDerived = deriveAcRate(result.ca_result?.results)
    const isAc = test.testType === 'ai_citations'
    const isCi = test.testType === 'content_intelligence'

    const finalTest: ITest = {
      ...test,
      status,
      lastRun: result.timestamp,
      lastScore: result.overall_score ?? test.lastScore,
      lastBand: result.overall_band ?? test.lastBand,
      lastMentionRate: isAc ? acDerived.rate : test.lastMentionRate,
      lastTotalPrompts: isAc ? acDerived.total : test.lastTotalPrompts,
      lastMentionedCount: isAc ? acDerived.mentioned : test.lastMentionedCount,
    }

    tests.value = tests.value.map((t: ITest) => (t.id === test.id ? finalTest : t))
    if (selectedIdRef === test.id) {
      // For AC tests, append new run to history (chronological order: oldest first, newest last)
      // and select the newest run (last index)
      if (isAc && result.ca_result) {
        const newHistory = [
          ...acRunHistory.value.slice(-4),  // Keep last 4, drop oldest if full
          { ca_result: result.ca_result, date: result.timestamp },
        ]
        acRunHistory.value = newHistory
        selectedAcHistoryIndex.value = newHistory.length - 1  // Select newest (last)
      }

      // For CI tests, append new run to history (chronological order: oldest first, newest last)
      // and select the newest run (last index)
      if (isCi) {
        const newHistory = [
          ...ciRunHistory.value.slice(-4),  // Keep last 4, drop oldest if full
          {
            overall_score: result.overall_score ?? null,
            overall_band: result.overall_band ?? null,
            explanation: result.explanation ?? null,
            ca_result: result.ca_result,
            date: result.timestamp,
          },
        ]
        ciRunHistory.value = newHistory
        selectedCiHistoryIndex.value = newHistory.length - 1  // Select newest (last)
      }

      // The run response already contains the completed result. Commit the
      // result after the timeline is pointing at the newest slot, then update
      // selectedTest without letting the watcher refetch/reset CI/AC history
      // once. TM still relies on the watcher to refresh its run-history row.
      testResult.value = result
      skipNextSelectedResultReload = isCi || (isAc && Boolean(result.ca_result))
      selectedTest.value = finalTest
    }

    // Backend owns persistence and credit accounting for runs.
    if (currentUser.value?.id === sessionSnapshot.userId) {
      void loadCreditBalance({ force: true })
    }
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Run failed to start:', err)
    // Do not leave the UI stuck in "running" locally.
    // In web mode the backend is authoritative now, so this only resets
    // the local optimistic state.
    const failedTest: ITest = { ...test, status: 'idle' }
    tests.value = tests.value.map((t: ITest) =>
      t.id === test.id ? failedTest : t
    )
    if (selectedIdRef === test.id) {
      selectedTest.value = failedTest
    }

    // Fetch throws TypeError for network-level failures (ERR_NETWORK_IO_SUSPENDED
    // from OS sleep, dropped WiFi, VPN flap, tab throttling). The backend run
    // typically completes server-side and the row is in Supabase: only the
    // response trip back to the browser was lost. Tell the user the truth.
    const isNetworkDrop = err instanceof TypeError
    const isInsufficientCredits = err instanceof InsufficientCreditsError
    if (isInsufficientCredits) {
      void loadCreditBalance({ force: true })
    }
    const message = isNetworkDrop
      ? 'Connection interrupted (laptop sleep or network drop). Your run may have completed. Reload the page to check.'
      : (err instanceof Error && err.message ? err.message : 'Run failed to start. Please try again.')
    setNotification(message, isNetworkDrop ? 8000 : isInsufficientCredits ? 7000 : 5000)
  } finally {
    if (trackAcRunTimer) stopAcRunTimer(test.id)
    if (trackCiRunTimer) stopCiRunTimer(test.id)
  }
}

async function setTestNotify(test: ITest, enabled: boolean) {
  if (isInfrastructureTestId(test.id)) return
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return
  try {
    const { error } = await supabaseDb
      .from('tests')
      .update({ notify: enabled })
      .eq('id', test.id)
    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) throw error

    const updated = { ...test, notify: enabled }
    tests.value = tests.value.map(t => t.id === test.id ? updated : t)
    if (selectedTest.value?.id === test.id) {
      selectedTest.value = updated
    }
  } catch (e) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to update test notifications:', e)
  }
}

function handleUpdateNotify(enabled: boolean) {
  if (!selectedTest.value) return
  void setTestNotify(selectedTest.value, enabled)
}

function applyTestPatch(testId: string, patch: Partial<ITest>) {
  if (isInfrastructureTestId(testId)) return
  tests.value = tests.value.map(t => t.id === testId ? { ...t, ...patch } : t)
  if (selectedTest.value?.id === testId) {
    selectedTest.value = { ...selectedTest.value, ...patch }
  }
}

async function updateTestSchedule(payload: { testId: string; schedule: 'single' | 'daily' | 'weekly' }) {
  if (isInfrastructureTestId(payload.testId)) return
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return

  const schedule = payload.schedule === 'daily' || payload.schedule === 'weekly' ? payload.schedule : null

  try {
    const { error } = await supabaseDb
      .from('tests')
      .update({ schedule })
      .eq('id', payload.testId)

    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) throw error

    applyTestPatch(payload.testId, { schedule: schedule ?? undefined })
  } catch (error) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to update test schedule:', error)
    setNotification('Failed to update run frequency.', 4000)
  }
}

async function updateTestAlertThreshold(payload: { testId: string; alertThreshold: number }) {
  if (isInfrastructureTestId(payload.testId)) return
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return

  try {
    const { error } = await supabaseDb
      .from('tests')
      .update({ alert_threshold: payload.alertThreshold })
      .eq('id', payload.testId)

    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) throw error

    applyTestPatch(payload.testId, { alertThreshold: payload.alertThreshold })
  } catch (error) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to update alert threshold:', error)
    setNotification('Failed to update alert threshold.', 4000)
  }
}

async function updateTestName(payload: { testId: string; name: string }) {
  if (isInfrastructureTestId(payload.testId)) return
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return

  try {
    const { error } = await supabaseDb
      .from('tests')
      .update({ name: payload.name })
      .eq('id', payload.testId)

    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) throw error

    applyTestPatch(payload.testId, { name: payload.name })
    showToast('✓ Test name updated')
  } catch (error) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to update test name:', error)
    setNotification('Failed to update test name.', 4000)
  }
}

async function updateTestTags(payload: { testId: string; tags: string[] }) {
  if (isInfrastructureTestId(payload.testId)) return
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return

  try {
    const { error } = await supabaseDb
      .from('tests')
      .update({ tags: payload.tags })
      .eq('id', payload.testId)

    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) throw error

    applyTestPatch(payload.testId, { tags: payload.tags })
    showToast('✓ Tags updated')
  } catch (error) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to update tags:', error)
    setNotification('Failed to update tags.', 4000)
  }
}

// Purge a tag across every test that carries it. Fired from the dashboard
// tag filter dropdown after the user confirms the destructive action.
// Tags live as string arrays on each `tests` row (no separate tags table),
// so we iterate the affected tests, strip the target tag, and persist
// each updated array in parallel. Local state patched per-test on success.
async function deleteTagGlobally(tag: string) {
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return

  const affected = tests.value.filter(t => t.tags?.includes(tag))
  if (affected.length === 0) return

  try {
    const results = await Promise.all(
      affected.map(t => {
        const newTags = (t.tags ?? []).filter(x => x !== tag)
        return supabaseDb
          .from('tests')
          .update({ tags: newTags })
          .eq('id', t.id)
          .then(res => ({ id: t.id, newTags, error: res.error }))
      }),
    )

    if (!isUserSessionCurrent(sessionSnapshot)) return

    const failed = results.filter(r => r.error)
    if (failed.length > 0) {
      console.error('Failed to remove tag from some tests:', failed)
      setNotification(`Failed to remove tag from ${failed.length} test(s).`, 4000)
    }

    for (const r of results) {
      if (!r.error) applyTestPatch(r.id, { tags: r.newTags })
    }

    const okCount = results.length - failed.length
    if (okCount > 0) {
      setNotification(`✓ Tag "${tag}" removed from ${okCount} test${okCount === 1 ? '' : 's'}`, 3000)
    }
  } catch (error) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to delete tag globally:', error)
    setNotification('Failed to remove tag.', 4000)
  }
}

function showToast(message: string) {
  setNotification(message, 3000)
}

async function deleteTest(testId: string) {
  if (isInfrastructureTestId(testId)) {
    returnToConsole()
    return
  }
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return
  try {
    const { error } = await supabaseDb
      .from('tests')
      .delete()
      .eq('id', testId)

    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) {
      throw new Error(error.message)
    }

    tests.value = tests.value.filter((t: ITest) => t.id !== testId)
    if (selectedTest.value?.id === testId) {
      openCreateForm()
    }
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to delete test:', err)
  }
}

async function deleteAllTestsForDomain(domain: string) {
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot) return
  try {
    // Find all tests matching this domain (strip www. to match sidebar grouping)
    const testsToDelete = tests.value.filter((t: ITest) => {
      try {
        const fullUrl = t.url.startsWith('http') ? t.url : `https://${t.url}`
        const hostname = new URL(fullUrl).hostname.replace(/^www\./, '')
        return hostname === domain
      } catch {
        return t.url === domain
      }
    })

    if (!testsToDelete.length) return

    const testIds = testsToDelete.map(t => t.id)

    const { error } = await supabaseDb
      .from('tests')
      .delete()
      .in('id', testIds)

    if (!isUserSessionCurrent(sessionSnapshot)) return
    if (error) {
      throw new Error(error.message)
    }

    tests.value = tests.value.filter((t: ITest) => !testIds.includes(t.id))
    if (selectedTest.value && testIds.includes(selectedTest.value.id)) {
      openCreateForm()
    }

    showToast(`Deleted ${testsToDelete.length} test${testsToDelete.length > 1 ? 's' : ''} for ${domain}`)
  } catch (err) {
    if (!isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to delete tests for domain:', err)
    showToast('Failed to delete tests')
  }
}


function formatDate(dt: Date): string {
  return dt.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit'
  })
}

function formatShortDate(iso: string): string {
  const dt = new Date(iso)
  return dt.toLocaleString('en-US', { month: 'short', day: 'numeric' })
}

function nextRunLabel(test: ITest): string {
  if (!test.schedule || (test.schedule !== 'daily' && test.schedule !== 'weekly')) return 'Off'
  if (!test.lastRun) return 'Now'
  const last = new Date(test.lastRun)
  const ms = test.schedule === 'daily' ? 24 * 3600 * 1000 : 7 * 24 * 3600 * 1000
  const next = new Date(last.getTime() + ms)
  return formatDate(next)
}

function selectTest(
  test: ITest,
  focus?: AcPromptFocus | CiDashboardFocus,
  options: { history?: 'push' | 'restore' } = {},
) {
  if (!getCurrentUserSession()) return
  if (options.history !== 'restore') pushSavedTestResultRoute(test, focus)
  activeView.value = 'result'
  if (focus && 'type' in focus) {
    pendingCiDashboardFocus.value = focus
  } else if (focus) {
    pendingAcPromptFocus.value = focus
  }

  if (selectedTest.value?.id === test.id) {
    showCreateForm.value = false
    void applyPendingAcPromptFocus(test.id)
    void applyPendingCiDashboardFocus(test.id)
    return
  }

  resultNavigationSeq += 1
  reservedResultHeight.value = resultShellRef.value?.offsetHeight ?? null
  const willLoadResult = Boolean(test.lastRun && test.status !== 'running' && test.status !== 'idle')
  isSelectedResultLoading.value = willLoadResult
  selectedTest.value = test
  showCreateForm.value = false
  // Always drop the previous test's result synchronously. The stale-data
  // flash (rendering test A's testResult under test B's header for ~200ms
  // until the fetch completes) is worse UX than the brief gap. The gap is
  // covered by the reservedResultHeight placeholder rendered in the panel
  // template, so no layout shift either.
  testResult.value = null
  // Same reasoning for the run-history timelines (CI scores and AC mention
  // rates). The watcher commits the new run and history atomically so the
  // panel doesn't render stale or half-loaded.
  ciRunHistory.value = []
  acRunHistory.value = []
  // Reset the scrollable panel to the top so a switch from test A (scrolled
  // mid-page) to test B doesn't drop the user into the middle of B's content.
  // Used to happen incidentally when accordion v-if collapses shrank the page;
  // now that bodies stay mounted (smooth animation), we reset explicitly.
  document.querySelector('.main-content')?.scrollTo({ top: 0, behavior: 'auto' })
}

function isInfrastructureTestId(testId?: string | null): boolean {
  return Boolean(testId && testId.startsWith('activity:'))
}

function infrastructureRunEndpoint(run: InfrastructureActivityRun): string | null {
  if (!run.run_id) return null
  const runId = encodeURIComponent(run.run_id)
  if (run.kind === 'visibility_run') return `/v1/visibility/runs/${runId}?include_probes=true&include_results=true`
  if (run.kind === 'content_run') return `/v1/content-intelligence/runs/${runId}?include_result=true`
  return null
}

function uniqueText(values: unknown[]): string[] {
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

function numericValue(value: unknown): number | null {
  if (value === null || value === undefined || value === '') return null
  const parsed = typeof value === 'number' ? value : Number(value)
  return Number.isFinite(parsed) ? parsed : null
}

function resultTimestamp(run: InfrastructureActivityRun, payload: { completed_at?: string | null; created_at?: string | null }): string {
  return payload.completed_at || payload.created_at || run.completed_at || run.created_at || new Date().toISOString()
}

function syntheticInfrastructureTestBase(
  run: InfrastructureActivityRun,
  payload: { url?: string | null; status?: string | null; created_at?: string | null; completed_at?: string | null },
  testType: TestType,
): ITest {
  const url = payload.url || run.url || ''
  const host = url ? extractHostname(url).replace(/^www\./, '') : ''
  const status = payload.status || run.status || 'completed'
  return {
    id: `activity:${run.kind}:${run.run_id || run.activity_id}`,
    name: run.test_name || run.brand_name || host || run.test_type_label || 'Sleepwalker run',
    rule: null,
    url,
    extractionMode: 'full',
    created: payload.created_at || run.created_at || new Date().toISOString(),
    lastRun: resultTimestamp(run, payload),
    status,
    testType,
    language: 'en',
    country: 'US',
  }
}

function commitInfrastructureResult(
  test: ITest,
  result: TestResult,
  history: { ac?: AcRunHistoryEntry[]; ci?: CiRunHistoryEntry[] },
) {
  activeView.value = 'result'
  showCreateForm.value = false
  reservedResultHeight.value = resultShellRef.value?.offsetHeight ?? null
  isSelectedResultLoading.value = false

  acRunHistory.value = history.ac || []
  ciRunHistory.value = history.ci || []
  selectedAcHistoryIndex.value = Math.max(0, acRunHistory.value.length - 1)
  selectedCiHistoryIndex.value = Math.max(0, ciRunHistory.value.length - 1)
  testResult.value = result
  skipNextInfrastructureResultReload = true
  selectedTest.value = test

  nextTick(() => {
    reservedResultHeight.value = null
    document.querySelector('.main-content')?.scrollTo({ top: 0, behavior: 'auto' })
  })
}

async function selectInfrastructureRun(
  run: InfrastructureActivityRun,
  options: { history?: 'push' | 'restore' } = {},
) {
  const sessionSnapshot = getCurrentUserSession()
  if (!sessionSnapshot || !isUserSessionCurrent(sessionSnapshot)) return
  const endpoint = infrastructureRunEndpoint(run)
  if (!endpoint) {
    setNotification('This run does not have a result endpoint yet.', 4000)
    return
  }

  if (options.history !== 'restore') pushInfrastructureResultRoute(run)
  const requestSeq = ++resultNavigationSeq
  activeView.value = 'result'
  showCreateForm.value = false
  selectedTest.value = null
  reservedResultHeight.value = resultShellRef.value?.offsetHeight ?? null
  isSelectedResultLoading.value = true
  testResult.value = null
  acRunHistory.value = []
  ciRunHistory.value = []

  try {
    if (run.kind === 'visibility_run') {
      const payload = await fetchEngineJson<VisibilityRunStatusPayload>(endpoint)
      if (requestSeq !== resultNavigationSeq || !isUserSessionCurrent(sessionSnapshot)) return
      const caResult = payload.ca_result || {}
      const results = Array.isArray(caResult.results) ? caResult.results : []
      const prompts = uniqueText([
        ...results.map((item: any) => item?.prompt),
        ...(Array.isArray(payload.probes) ? payload.probes.map(item => item?.prompt) : []),
      ])
      const platforms = uniqueText([
        ...results.map((item: any) => item?.platform),
        ...(Array.isArray(payload.probes) ? payload.probes.map(item => item?.platform) : []),
      ])
      const rate = deriveAcRate(results)
      const timestamp = resultTimestamp(run, payload)
      const test: ITest = {
        ...syntheticInfrastructureTestBase(run, payload, 'ai_citations'),
        name: run.test_name || payload.target_entity || extractHostname(payload.url || run.url || '').replace(/^www\./, '') || 'AI Visibility run',
        brandName: payload.target_entity || run.brand_name || null,
        prompts: prompts.length ? prompts : null,
        aiPlatforms: platforms.length ? platforms.join(',') : null,
        lastMentionRate: rate.rate,
        lastMentionedCount: rate.mentioned,
        lastTotalPrompts: rate.total,
        language: payload.language || 'en',
        country: payload.country || 'US',
      }
      const result: TestResult = {
        status: payload.status || 'completed',
        explanation: '',
        url: payload.url || run.url || '',
        rule: null,
        timestamp,
        run_id: payload.run_id || run.run_id || undefined,
        ca_result: caResult,
      }
      commitInfrastructureResult(test, result, {
        ac: [{ ca_result: caResult, date: timestamp }],
      })
      return
    }

    if (run.kind === 'content_run') {
      const payload = await fetchEngineJson<ContentRunStatusPayload>(endpoint)
      if (requestSeq !== resultNavigationSeq || !isUserSessionCurrent(sessionSnapshot)) return
      const score = numericValue(payload.overall_score)
      const band = normalizeBand(payload.overall_band || null) ?? scoreToBand(score)
      const timestamp = resultTimestamp(run, payload)
      const test: ITest = {
        ...syntheticInfrastructureTestBase(run, payload, 'content_intelligence'),
        name: run.test_name || extractHostname(payload.url || run.url || '').replace(/^www\./, '') || 'Content Intelligence run',
        lastScore: score,
        lastBand: band,
        language: payload.language || 'en',
        country: payload.country || 'US',
      }
      const result: TestResult = {
        status: band || payload.status || 'completed',
        explanation: payload.explanation || '',
        url: payload.url || run.url || '',
        rule: null,
        timestamp,
        run_id: payload.run_id || run.run_id || undefined,
        overall_score: score,
        overall_band: band,
        ca_result: payload.ca_result || null,
      }
      commitInfrastructureResult(test, result, {
        ci: [{
          overall_score: score,
          overall_band: band,
          explanation: payload.explanation || '',
          ca_result: payload.ca_result || null,
          date: timestamp,
        }],
      })
    }
  } catch (err) {
    if (requestSeq !== resultNavigationSeq || !isUserSessionCurrent(sessionSnapshot)) return
    console.error('Failed to load infrastructure run result:', err)
    setNotification(err instanceof Error ? err.message : 'Failed to load run result.', 5000)
    isSelectedResultLoading.value = false
    reservedResultHeight.value = null
    applyConsoleViewState('console')
    replaceConsoleRoute('/')
  }
}

function openCreateForm() {
  openCreateFormWithType(
    newTest.value.testType === 'ai_citations' ? 'ai_citations' : 'content_intelligence',
  )
}

function openCreateFormWithType(testType: 'content_intelligence' | 'ai_citations') {
  if (isLockedFromRunning.value) {
    selectConsoleView('usage')
    return
  }
  activeView.value = 'console'
  clearResultPanelState()
  newTest.value.testType = testType
  showCreateForm.value = true
  pushConsoleRoute(pathForNewTest(testType))
  // Imperative sync: the CreateForm prop-watch only fires on value *change*,
  // so clicking the same top-nav action twice in a row (with a post-submit
  // reset() in between) would otherwise leave the wizard on the reset
  // default (content_intelligence). Force the child state to match intent.
  nextTick(() => createFormRef.value?.setTestType?.(testType))
}

function selectConsoleView(view: ConsoleView) {
  if (view === 'result') return
  activeView.value = view
  showCreateForm.value = false
  clearResultPanelState()
  pushConsoleRoute(pathForConsoleView(view))
}

function openOnboardingSetupView(view: Extract<ConsoleView, 'mcp_access' | 'api_access' | 'cli_access'>) {
  selectConsoleView(view)
}

function returnToOnboarding() {
  selectConsoleView('console')
  nextTick(() => {
    document.querySelector('.main-content')?.scrollTo({ top: 0, behavior: 'auto' })
  })
}

function returnToConsole() {
  const route = parseConsoleRoute(window.location.pathname)
  if (
    route.kind === 'result' &&
    resultNavigationRegistry.resolve(route.resultType, window.history.state)
  ) {
    window.history.back()
    return
  }

  applyConsoleViewState('console')
  replaceConsoleRoute('/')
  nextTick(() => {
    document.querySelector('.main-content')?.scrollTo({ top: 0, behavior: 'auto' })
  })
}

function getCoverageClass(score: number): string {
  if (score >= 70) return 'high'
  if (score >= 40) return 'medium'
  return 'low'
}

function extractHostname(url: string): string {
  try { return new window.URL(url).hostname } catch { return url }
}

function isTrendExpanded(index: number): boolean {
  const testId = selectedTest.value?.id
  if (!testId) return false
  return !!expandedTrends.value[testId]?.[`trend-${index}`]
}

function toggleTrend(_e: MouseEvent, index: number) {
  const testId = selectedTest.value?.id
  if (!testId) return
  const key = `trend-${index}`
  const expandedForTest = expandedTrends.value[testId] || {}
  expandedTrends.value[testId] = {
    ...expandedForTest,
    [key]: !expandedForTest[key],
  }
}

function getFocusedCiHistoryIndex(runCreatedAt: string, history: CiRunHistoryEntry[]): number {
  if (!runCreatedAt || history.length === 0) return Math.max(0, history.length - 1)
  const idx = history.findIndex(entry => entry.date === runCreatedAt)
  return idx >= 0 ? idx : Math.max(0, history.length - 1)
}

async function applyPendingCiDashboardFocus(testId?: string) {
  const focus = pendingCiDashboardFocus.value
  if (!focus || focus.testId !== testId || selectedTest.value?.testType !== 'content_intelligence') return

  selectedCiHistoryIndex.value = getFocusedCiHistoryIndex(focus.runCreatedAt, ciRunHistory.value)
  await nextTick()

  if (focus.type === 'ci_trend' && focus.trendIndex != null) {
    const key = `trend-${focus.trendIndex}`
    expandedTrends.value = {
      ...expandedTrends.value,
      [focus.testId]: {
        ...(expandedTrends.value[focus.testId] || {}),
        [key]: true,
      },
    }
    pendingCiDashboardFocus.value = null
    await nextTick()
    document.querySelector(`[data-ci-trend-key="${key}"]`)?.scrollIntoView({ behavior: 'smooth', block: 'center' })
    return
  }

  pendingCiDashboardFocus.value = null
  await nextTick()
  document.querySelector('[data-ci-recommendations-card="true"]')?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

// AC result toggle: multiple cards may be open at once; clicking a header
// only toggles its own card. No auto-close, no scroll compensation needed.
function toggleAcResult(_e: MouseEvent, key: string | number) {
  const next = new Set(expandedAcResultIdx.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  expandedAcResultIdx.value = next
}

function normalizeAcPromptText(prompt: string): string {
  return prompt.trim().replace(/\s+/g, ' ').toLowerCase()
}

function acGroupedKeyPrefix(platform: string): string | null {
  if (platform === 'perplexity') return 'p'
  if (platform === 'openai') return 'o'
  if (platform === 'grok') return 'g'
  if (platform === 'gemini') return 'gm'
  return null
}

function getFocusedAcHistoryIndex(testId: string, history: AcRunHistoryEntry[]): number {
  const fallback = Math.max(0, history.length - 1)
  const focus = pendingAcPromptFocus.value
  if (!focus || focus.testId !== testId || !focus.runCreatedAt) return fallback
  const idx = history.findIndex(entry => entry.date === focus.runCreatedAt)
  return idx >= 0 ? idx : fallback
}

function findAcPromptExpansionKey(focus: AcPromptFocus): string | null {
  if (!focus.platform || !focus.prompt) return null
  const prefix = acGroupedKeyPrefix(focus.platform)
  if (!prefix) return null

  const results = activeAcCaResult.value?.results
  if (!Array.isArray(results)) return null

  const targetPrompt = normalizeAcPromptText(focus.prompt)
  const platformResults = results.filter((r: any) => r?.platform === focus.platform)
  const idx = platformResults.findIndex((r: any) => normalizeAcPromptText(String(r?.prompt || '')) === targetPrompt)
  return idx >= 0 ? `${prefix}-${idx}` : null
}

async function applyPendingAcPromptFocus(testId?: string) {
  const focus = pendingAcPromptFocus.value
  if (!focus || focus.testId !== testId || selectedTest.value?.testType !== 'ai_citations') return

  selectedAcHistoryIndex.value = getFocusedAcHistoryIndex(focus.testId, acRunHistory.value)
  acPlatformView.value = 'all'
  acStatFilter.value = 'none'
  await nextTick()

  const key = findAcPromptExpansionKey(focus)
  if (!key) {
    pendingAcPromptFocus.value = null
    return
  }
  expandedAcResultIdx.value = new Set([key])
  pendingAcPromptFocus.value = null

  await nextTick()
  const target = document.querySelector(`[data-ac-result-key="${key}"]`)
  target?.scrollIntoView({ behavior: 'smooth', block: 'center' })
}

function findTrendDescription(topic: string): string {
  const trend = testResult.value?.ca_result?.trends?.trends?.find(
    (t: any) => t.topic === topic
  )
  return trend?.description || ''
}

// --- Prompt Satisfaction expansion ---
function isPromptExpanded(index: number): boolean {
  const testId = selectedTest.value?.id
  if (!testId) return false
  return !!expandedPrompts.value[testId]?.[String(index)]
}

function togglePrompt(_e: MouseEvent, index: number) {
  const testId = selectedTest.value?.id
  if (!testId) return
  const expandedForTest = expandedPrompts.value[testId] || {}
  expandedPrompts.value[testId] = {
    ...expandedForTest,
    [String(index)]: !expandedForTest[String(index)],
  }
}

// --- CI → AC Bridge ---
function trackInAC() {
  // Belt + suspenders: the button is disabled when over limit, but the
  // handler also short-circuits so any programmatic call (e.g. keyboard)
  // is gated the same way as the top-nav action buttons and sidebar +.
  if (isLockedFromRunning.value) return
  const prompts = testResult.value?.ca_result?.suggested_prompts || []
  const url = selectedTest.value?.url || ''
  if (!prompts.length) return

  // Open create form with AC preset
  openCreateFormWithType('ai_citations')
  newTest.value.url = url

  // Defer to next tick so CreateForm is mounted, then apply template
  nextTick(() => {
    if (createFormRef.value) {
      createFormRef.value.applyACPreset({ url, prompts })
    }
  })
}

// --- AC → CI Bridge ---
function trackInCI() {
  const url = selectedTest.value?.url || ''
  const prompts = selectedTest.value?.prompts || []
  if (!url) return

  // Open create form with CI preset
  openCreateFormWithType('content_intelligence')
  newTest.value.url = url

  // Defer to next tick so CreateForm is mounted, then apply template
  nextTick(() => {
    if (createFormRef.value) {
      createFormRef.value.applyCIPreset({ url, prompts })
    }
  })
}

function getDisplayBand(band: string | null | undefined, score: number | null | undefined): string | null {
  return normalizeBand(band) ?? scoreToBand(score)
}

/** Format AI reasoning text for display (e.g., "blog_post" → "blog post"). */
function formatReasoning(text: string | null | undefined): string {
  if (!text) return ''
  return text.replace(/_/g, ' ')
}

/** Get band for AC mention rate (0-100%): uses filtered summary to match displayed value. */
const acMentionRateBand = computed(() => {
  const rate = acFilteredSummary.value.mention_rate
  return rate != null ? visibilityRateToBand(rate) : null
})

/** Strip citation markers like [1], [2][3] and normalize whitespace (shared utility). */
function stripCitations(text: string): string {
  // Remove citation markers like [1], [2][3]
  let cleaned = text.replace(/\[\d+\]/g, '')
  // Collapse multiple spaces
  cleaned = cleaned.replace(/ {2,}/g, ' ')
  // Trim space before punctuation
  cleaned = cleaned.replace(/\s+([.,;:!?])/g, '$1')
  return cleaned.trim()
}

/** Fix malformed link text from AI responses (e.g., 'example.com">https://example.com' → 'https://example.com'). */
function fixMalformedLinkText(text: string): string {
  // Strip domain.tld"> prefix (plain, HTML-encoded, and markdown-escaped variants)
  let t = text
  // Unsafe markdown links are reduced to their visible label before rendering.
  t = t.replace(/\[([^\]]+)\]\(\s*(?:javascript|data|vbscript):[^)]*\)/gi, '$1')
  // Plain: example.com">...
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}">/gi, '')
  // HTML-encoded: example.com&quot;&gt;...
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}&quot;&gt;/gi, '')
  // Partial encode: example.com"&gt;...  or  example.com&quot;>...
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}"&gt;/gi, '')
  t = t.replace(/[a-z0-9.-]+\.[a-z]{2,}&quot;>/gi, '')
  return t
}

/** Truncate a citation URL for display so layout-breaking SAML/SSO links stay bounded. */
function truncateCitation(url: string, max = 150): string {
  if (!url) return ''
  return url.length > max ? url.slice(0, max) + '…' : url
}

/** Render markdown and highlight brand, URL, and domain mentions in text with yellow background. */
function highlightMentions(text: string, brandName: string, url: string, domain: string, _citationUrlMode = false): string {
  if (!text) return ''
  // Fix malformed link text from AI responses (before any parsing)
  let cleaned = fixMalformedLinkText(text)
  // Strip citation markers (same as CI does)
  cleaned = stripCitations(cleaned)
  // Render markdown to HTML; force all links into a new tab.
  const html = sanitizeRenderedHtml(openLinksInNewTab(marked.parse(cleaned, { async: false }) as string))
  // Then highlight mentions
  const escapeRegex = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  // Convert special characters to HTML entities for matching (e.g., & → &amp;)
  const toHtmlEntities = (s: string) => {
    const div = document.createElement('div')
    div.textContent = s
    return div.innerHTML
  }
  const buildTokenBrandPattern = (s: string) => {
    const tokens = s.toLowerCase().match(/[a-z0-9]+/g) || []
    if (!tokens.length) return ''
    return `(?<![A-Za-z0-9])${tokens.map(escapeRegex).join('[^A-Za-z0-9]+')}(?![A-Za-z0-9])`
  }
  // Sort by length descending so longer patterns (full URL / www.domain) are
  // tried before shorter ones (brand name). Regex alternation is leftmost-first,
  // so without sorting, a brand substring inside a domain would win and leave
  // the surrounding "www." / TLD unhighlighted.
  // URL/domain patterns: normalize the stored URL to apex (strip scheme +
  // leading www. + trailing slash), then re-add scheme and www. as optional
  // prefixes. Host-boundary assertions (HOST_LB / HOST_LA) prevent matching
  // when the apex sits inside a longer hostname, so `acmemobile.test` will not
  // light up inside `shop.acmemobile.test`, aligning the highlighter with the
  // backend's strict apex-only `_classify_citation_urls` semantics. Brand
  // matching is case-insensitive but token-boundary-aware, so "ACME" matches
  // tracked "Acme" without matching "acme" inside "Acmeville".
  const HOST_LB = '(?<![a-z0-9.-])'
  const HOST_LA = '(?![a-z0-9.-])'
  const urlBareApex = url.replace(/^https?:\/\//, '').replace(/^www\./, '').replace(/\/$/, '')
  const urlBare = escapeRegex(toHtmlEntities(urlBareApex))
  const urlPattern = urlBare ? `${HOST_LB}(?:https?:\\/\\/)?(?:www\\.)?${urlBare}${HOST_LA}` : ''
  const domainBare = escapeRegex(toHtmlEntities(domain))
  const domainPattern = domainBare ? `${HOST_LB}(?:https?:\\/\\/)?(?:www\\.)?${domainBare}${HOST_LA}` : ''
  const brandEntity = toHtmlEntities(brandName)
  const brandPattern = buildTokenBrandPattern(brandEntity)
  const patterns = [
    brandPattern,
    urlPattern,
    domainPattern,
  ].filter(p => p.length > 0).sort((a, b) => b.length - a.length)
  if (!patterns.length) return html
  const regex = new RegExp(`(${patterns.join('|')})`, 'gi')
  // Only highlight in text nodes, never inside HTML tags/attributes
  return sanitizeRenderedHtml(html.split(/(<[^>]*>)/).map(part =>
    part.startsWith('<') ? part : part.replace(regex, (match) => {
      // URL/domain and brand matches are case-insensitive. Brand/name matches
      // still require complete tokens via brandPattern.
      return `<mark class="ac-highlight">${match}</mark>`
    })
  ).join(''))
}

/**
 * Detect an upstream-failed AC result. Backend writes a non-empty `error`
 * string and an empty `response_text` when an LLM call exhausts retries
 * (e.g. OpenAI gpt-4o-search-preview transient 5xx). The viewer should
 * surface this rather than render a blank panel.
 */
function acIsErrored(r: any): boolean {
  if (!r) return false
  const err = typeof r.error === 'string' ? r.error.trim() : ''
  if (err.length > 0) return true
  if (typeof r.__has_response === 'boolean') return !r.__has_response
  const text = typeof r.response_text === 'string' ? r.response_text : ''
  return text.length === 0
}

/** Derive AC mention metrics from a results array, EXCLUDING errored prompts.
 *
 * Errored prompts (provider 5xx/timeout) don't count toward the rate
 * denominator because they reflect platform reliability, not brand visibility.
 * The raw count of errored prompts is returned separately so callers can
 * surface it. Returns rate=null when no successful prompts exist (caller
 * decides whether to render '-', preserve a previous value, etc.).
 */
function deriveAcRate(results: any[] | undefined | null): {
  rate: number | null
  mentioned: number
  total: number
  errored: number
} {
  const arr = Array.isArray(results) ? results : []
  let errored = 0
  let mentioned = 0
  let total = 0
  for (const r of arr) {
    if (acIsErrored(r)) {
      errored++
      continue
    }
    total++
    if (r?.mentioned) mentioned++
  }
  // Round UP to nearest whole percent (e.g. 6.1% → 7%) per product rule.
  const rate = total > 0 ? Math.ceil(mentioned / total * 100) : null
  return { rate, mentioned, total, errored }
}

/** Friendly platform label for error copy. */
function acPlatformLabel(r: any): string {
  if (r?.platform === 'openai') return 'ChatGPT'
  if (r?.platform === 'perplexity') return 'Perplexity'
  if (r?.platform === 'grok') return 'Grok'
  if (r?.platform === 'gemini') return 'Gemini'
  return 'Provider'
}

// --- Sequential CI delta helpers ---

/** The delta object from the comparison layer (null on first run or missing data). */
function getDelta(): Record<string, any> | null {
  return testResult.value?.ca_result?.delta ?? null
}

function getBandChangeDirection(currentScore: number | null | undefined, delta: number | null | undefined): 'up' | 'down' | 'same' | null {
  if (currentScore == null || delta == null) return null
  const currentBand = scoreToBand(currentScore)
  const previousBand = scoreToBand(currentScore - delta)
  const currentRank = bandRank(currentBand)
  const previousRank = bandRank(previousBand)
  if (currentRank == null || previousRank == null) return null
  if (currentRank > previousRank) return 'up'
  if (currentRank < previousRank) return 'down'
  return 'same'
}

function getOverallBandChangeDirection(): 'up' | 'down' | 'same' | null {
  return getBandChangeDirection(testResult.value?.overall_score, getDelta()?.overall_score_delta)
}

function getOverallBandChangeLabel(): string {
  const direction = getOverallBandChangeDirection()
  if (direction === 'up') return 'Band improved'
  if (direction === 'down') return 'Band declined'
  return 'No band change'
}

/** Check if a trend is in the delta's new_meaningful_trends list (by canonical_id). */
function isNewMeaningfulTrend(canonicalId: string): boolean {
  const delta = getDelta()
  if (!delta?.new_meaningful_trends?.length) return false
  return delta.new_meaningful_trends.some((t: any) => t.canonical_id === canonicalId)
}

</script>

<style scoped>
/* Muted one-line run-details caption at the bottom of the AC result body.
   States which model answered on each platform. */
.ac-run-details {
  margin-top: 8px;
  padding-top: 12px;
  border-top: 1px solid var(--border);
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-muted);
}

.app-loading {
  position: fixed;
  inset: 0;
  width: 100%;
  height: 100vh;
  height: 100dvh;
  min-height: 100vh;
  min-height: 100dvh;
  background: var(--bg-primary, #0a0a0a);
  display: flex;
  align-items: center;
  justify-content: center;
  overflow: hidden;
  overscroll-behavior: none;
  z-index: 9999;
}

.app-loading-logo {
  width: 200px;
  max-width: 50vw;
  height: auto;
  /* Subtle breathing pulse: opacity does the lifting (no layout cost),
     scale gives a hint of motion. 1.6s feels human, not anxious. */
  animation: app-loading-pulse 1.6s ease-in-out infinite;
  /* Don't intercept clicks/drags during the brief loading window. */
  pointer-events: none;
  user-select: none;
}

@keyframes app-loading-pulse {
  0%, 100% { opacity: 0.45; transform: scale(0.985); }
  50%      { opacity: 1;    transform: scale(1); }
}

/* Respect users who've asked the OS to reduce motion. */
@media (prefers-reduced-motion: reduce) {
  .app-loading-logo {
    animation: none;
    opacity: 0.85;
  }
}

.result-shell,
.result-report {
  min-width: 0;
  width: 100%;
}

.result-back-btn {
  appearance: none;
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  width: fit-content;
  min-height: 32px;
  padding: 7px 11px;
  border: 1px solid var(--border);
  border-radius: 999px;
  background: var(--interactive-surface);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 650;
  line-height: 1;
  cursor: pointer;
  transition: background 0.16s ease, border-color 0.16s ease, color 0.16s ease, transform 0.16s ease;
}

.result-back-btn:hover {
  background: var(--interactive-hover);
  border-color: var(--text-muted);
  color: var(--text-primary);
  transform: translateY(-1px);
}

.result-back-btn:focus-visible {
  outline: 2px solid var(--text-muted);
  outline-offset: 2px;
}

.console-panel-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  width: 100%;
  min-width: 0;
}

.onboarding-return-btn {
  width: 100%;
  max-width: var(--width-content-max);
  min-height: 34px;
  margin: 0 auto 14px;
  display: inline-flex;
  align-items: center;
  gap: 7px;
  padding: 7px 0;
  border: 0;
  background: transparent;
  color: var(--text-secondary);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  text-align: left;
  cursor: pointer;
}

.onboarding-return-btn:hover {
  color: var(--text-primary);
}

.onboarding-return-btn:focus-visible,
.workspace-load-error button:focus-visible {
  outline: 2px solid var(--text-muted);
  outline-offset: 2px;
}

.workspace-load-error {
  width: 100%;
  max-width: 680px;
  margin: auto;
  display: grid;
  grid-template-columns: auto minmax(0, 1fr) auto;
  align-items: center;
  gap: 16px;
  padding: 20px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface-3);
  color: var(--text-secondary);
}

.workspace-load-error h1,
.workspace-load-error p {
  margin: 0;
}

.workspace-load-error h1 {
  color: var(--text-primary);
  font-size: 16px;
  font-weight: 650;
}

.workspace-load-error p {
  margin-top: 4px;
  font-size: 13px;
  line-height: 1.45;
}

.workspace-load-error button {
  min-height: 36px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--interactive-surface);
  color: var(--text-primary);
  font: inherit;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
}

.workspace-load-error button:hover:not(:disabled) {
  border-color: var(--text-muted);
  background: var(--interactive-hover);
}

.workspace-load-error button:disabled {
  opacity: 0.5;
  cursor: not-allowed;
}

.console-panel-enter-active,
.console-panel-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}

.console-panel-enter-from {
  opacity: 0;
  transform: translateY(5px);
}

.console-panel-leave-to {
  opacity: 0;
  transform: translateY(-3px);
}

.console-panel-enter-to,
.console-panel-leave-from {
  opacity: 1;
  transform: translateY(0);
}

@media (prefers-reduced-motion: reduce) {
  .console-panel-enter-active,
  .console-panel-leave-active {
    transition: none;
  }

  .console-panel-enter-from,
  .console-panel-leave-to,
  .console-panel-enter-to,
  .console-panel-leave-from {
    transform: none;
  }
}

@media (max-width: 640px) {
  .workspace-load-error {
    grid-template-columns: auto minmax(0, 1fr);
  }

  .workspace-load-error button {
    grid-column: 1 / -1;
    width: 100%;
  }
}

.result-report > * {
  min-width: 0;
}
.result-history-card,
.run-timeline {
  min-width: 0;
  width: 100%;
}

.slide-enter-active,
.slide-leave-active {
  transition: all 0.3s ease-out;
}

.slide-enter-from {
  transform: translate(-50%, -150%);
  opacity: 0;
}

.slide-leave-to {
  transform: translate(-50%, -150%);
  opacity: 0;
}

.slide-enter-to,
.slide-leave-from {
  transform: translate(-50%, 0);
  opacity: 1;
}

/* Content Intelligence Report */
/* CI Score Circle: brand band variants */
.ci-score-circle {
  display: flex; align-items: center; justify-content: center;
  width: 72px; height: 72px; border-radius: 50%;
  border: 3px solid var(--border); flex-shrink: 0;
}
.ci-score-circle.band-strong { border-color: #22c55e; color: #22c55e; background: rgba(34, 197, 94, 0.08); }
.ci-score-circle.band-good { border-color: #3b82f6; color: #3b82f6; background: rgba(59, 130, 246, 0.08); }
.ci-score-circle.band-average { border-color: #f59e0b; color: #f59e0b; background: rgba(245, 158, 11, 0.08); }
.ci-score-circle.band-weak { border-color: #f97316; color: #f97316; background: rgba(249, 115, 22, 0.08); }
.ci-score-circle.band-critical { border-color: #ef4444; color: #ef4444; background: rgba(239, 68, 68, 0.08); }
.score-letter { font-size: 28px; font-weight: 700; line-height: 1; }

/* CI Band label */
.ci-band { font-weight: 600; font-size: 15px; color: var(--text-primary); }

/* CI Band pill: large trend-pill style for overall score */
.ci-band-pill {
  display: inline-flex;
  align-items: center;
  font-size: 14px;
  font-weight: 700;
  text-transform: capitalize;
  padding: 8px 16px;
  border-radius: 12px;
  white-space: nowrap;
  flex-shrink: 0;
}
.ci-band-pill.band-strong { color: #22c55e; background: rgba(34, 197, 94, 0.15); }
.ci-band-pill.band-good { color: #3b82f6; background: rgba(59, 130, 246, 0.15); }
.ci-band-pill.band-average { color: #f59e0b; background: rgba(245, 158, 11, 0.15); }
.ci-band-pill.band-weak { color: #f97316; background: rgba(249, 115, 22, 0.15); }
.ci-band-pill.band-critical { color: #ef4444; background: rgba(239, 68, 68, 0.15); }

.ci-score-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 20px;
  border: 0;
  border-radius: 14px;
  background: var(--surface-3);
}
.ci-score-card-eyebrow {
  color: var(--text-muted);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.08em;
  text-transform: uppercase;
}
.ci-score-main { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.ci-score-value { color: var(--text-primary); font-size: 42px; font-weight: 750; line-height: 0.95; }
.ci-score-band-value { font-size: 34px; letter-spacing: -0.04em; text-transform: capitalize; }
.ci-score-label { margin: 0; color: var(--text-secondary); font-size: 13px; line-height: 1.45; }
.ci-score-card.band-strong { background: rgba(34, 197, 94, 0.10); }
.ci-score-card.band-good { background: rgba(59, 130, 246, 0.10); }
.ci-score-card.band-average { background: rgba(245, 158, 11, 0.10); }
.ci-score-card.band-weak { background: rgba(249, 115, 22, 0.10); }
.ci-score-card.band-critical { background: rgba(239, 68, 68, 0.10); }
.ci-score-card.band-strong .ci-score-value { color: #22c55e; }
.ci-score-card.band-good .ci-score-value { color: #3b82f6; }
.ci-score-card.band-average .ci-score-value { color: #f59e0b; }
.ci-score-card.band-weak .ci-score-value { color: #f97316; }
.ci-score-card.band-critical .ci-score-value { color: #ef4444; }

/* CI Section heading: shared by TM too */
.ci-section-h4 { font-size: 13px; font-weight: 600; color: var(--text-primary); margin: 0; text-transform: uppercase; letter-spacing: 0.04em; }

/* CI Dimension cards */
.ci-dimension {
  padding: 16px;
  background: var(--surface-3);
  border: 0;
  border-radius: 10px;
}
.ci-recommendations-card { grid-column: 1 / -1; }
.dim-label { font-size: 14px; font-weight: 500; color: var(--text-primary); }
.dim-score { font-size: 14px; font-weight: 600; color: var(--text-secondary); }
.dim-detail { font-size: 14px; color: var(--text-secondary); line-height: 1.5; }

/* Purple highlight for CI dimension cards */
.ci-dimension.ci-highlight {
  border: 0;
  background: rgba(167, 139, 250, 0.07);
}

/* Section frame (wraps trend/prompt groups) */
.ci-section-frame {
  padding: 16px;
  background: var(--surface-2);
  border: 0;
  border-radius: 12px;
}

/* Accordion shell: pure CSS grid trick used by AC + CI result bodies.
   Mirrors the sidebar's .group-tests pattern so the feel matches. The
   inner wrapper carries overflow: hidden + min-height: 0 so the body
   keeps its intrinsic height for the transition target. Bodies stay
   mounted (closed = grid-template-rows: 0fr) so toggling is one CSS
   class change: no JS, no scrollHeight read, no v-if mount cost
   stealing the first animation frame. */
.accordion-shell {
  display: grid;
  grid-template-rows: 0fr;
  transition: grid-template-rows 0.33s ease;
}
.accordion-shell.open {
  grid-template-rows: 1fr;
}
.accordion-shell-inner {
  min-height: 0;
  overflow: hidden;
}
@media (prefers-reduced-motion: reduce) {
  .accordion-shell { transition: none; }
}

/* Trend cards (collapsible) */
.ci-trend-card {
  background: var(--interactive-surface);
  border: 0;
  border-radius: 10px;
  overflow: hidden;
}
.trend-card-header, .prompt-card-header {
  display: flex; align-items: center; gap: 8px;
  padding: 12px 16px; cursor: pointer; user-select: none;
}
.trend-card-header:hover, .prompt-card-header:hover { background: var(--interactive-hover); }
.trend-name { font-size: 14px; font-weight: 500; color: var(--text-primary); flex: 1; }
.trend-chevron { font-size: 14px; color: var(--text-muted); transition: transform 0.2s; }
.trend-chevron.open { transform: rotate(180deg); }
.trend-card-body {
  padding: 12px 16px 16px; font-size: 14px; line-height: 1.6;
  color: var(--text-secondary); border-top: 0;
}
.trend-description { margin-bottom: 16px; }
.prompt-match-reason {
  margin-bottom: 14px;
  padding: 10px 12px;
  background: rgba(168, 139, 250, 0.08);
  border-left: 3px solid #a78bfa;
  border-radius: 4px;
  font-size: 14px;
  color: var(--text-secondary);
  line-height: 1.5;
}
.trend-section { margin-bottom: 14px; }
.trend-section:last-child { margin-bottom: 0; }
.trend-section-text { margin: 6px 0 0 0; line-height: 1.6; }

/* Sources */
.citation-link { font-size: 13px; color: var(--text-secondary); text-decoration: underline; }
.citation-link:hover { color: var(--text-primary); }

/* Recommendations */
.ci-recommendations { margin: 0; padding-left: 20px; display: grid; gap: 12px; }
.ci-recommendations li { font-size: 14px; color: var(--text-secondary); line-height: 1.6; }

/* Technical Monitoring Report: summary card brand variants */
.tm-summary-card {
  display: grid; gap: 16px; padding: 16px;
  background: var(--surface-3);
  border: 1px solid var(--border); border-radius: 10px;
}
.tm-summary-card.tm-pass { border-color: rgba(34, 197, 94, 0.28); background: rgba(34, 197, 94, 0.08); }
.tm-summary-card.tm-fail { border-color: rgba(239, 68, 68, 0.28); background: rgba(239, 68, 68, 0.08); }
.tm-summary-card.tm-denied,
.tm-summary-card.tm-site_error { border-color: rgba(239, 68, 68, 0.28); background: rgba(239, 68, 68, 0.08); }

.tm-eyebrow { margin: 0; font-size: 12px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase; color: var(--text-muted); }

.tm-status-pill {
  display: inline-flex; align-items: center; gap: 8px;
  padding: 8px 12px; border-radius: 999px;
  border: 1px solid var(--border); color: var(--text-primary);
  white-space: nowrap; flex-shrink: 0;
}
.tm-status-pill.tm-pass { color: #22c55e; border-color: rgba(34, 197, 94, 0.28); }
.tm-status-pill.tm-fail { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }
.tm-status-pill.tm-denied,
.tm-status-pill.tm-site_error { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }

.run-timeline-label { font-weight: 400; color: var(--text-muted); font-size: 11px; letter-spacing: 0.03em; }

/* TM cards & meta */
.tm-card { display: grid; gap: 12px; padding: 16px; background: var(--surface-3); border: 1px solid var(--border); border-radius: 10px; }
.tm-card h4 { margin: 0; font-size: 13px; font-weight: 600; color: var(--text-primary); text-transform: uppercase; letter-spacing: 0.04em; }
.tm-card-copy { margin: 0; font-size: 14px; line-height: 1.7; color: var(--text-secondary); }
.tm-section-h4 { margin: 0; font-size: 13px; font-weight: 600; color: var(--text-primary); text-transform: uppercase; letter-spacing: 0.04em; }

/* Whitelist link in denied card */
.whitelist-link {
  color: var(--accent); text-decoration: none; font-weight: 500;
  display: inline-flex; align-items: center; gap: 3px;
}
.whitelist-link:hover { text-decoration: underline; }
.whitelist-link svg { flex-shrink: 0; }

.tm-meta-label { font-size: 12px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--text-muted); }
.tm-meta-value { font-size: 13px; line-height: 1.6; color: var(--text-primary); word-break: break-word; }

/* AI suggestion badge */
.tm-ai-badge {
  display: inline-flex; align-items: center; gap: 5px;
  font-size: 11px; font-weight: 500; color: var(--text-muted);
  background: var(--surface-4);
  border: 1px solid var(--border); border-radius: 6px;
  padding: 3px 8px; white-space: nowrap; letter-spacing: 0.02em;
}

/* Timeline connector (shared) */
.run-timeline-connector {
  flex: 1; height: 2px; background: var(--border);
  margin-top: 10px; min-width: 20px;
}
.ci-connector { margin-top: 10px; }
.ac-connector { margin-top: 10px; }

/* Timeline pills (replacing circles) */
.timeline-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  padding: 4px 8px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 700;
  line-height: 1;
  min-width: 28px;
}
.timeline-pill.band-strong { color: #22c55e; background: rgba(34, 197, 94, 0.12); }
.timeline-pill.band-good { color: #3b82f6; background: rgba(59, 130, 246, 0.12); }
.timeline-pill.band-average { color: #f59e0b; background: rgba(245, 158, 11, 0.12); }
.timeline-pill.band-weak { color: #f97316; background: rgba(249, 115, 22, 0.12); }
.timeline-pill.band-critical { color: #ef4444; background: rgba(239, 68, 68, 0.12); }
.timeline-pill-empty { color: var(--text-muted); background: var(--surface-4); }

/* AC Timeline pills: hover + selected states */
.timeline-pill {
  transition: transform 0.1s ease, box-shadow 0.1s ease;
}
.cursor-pointer .timeline-pill:hover {
  transform: scale(1.08);
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.15);
}
/* AC timeline selected state (green) */
.timeline-pill-selected {
  outline: 1.5px solid var(--ac-primary);
  outline-offset: 2px;
}
/* CI timeline selected state (purple) */
.timeline-pill-selected-ci {
  outline: 1.5px solid var(--ci-primary);
  outline-offset: 2px;
}
/* Bold date when pill is selected (AC or CI) */
.cursor-pointer:has(.timeline-pill-selected) .text-text-muted,
.cursor-pointer:has(.timeline-pill-selected-ci) .text-text-muted {
  font-weight: 600;
  color: var(--text-secondary);
}

/* Large score pill (replacing ci-score-circle) */
.score-pill-lg {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px 24px;
  border-radius: 8px;
  font-size: 28px;
  font-weight: 700;
  line-height: 1;
  flex-shrink: 0;
}
.score-pill-lg.band-strong { color: #22c55e; background: rgba(34, 197, 94, 0.12); }
.score-pill-lg.band-good { color: #3b82f6; background: rgba(59, 130, 246, 0.12); }
.score-pill-lg.band-average { color: #f59e0b; background: rgba(245, 158, 11, 0.12); }
.score-pill-lg.band-weak { color: #f97316; background: rgba(249, 115, 22, 0.12); }
.score-pill-lg.band-critical { color: #ef4444; background: rgba(239, 68, 68, 0.12); }

/* Sequential CI: delta indicators */
.delta-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  font-size: 12px;
  font-weight: 600;
  width: 22px;
  height: 22px;
  border-radius: 10px;
}
.delta-up { color: #22c55e; }
.delta-down { color: #ef4444; }
.delta-same { color: var(--text-muted); }

.status-band-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  font-size: 10px;
  font-weight: 700;
  color: #fff;
}

.status-band-badge.band-strong { background: #22c55e; }
.status-band-badge.band-good { background: #3b82f6; }
.status-band-badge.band-average { background: #f59e0b; }
.status-band-badge.band-weak { background: #f97316; }
.status-band-badge.band-critical { background: #ef4444; }

.value.band-strong,
.status-text.band-strong,
.ci-band.band-strong,
.dim-score.band-strong { color: #22c55e; }

.value.band-good,
.status-text.band-good,
.ci-band.band-good,
.dim-score.band-good { color: #3b82f6; }

.value.band-average,
.status-text.band-average,
.ci-band.band-average,
.dim-score.band-average { color: #f59e0b; }

.value.band-weak,
.status-text.band-weak,
.ci-band.band-weak,
.dim-score.band-weak { color: #f97316; }

.value.band-critical,
.status-text.band-critical,
.ci-band.band-critical,
.dim-score.band-critical { color: #ef4444; }

/* NEW badge for trends & recommendations */
.new-badge {
  display: inline-flex;
  align-items: center;
  gap: 3px;
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: #a78bfa;
  background: rgba(167, 139, 250, 0.15);
  padding: 1px 6px;
  border-radius: 8px;
  margin-right: 8px;
  white-space: nowrap;
}
.rec-new { margin-right: 4px; }

/* Highlight border for new actionable trends */
.trend-new { border-color: rgba(167, 139, 250, 0.28); }

/* Trend Gap/Action pill badges */
.trend-pill {
  display: inline-flex;
  align-items: center;
  font-size: 10px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  padding: 2px 8px;
  border-radius: 8px;
  margin-right: 8px;
  white-space: nowrap;
  flex-shrink: 0;
}
.trend-pill-gap {
  color: #f97316;
  background: rgba(249, 115, 22, 0.15);
}
.trend-pill-action {
  color: #22c55e;
  background: rgba(34, 197, 94, 0.15);
}

/* Track in AC button: glowing animated (green = AC) */
.track-in-ac-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #22c55e;
  background: rgba(34, 197, 94, 0.1);
  border: 1px solid rgba(34, 197, 94, 0.3);
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.2s ease;
  position: relative;
  overflow: hidden;
  flex-shrink: 0;
}
.track-in-ac-btn::before {
  content: '';
  position: absolute;
  inset: -2px;
  border-radius: 10px;
  background: linear-gradient(90deg, transparent, rgba(34, 197, 94, 0.4), transparent);
  animation: glow-sweep 2s ease-in-out infinite;
  z-index: -1;
}
.track-in-ac-btn:hover {
  background: rgba(34, 197, 94, 0.2);
  border-color: rgba(34, 197, 94, 0.5);
  box-shadow: 0 0 16px rgba(34, 197, 94, 0.3);
}
/* Locked: kill the glow sweep, mute the color, block the click affordance. */
.track-in-ac-btn:disabled,
.track-in-ac-btn.is-locked {
  color: var(--text-muted);
  background: transparent;
  border-color: var(--surface-20);
  opacity: 0.5;
  cursor: not-allowed;
}
.track-in-ac-btn:disabled::before,
.track-in-ac-btn.is-locked::before {
  animation: none;
  opacity: 0;
}
.track-in-ac-btn:disabled:hover,
.track-in-ac-btn.is-locked:hover {
  background: transparent;
  border-color: var(--surface-20);
  box-shadow: none;
}
@keyframes glow-sweep {
  0%, 100% { transform: translateX(-100%); opacity: 0; }
  50% { transform: translateX(100%); opacity: 1; }
}

/* Track in CI button: glowing animated (green) */
.track-in-ci-btn {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 12px;
  font-size: 12px;
  font-weight: 600;
  color: #22c55e;
  background: rgba(34, 197, 94, 0.1);
  border: 1px solid rgba(34, 197, 94, 0.3);
  border-radius: 8px;
  cursor: pointer;
  transition: all 0.2s ease;
  position: relative;
  overflow: hidden;
  flex-shrink: 0;
}
.track-in-ci-btn::before {
  content: '';
  position: absolute;
  inset: -2px;
  border-radius: 10px;
  background: linear-gradient(90deg, transparent, rgba(34, 197, 94, 0.4), transparent);
  animation: glow-sweep 2s ease-in-out infinite;
  z-index: -1;
}
.track-in-ci-btn:hover {
  background: rgba(34, 197, 94, 0.2);
  border-color: rgba(34, 197, 94, 0.5);
  box-shadow: 0 0 16px rgba(34, 197, 94, 0.3);
}

/* AI Citations results */
.ac-mention-rate {
  position: relative;
  overflow: hidden;
  text-align: left;
  padding: 20px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
}
.ac-rate-value { font-size: 42px; font-weight: 750; color: var(--text-primary); line-height: 0.95; }
.ac-mention-rate.band-strong .ac-rate-value { color: #22c55e; }
.ac-mention-rate.band-good .ac-rate-value { color: #3b82f6; }
.ac-mention-rate.band-average .ac-rate-value { color: #f59e0b; }
.ac-mention-rate.band-weak .ac-rate-value { color: #f97316; }
.ac-mention-rate.band-critical .ac-rate-value { color: #ef4444; }
.ac-rate-label { font-size: 11px; font-weight: 700; color: var(--text-muted); margin-top: 8px; text-transform: uppercase; letter-spacing: 0.08em; }
.ac-rate-detail { font-size: 13px; color: var(--text-secondary); margin-top: 8px; }
.ac-mention-rate.band-strong { background: rgba(34, 197, 94, 0.10); }
.ac-mention-rate.band-good { background: rgba(59, 130, 246, 0.10); }
.ac-mention-rate.band-average { background: rgba(245, 158, 11, 0.10); }
.ac-mention-rate.band-weak { background: rgba(249, 115, 22, 0.10); }
.ac-mention-rate.band-critical { background: rgba(239, 68, 68, 0.10); }
.ac-mention-rate.band-strong { --ac-rate-color: #22c55e; --ac-rate-soft: rgba(34, 197, 94, 0.16); }
.ac-mention-rate.band-good { --ac-rate-color: #3b82f6; --ac-rate-soft: rgba(59, 130, 246, 0.16); }
.ac-mention-rate.band-average { --ac-rate-color: #f59e0b; --ac-rate-soft: rgba(245, 158, 11, 0.16); }
.ac-mention-rate.band-weak { --ac-rate-color: #f97316; --ac-rate-soft: rgba(249, 115, 22, 0.16); }
.ac-mention-rate.band-critical { --ac-rate-color: #ef4444; --ac-rate-soft: rgba(239, 68, 68, 0.16); }

.ac-mention-summary-shell { width: 100%; }
.ac-mention-summary-card {
  min-height: 132px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 20px 36px;
  text-align: center;
  background:
    radial-gradient(circle at 50% 0%, var(--ac-rate-soft, rgba(34, 197, 94, 0.14)) 0%, transparent 46%),
    linear-gradient(180deg, var(--surface-3) 0%, var(--surface-2) 100%);
  border: 0;
  box-shadow: none;
  transition: background 0.28s ease, border-color 0.28s ease, box-shadow 0.28s ease;
}
.ac-mention-summary-content {
  width: min(520px, 100%);
  position: relative;
  z-index: 1;
}
.ac-mention-summary-card .ac-rate-label {
  margin-top: 0;
  color: var(--ac-rate-color, #22c55e);
}
.ac-mention-summary-card .ac-rate-value {
  margin-top: 6px;
  font-size: clamp(38px, 5vw, 52px);
  letter-spacing: -0.06em;
}
.ac-rate-bar {
  width: 100%;
  height: 6px;
  margin-top: 12px;
  background: rgba(128, 128, 128, 0.14);
  border-radius: 999px;
  overflow: hidden;
}
.ac-rate-bar span {
  display: block;
  height: 100%;
  border-radius: inherit;
  background: var(--ac-rate-color, #22c55e);
  box-shadow: 0 0 18px color-mix(in srgb, var(--ac-rate-color, #22c55e) 40%, transparent);
  transition: width 0.52s cubic-bezier(0.22, 1, 0.36, 1);
}
.ac-mention-summary-card .ac-rate-detail {
  margin-top: 10px;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 650;
}
.ac-mention-summary-card .ac-rate-detail-errored {
  margin-top: 6px;
  color: var(--text-muted);
  font-weight: 500;
}
.ac-mention-platform-logo {
  position: absolute;
  top: 16px;
  right: 16px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 38px;
  height: 38px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.05);
  color: var(--platform-color, var(--text-primary));
}
.ac-mention-platform-logo svg { width: 20px; height: 20px; }

.ac-mention-hero {
  min-height: 152px;
  padding: 22px 20px 20px 30px;
  background:
    radial-gradient(circle at 18% 10%, var(--ac-rate-soft, rgba(34, 197, 94, 0.14)) 0%, transparent 42%),
    linear-gradient(180deg, var(--surface-3) 0%, var(--surface-2) 100%);
  border: 1px solid color-mix(in srgb, var(--ac-rate-color, #22c55e) 34%, transparent);
  box-shadow: 0 16px 42px rgba(0, 0, 0, 0.12), inset 0 1px 0 rgba(255, 255, 255, 0.04);
}
.ac-mention-hero-rail {
  position: absolute;
  left: 12px;
  top: 16px;
  bottom: 16px;
  width: 6px;
  border-radius: 999px;
  background: rgba(128, 128, 128, 0.14);
  overflow: hidden;
}
.ac-mention-hero-rail span {
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: var(--ac-rate-fill, 0%);
  border-radius: inherit;
  background: var(--ac-rate-color, #22c55e);
  box-shadow: 0 0 18px color-mix(in srgb, var(--ac-rate-color, #22c55e) 45%, transparent);
  transition: height 0.52s cubic-bezier(0.22, 1, 0.36, 1);
}
.ac-mention-hero-content {
  position: relative;
  z-index: 1;
  min-width: 0;
}
.ac-mention-hero .ac-rate-label { color: var(--ac-rate-color, #22c55e); }
.ac-mention-hero .ac-rate-value {
  margin-top: 10px;
  font-size: clamp(42px, 5vw, 58px);
  letter-spacing: -0.06em;
}
.ac-mention-hero .ac-rate-detail {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  margin-top: 12px;
  padding: 6px 9px;
  border-radius: 999px;
  background: rgba(128, 128, 128, 0.10);
  color: var(--text-secondary);
  font-size: 12px;
  font-weight: 650;
}
.ac-mention-hero .ac-rate-detail-errored {
  background: transparent;
  padding: 0;
  color: var(--text-muted);
}

.ac-total-card-enter-active,
.ac-total-card-leave-active {
  transition: opacity 0.26s ease, transform 0.26s ease;
}
.ac-total-card-leave-active {
  position: absolute;
  width: min(360px, 100%);
  pointer-events: none;
}
.ac-total-card-enter-from,
.ac-total-card-leave-to {
  opacity: 0;
  transform: translateY(-8px) scale(0.98);
}

.ac-prompt-platform-list {
  position: relative;
  display: grid;
  grid-template-columns: repeat(var(--ac-platform-card-count, 5), minmax(0, 1fr));
  gap: 12px;
  align-items: stretch;
  width: 100%;
}
.ac-platform-summary-card,
.ac-platform-score-card { min-width: 0; }
.ac-platform-score-card {
  padding: 16px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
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
  color: var(--platform-color, var(--text-primary));
  flex-shrink: 0;
}
.prompt-platform-logo { width: 15px; height: 15px; }
.prompt-platform-rate { margin-top: 12px; }
.prompt-platform-rate > span {
  display: block;
  color: var(--platform-color, var(--text-primary));
  font-size: 30px;
  font-weight: 750;
  letter-spacing: -0.04em;
  line-height: 0.95;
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

.ac-stat-card {
  position: relative;
  overflow: hidden;
  text-align: center;
  padding: 18px 16px;
  background: var(--surface-3);
  border: 0;
  border-radius: 14px;
  transition: background 0.15s ease, box-shadow 0.15s ease, transform 0.15s ease;
}
.ac-stat-value { font-size: 28px; font-weight: 750; color: var(--text-primary); line-height: 1; }
.ac-stat-label { font-size: 11px; color: var(--text-muted); margin-top: 8px; text-transform: uppercase; letter-spacing: 0.06em; }

/* Clickable stat cards (count > 0) */
.ac-stat-card.ac-stat-clickable {
  cursor: pointer;
}
.ac-stat-card.ac-stat-clickable:hover { transform: translateY(-1px); }

/* AC stat card colors: green for brand, blue for URL/domain */
.ac-stat-card.ac-stat-brand-body {
  background: rgba(34, 197, 94, 0.10);
}
.ac-stat-card.ac-stat-brand-body .ac-stat-value { color: #22c55e; }
.ac-stat-card.ac-stat-brand-body.ac-stat-clickable:hover {
  background: rgba(34, 197, 94, 0.16);
}
.ac-stat-card.ac-stat-brand-body.ac-stat-selected {
  background: rgba(34, 197, 94, 0.18);
  box-shadow: inset 0 -3px 0 0 #22c55e, 0 8px 22px rgba(34, 197, 94, 0.14);
}
.ac-stat-card.ac-stat-brand-body.ac-stat-selected .ac-stat-value { text-shadow: 0 0 1px rgba(34, 197, 94, 0.3); }
.ac-stat-card.ac-stat-brand-body.ac-stat-selected .ac-stat-label { color: #22c55e; font-weight: 700; }

.ac-stat-card.ac-stat-brand-citations {
  background: rgba(16, 185, 129, 0.10);
}
.ac-stat-card.ac-stat-brand-citations .ac-stat-value { color: #10b981; }
.ac-stat-card.ac-stat-brand-citations.ac-stat-clickable:hover {
  background: rgba(16, 185, 129, 0.16);
}
.ac-stat-card.ac-stat-brand-citations.ac-stat-selected {
  background: rgba(16, 185, 129, 0.18);
  box-shadow: inset 0 -3px 0 0 #10b981, 0 8px 22px rgba(16, 185, 129, 0.14);
}
.ac-stat-card.ac-stat-brand-citations.ac-stat-selected .ac-stat-value { text-shadow: 0 0 1px rgba(16, 185, 129, 0.3); }
.ac-stat-card.ac-stat-brand-citations.ac-stat-selected .ac-stat-label { color: #10b981; font-weight: 700; }

.ac-stat-card.ac-stat-url-citations {
  background: rgba(14, 165, 233, 0.10);
}
.ac-stat-card.ac-stat-url-citations .ac-stat-value { color: #0ea5e9; }
.ac-stat-card.ac-stat-url-citations.ac-stat-clickable:hover {
  background: rgba(14, 165, 233, 0.16);
}
.ac-stat-card.ac-stat-url-citations.ac-stat-selected {
  background: rgba(14, 165, 233, 0.18);
  box-shadow: inset 0 -3px 0 0 #0ea5e9, 0 8px 22px rgba(14, 165, 233, 0.14);
}
.ac-stat-card.ac-stat-url-citations.ac-stat-selected .ac-stat-value { text-shadow: 0 0 1px rgba(14, 165, 233, 0.3); }
.ac-stat-card.ac-stat-url-citations.ac-stat-selected .ac-stat-label { color: #0ea5e9; font-weight: 700; }

.ac-stat-card.ac-stat-domain-citations {
  background: rgba(59, 130, 246, 0.10);
}
.ac-stat-card.ac-stat-domain-citations .ac-stat-value { color: #3b82f6; }
.ac-stat-card.ac-stat-domain-citations.ac-stat-clickable:hover {
  background: rgba(59, 130, 246, 0.16);
}
.ac-stat-card.ac-stat-domain-citations.ac-stat-selected {
  background: rgba(59, 130, 246, 0.18);
  box-shadow: inset 0 -3px 0 0 #3b82f6, 0 8px 22px rgba(59, 130, 246, 0.14);
}
.ac-stat-card.ac-stat-domain-citations.ac-stat-selected .ac-stat-value { text-shadow: 0 0 1px rgba(59, 130, 246, 0.3); }
.ac-stat-card.ac-stat-domain-citations.ac-stat-selected .ac-stat-label { color: #3b82f6; font-weight: 700; }

/* AC Cited Domains card */
	.ac-result-cards-row {
	  display: grid;
	  grid-template-columns: repeat(2, minmax(0, 1fr));
	  gap: 1rem;
	}
	@media (max-width: 768px) {
	  .ac-result-cards-row {
	    grid-template-columns: minmax(0, 1fr);
	  }
	}
	.ac-cited-domains-card,
	.ac-competitor-card {
	  --ac-result-row-height: 38px;
	  --ac-result-row-gap: 6px;
	  --ac-result-visible-rows: 5;
	  --ac-result-list-height: calc(
	    var(--ac-result-row-height) * var(--ac-result-visible-rows) +
	    var(--ac-result-row-gap) * (var(--ac-result-visible-rows) - 1)
	  );
  background: var(--surface-3); border: 0; border-radius: 14px;
  padding: 16px;
	  display: flex;
	  flex-direction: column;
}
.ac-cited-domains-header {
  display: flex; align-items: center; gap: 8px; margin-bottom: 12px;
  font-size: 13px; font-weight: 600; color: var(--text-primary);
}
.ac-cited-domains-icon { width: 16px; height: 16px; color: #22c55e; }
.ac-cited-domains-total {
  font-size: 11px; font-weight: 500; color: var(--text-muted); margin-left: auto;
}
	.ac-cited-domains-list,
	.ac-competitor-list {
	  display: flex;
	  flex-direction: column;
	  gap: var(--ac-result-row-gap);
	  min-height: var(--ac-result-list-height);
	}
.ac-cited-domain-row {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px;
  background: var(--surface-2); border-radius: 6px;
	  min-height: var(--ac-result-row-height);
}
.ac-cited-domain-rank {
  width: 18px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-align: center; flex-shrink: 0;
}
.ac-cited-domain-favicon {
  width: 16px; height: 16px; border-radius: 2px; background: #fff; padding: 1px; flex-shrink: 0;
}
.ac-cited-domain-name { flex: 1; font-size: 13px; color: var(--text-primary); min-width: 0; }
.ac-cited-domain-count {
  font-size: 12px; font-weight: 600; color: #22c55e;
  background: rgba(34, 197, 94, 0.1); padding: 2px 8px; border-radius: 4px;
  flex-shrink: 0; min-width: 32px; text-align: center;
}
.ac-cited-domains-pagination {
  display: flex; align-items: center; justify-content: center; gap: 12px;
	  margin-top: 12px; padding-top: 12px; border-top: 0;
	  flex-shrink: 0;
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

/* AC Competitor Mentions card (matching cited domains style) */
.ac-competitor-header {
  display: flex; align-items: center; gap: 8px; margin-bottom: 12px;
  font-size: 13px; font-weight: 600; color: var(--text-primary);
}
.ac-competitor-icon { width: 16px; height: 16px; color: #22c55e; }
.ac-competitor-total {
  font-size: 11px; font-weight: 500; color: var(--text-muted); margin-left: auto;
}
.ac-competitor-row {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px;
  background: var(--surface-2); border-radius: 6px;
	  min-height: var(--ac-result-row-height);
}
.ac-competitor-rank {
  width: 18px; font-size: 11px; font-weight: 600; color: var(--text-muted); text-align: center; flex-shrink: 0;
}
.ac-competitor-name { flex: 1; font-size: 13px; color: var(--text-primary); min-width: 0; }
.ac-competitor-stats { display: flex; gap: 8px; flex-shrink: 0; }
.ac-competitor-stat {
  font-size: 11px; color: var(--text-muted); padding: 2px 8px;
  background: var(--surface-4); border-radius: 4px;
}
.ac-competitor-stat.has-mentions-green { color: #22c55e; background: rgba(34, 197, 94, 0.1); font-weight: 600; }
.ac-competitor-stat.has-mentions-blue { color: #0ea5e9; background: rgba(14, 165, 233, 0.1); font-weight: 600; }

/* Competitor mention rate pills (recent-status-pill design) */
.ac-competitor-stats .recent-status-pill {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  border: 0;
  font-size: 11px;
  font-weight: 600;
  white-space: nowrap;
  flex-shrink: 0;
  color: var(--text-muted);
}
.ac-competitor-stats .pill-ci-strong { color: #22c55e; border-color: rgba(34, 197, 94, 0.28); }
.ac-competitor-stats .pill-ci-good { color: #3b82f6; border-color: rgba(59, 130, 246, 0.28); }
.ac-competitor-stats .pill-ci-average { color: #f59e0b; border-color: rgba(245, 158, 11, 0.28); }
.ac-competitor-stats .pill-ci-weak { color: #f97316; border-color: rgba(249, 115, 22, 0.28); }
.ac-competitor-stats .pill-ci-critical { color: #ef4444; border-color: rgba(239, 68, 68, 0.28); }
.ac-stat-mobile-label { display: none; }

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

/* AC Result cards (ci-trend-card style) */
.ac-result-card {
  background: var(--interactive-surface);
  border: 0;
  border-radius: 10px;
  overflow: hidden;
}
.ac-result-header {
  display: flex; align-items: center; gap: 12px;
  padding: 12px 16px; cursor: pointer; user-select: none;
}
.ac-result-header:hover { background: var(--interactive-hover); }
.ac-prompt-text { font-size: 14px; font-weight: 500; color: var(--text-primary); }
.ac-result-tags { margin-top: 4px; }
.ac-result-chevron { font-size: 13px; color: var(--text-muted); transition: transform 0.2s; flex-shrink: 0; }
.ac-result-chevron.open { transform: rotate(180deg); }

.ac-result-body {
  padding: 16px; font-size: 14px; line-height: 1.6;
  color: var(--text-secondary);
}
/* Consistent link styling across all AC result areas (use :deep for v-html content) */
.ac-result-body :deep(a) { color: var(--text-secondary); text-decoration: underline; }
.ac-result-body :deep(a:hover) { color: var(--text-primary); }

.ac-prompt-badge {
  flex-shrink: 0; width: 22px; height: 22px; border-radius: 50%;
  display: flex; align-items: center; justify-content: center;
  font-size: 12px; font-weight: 700;
}
.ac-prompt-badge.mentioned { background: rgba(34, 197, 94, 0.15); color: #22c55e; }
.ac-prompt-badge.not-mentioned { background: rgba(239, 68, 68, 0.15); color: #ef4444; }
.ac-prompt-badge.errored { background: rgba(245, 158, 11, 0.18); color: #f59e0b; }

.ac-tag {
  display: inline-block; padding: 2px 8px; border-radius: 4px;
  font-size: 11px; font-weight: 500; margin-right: 4px;
  background: var(--surface-6); color: var(--text-secondary);
}
.ac-tag.muted { color: var(--text-muted); }
.ac-tag.errored {
  background: rgba(245, 158, 11, 0.12); color: #f59e0b;
}

/* Upstream-failure card shown in place of an empty response panel. */
.ac-error-card {
  display: flex; align-items: flex-start; gap: 12px;
  padding: 12px 14px; border-radius: 8px;
  background: rgba(245, 158, 11, 0.08);
  border: 1px solid rgba(245, 158, 11, 0.28);
}
.ac-error-icon { color: #f59e0b; flex-shrink: 0; margin-top: 1px; }
.ac-error-body { min-width: 0; flex: 1; }
.ac-error-title {
  font-size: 13px; font-weight: 600;
  color: var(--text-primary); margin-bottom: 2px;
}
.ac-error-hint { font-size: 12px; color: var(--text-secondary); }

/* Animated green border for results with any citation */
.ac-result-card.green-border {
  position: relative;
  isolation: isolate;
  overflow: hidden;
  border: none !important;
  border-radius: 10px;
}
.ac-result-card.green-border::before {
  content: '';
  position: absolute;
  top: 50%;
  left: 50%;
  /* Scale with both axes so a tall expanded card still has the gradient
     reach its top and bottom edges. aspect-ratio: 1 caused the frame to
     stop short of the header once the body pushed total height past 200%
     of the card's width. */
  width: 200%;
  height: 200%;
  background: conic-gradient(
    #22c55e, #16a34a, #15803d, #166534, #14532d, #166534, #15803d, #16a34a, #22c55e
  );
  transform: translate(-50%, -50%);
  animation: spin-border 4s linear infinite;
  z-index: -2;
}
.ac-result-card.green-border::after {
  content: '';
  position: absolute;
  inset: 2px;
  border-radius: 8px;
  background: var(--bg-primary);
  z-index: -1;
}

/* Mention rate band colors: uses same CI color system */
.ac-mention-rate.band-strong { background: rgba(34, 197, 94, 0.12); border-color: rgba(34, 197, 94, 0.3); }
.ac-mention-rate.band-good { background: rgba(59, 130, 246, 0.12); border-color: rgba(59, 130, 246, 0.3); }
.ac-mention-rate.band-average { background: rgba(245, 158, 11, 0.12); border-color: rgba(245, 158, 11, 0.3); }
.ac-mention-rate.band-weak { background: rgba(249, 115, 22, 0.12); border-color: rgba(249, 115, 22, 0.3); }
.ac-mention-rate.band-critical { background: rgba(239, 68, 68, 0.12); border-color: rgba(239, 68, 68, 0.3); }

/* Response content: markdown rendered */
.ac-response-content {
  font-size: 14px; line-height: 1.65; color: var(--text-secondary);
}
.ac-response-content h1,
.ac-response-content h2,
.ac-response-content h3,
.ac-response-content h4 {
  color: var(--text-primary); font-weight: 600; margin: 16px 0 8px 0;
}
.ac-response-content h1 { font-size: 18px; }
.ac-response-content h2 { font-size: 16px; }
.ac-response-content h3 { font-size: 15px; }
.ac-response-content h4 { font-size: 14px; }
.ac-response-content p { margin: 0 0 12px 0; }
.ac-response-content ul, .ac-response-content ol { margin: 8px 0; padding-left: 20px; }
.ac-response-content li { margin-bottom: 4px; }
.ac-response-content table {
  width: 100%; border-collapse: collapse; margin: 12px 0; font-size: 13px;
}
.ac-response-content th, .ac-response-content td {
  border: 1px solid var(--border); padding: 8px 10px; text-align: left;
}
.ac-response-content th { background: var(--surface-4); font-weight: 600; color: var(--text-primary); }
.ac-response-content strong { color: var(--text-primary); font-weight: 600; }
.ac-response-content code {
  background: var(--surface-6); padding: 2px 5px; border-radius: 3px; font-size: 12px;
}
/* Use same link styling as CI's citation-link for consistency (use :deep for v-html content) */
.ac-response-content :deep(a) { color: var(--text-secondary); text-decoration: underline; }
.ac-response-content :deep(a:hover) { color: var(--text-primary); }

.ac-response-citations {
  margin-top: 16px; padding-top: 12px;
  border-top: 1px dashed var(--border);
}
.ac-citations-label {
  font-size: 11px; font-weight: 600; color: var(--text-muted);
  text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 6px;
}
.ac-response-citations ul {
  margin: 0; padding-left: 16px; font-size: 13px; color: var(--text-muted);
}
.ac-response-citations li { margin-bottom: 4px; word-break: break-all; }
.ac-response-citations :deep(a) { color: var(--text-secondary); text-decoration: underline; }
.ac-response-citations :deep(a:hover) { color: var(--text-primary); }

/* Highlight mentions: pulsing Sleepwalker greens (use :deep for v-html content) */
.ac-result-body :deep(.ac-highlight) {
  background: none;
  font-weight: 500;
  animation: pulse-green 3s ease-in-out infinite;
}
@keyframes pulse-green {
  0%, 100% { color: #22c55e; } /* Sleepwalker green */
  33% { color: #4ade80; }      /* Lighter green */
  66% { color: #16a34a; }      /* Darker green */
}

/* AC Platform Tabs - Green border, black text/logo */
.ac-platform-tabs {
  display: flex; gap: 8px; margin-bottom: 4px;
}
.ac-platform-tab {
  flex: 1; display: flex; align-items: center; justify-content: center; gap: 6px;
  padding: 10px 12px; border-radius: 8px;
  background: var(--bg-secondary); border: 1px solid var(--border);
  color: var(--text-secondary); font-size: 12px; font-weight: 500;
  cursor: pointer; transition: all 0.15s;
}
.ac-platform-tab:hover {
  background: rgba(34, 197, 94, 0.08);
  border-color: rgba(34, 197, 94, 0.4);
  color: var(--text-primary);
}
.ac-platform-tab.active {
  border-color: #22c55e;
  background: rgba(34, 197, 94, 0.12);
  color: var(--text-primary);
}
.ac-tab-logo {
  width: 14px; height: 14px;
}
.ac-platform-tab:disabled {
  opacity: 0.4; cursor: not-allowed; pointer-events: none;
}
.ac-platform-tab:disabled:hover {
  border-color: var(--border); background: var(--bg-secondary); color: var(--text-secondary);
}

/* AC Platform Headers (for grouped results) */
.ac-platform-header {
  display: flex; align-items: center; gap: 8px;
  font-size: 13px; font-weight: 600; color: var(--text-primary);
  padding: 8px 0 4px 0;
}
.ac-platform-logo {
  width: 18px; height: 18px; color: var(--text-secondary);
}

/* Running Workflow Animation */
.running-workflow {
  padding: 32px 24px;
  background: var(--surface-2);
  border: 1px solid var(--border);
  border-radius: 12px;
  margin-top: 16px;
}
.workflow-header {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 24px;
}
.workflow-pulse {
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: #a78bfa;
  animation: pulse 1.5s ease-in-out infinite;
}
@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(0.9); }
}
.workflow-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  letter-spacing: 0.02em;
}
/* AC running panel: stack title + meta (elapsed · estimate) under the pulse */
.workflow-header-text {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}
.workflow-meta {
  font-size: 12px;
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
  letter-spacing: 0.01em;
}
.workflow-steps {
  display: flex;
  flex-direction: column;
  gap: 0;
}
.workflow-step {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 12px 0;
  opacity: 0.4;
  transition: opacity 0.3s;
}
.workflow-step.active {
  opacity: 1;
}
.workflow-step.pending {
  opacity: 0.35;
}
.workflow-step.active .step-icon {
  animation: iconPulse 2s ease-in-out infinite;
}
@keyframes iconPulse {
  0%, 100% { transform: scale(1); }
  50% { transform: scale(1.1); }
}
.step-icon {
  width: 36px;
  height: 36px;
  border-radius: 10px;
  background: rgba(167, 139, 250, 0.12);
  border: 1px solid rgba(167, 139, 250, 0.25);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #a78bfa;
  flex-shrink: 0;
}
.workflow-step.pending .step-icon {
  background: var(--surface-4);
  border-color: var(--border);
  color: var(--text-muted);
}
.step-content {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding-top: 0;
}
.step-label {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
}
.workflow-step.pending .step-label {
  color: var(--text-muted);
}
.step-desc {
  font-size: 13px;
  color: var(--text-muted);
}
.workflow-connector {
  width: 2px;
  height: 16px;
  margin-left: 17px;
  background: linear-gradient(180deg, rgba(167, 139, 250, 0.4) 0%, rgba(167, 139, 250, 0.1) 100%);
  border-radius: 1px;
}

/* CI-specific workflow colors (purple) */
.ci-workflow .ci-pulse { background: #a78bfa; }
.ci-workflow .ci-icon {
  background: rgba(167, 139, 250, 0.12);
  border-color: rgba(167, 139, 250, 0.25);
  color: #a78bfa;
}
.ci-workflow .ci-connector {
  background: linear-gradient(180deg, rgba(167, 139, 250, 0.4) 0%, rgba(167, 139, 250, 0.1) 100%);
}

/* AC-specific workflow colors (green) */
.ac-workflow .ac-pulse { background: #22c55e; }
.ac-workflow .ac-icon {
  background: rgba(34, 197, 94, 0.12);
  border-color: rgba(34, 197, 94, 0.25);
  color: #22c55e;
}
.ac-workflow .ac-connector {
  background: linear-gradient(180deg, rgba(34, 197, 94, 0.4) 0%, rgba(34, 197, 94, 0.1) 100%);
}

/* Password Reset Fullscreen */
.password-reset-fullscreen {
  min-height: 100vh;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: 16px;
  background: var(--bg-primary);
}

.password-reset-fullscreen .auth-logo {
  margin-bottom: 32px;
}

.password-reset-fullscreen .logo-img {
  height: 32px;
  width: auto;
}

.password-reset-modal {
  background: var(--bg-secondary);
  border-radius: 12px;
  padding: 32px;
  width: 100%;
  max-width: 400px;
  min-height: 440px;
  box-sizing: border-box;
}

.password-reset-modal h2 {
  margin: 0 0 8px 0;
  font-size: 22px;
  font-weight: 600;
  color: var(--text-primary);
}

.modal-subtitle {
  margin: 0 0 24px 0;
  font-size: 14px;
  color: var(--text-secondary);
}

/* Configuration problem screen (required settings missing) */
.config-error-screen .password-reset-modal {
  min-height: 0;
}

.config-error-list {
  margin: 0 0 24px 0;
  padding: 0;
  list-style: none;
  display: grid;
  gap: 8px;
}

.config-error-screen code {
  padding: 2px 6px;
  border-radius: 6px;
  background: var(--surface-4);
  color: var(--text-primary);
  font-size: 13px;
}

.password-reset-form {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.password-reset-form .form-group {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.password-reset-form label {
  font-size: 14px;
  color: var(--text-secondary);
}

.password-reset-form input {
  padding: 12px 16px;
  background-color: var(--surface-5);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text-primary);
  font-size: 14px;
  width: 100%;
  box-sizing: border-box;
}

.password-reset-form input:focus {
  outline: none;
  border-color: var(--bg-tertiary);
}

.password-reset-form .password-input {
  position: relative;
}

.password-reset-form .password-input input {
  padding-right: 40px;
}

.password-reset-form .password-toggle {
  position: absolute;
  right: 10px;
  top: 50%;
  transform: translateY(-50%);
  background: none;
  border: none;
  padding: 4px;
  color: var(--text-muted);
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  border-radius: 4px;
}

.password-reset-form .password-toggle:hover {
  color: var(--text-primary);
  background: var(--hover);
}

.password-reset-form .password-toggle:focus-visible {
  outline: 2px solid var(--bg-tertiary);
  outline-offset: 1px;
}

.password-reset-form .password-hint {
  font-size: 12px;
  color: var(--text-muted);
}

.password-reset-form .error {
  background-color: rgba(239, 68, 68, 0.1);
  color: var(--error);
  padding: 12px 16px;
  border-radius: 8px;
  border: 1px solid rgba(239, 68, 68, 0.2);
  font-size: 14px;
}

.password-reset-form .submit-btn {
  padding: 12px;
  background-color: var(--bg-tertiary);
  color: var(--text-primary);
  border: none;
  border-radius: 8px;
  font-size: 14px;
  font-weight: 600;
  cursor: pointer;
  margin-top: 8px;
}

.password-reset-form .submit-btn:hover:not(:disabled) {
  background-color: var(--purple-hover);
}

.password-reset-form .submit-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.password-reset-form .cancel-btn {
  padding: 12px;
  background-color: transparent;
  color: var(--text-secondary);
  border: 1px solid var(--border);
  border-radius: 8px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
}

.password-reset-form .cancel-btn:hover:not(:disabled) {
  background-color: var(--hover);
  border-color: var(--text-muted);
}

.password-reset-form .cancel-btn:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

/* ═══════════════════════════════════════════════════════════════════════════ */
/* Mobile Responsive Fixes - Prevent Horizontal Scroll                          */
/* ═══════════════════════════════════════════════════════════════════════════ */
@media (max-width: 768px) {
  /* Test results container */
  .result-shell {
    min-width: 0;
    max-width: 100%;
    overflow-x: clip;
  }

  .status-detail,
  .result-report,
  .result-report > *,
  .ci-section-frame,
  .ci-trend-card,
  .ac-result-card {
    min-width: 0;
    max-width: 100%;
  }

  .result-report {
    gap: 16px;
  }

  .result-history-card {
    justify-items: center;
    padding: 14px 12px;
    border-radius: 14px;
    background: var(--surface-2);
    text-align: center;
  }

  .result-history-card .ci-section-h4 {
    display: grid;
    justify-items: center;
    gap: 4px;
    line-height: 1.25;
  }

  .run-timeline {
    display: grid;
    grid-template-columns: repeat(5, minmax(0, 1fr));
    align-items: start;
    justify-content: center;
    gap: 6px;
  }

  .run-timeline > div {
    min-width: 0;
    width: 100%;
  }

  .run-timeline .timeline-pill {
    width: 100%;
    min-width: 0;
    padding: 5px 4px;
  }

  .ac-stat-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr)) !important;
  }

  .ac-stat-card {
    padding: 14px 10px;
  }

  .ac-prompt-platform-list {
    grid-template-columns: minmax(0, 1fr);
  }

  .ac-platform-tabs {
    display: grid;
    grid-template-columns: repeat(2, minmax(0, 1fr));
    gap: 8px;
    max-width: 100%;
    overflow: visible;
    padding-bottom: 0;
  }

  .ac-platform-tab {
    flex: initial;
    min-width: 0;
    width: 100%;
    padding: 10px 8px;
  }

  .ac-platform-tab:first-child {
    grid-column: 1 / -1;
  }

  .ac-mention-summary-card,
  .ci-score-card {
    align-items: center;
    min-height: auto;
    padding: 18px 14px;
    text-align: center;
  }

  .ci-score-main {
    justify-content: center;
  }

  .ci-score-value {
    font-size: clamp(34px, 12vw, 42px);
  }

  .ci-score-band-value {
    font-size: clamp(30px, 10vw, 34px);
    overflow-wrap: anywhere;
  }

  .ci-dimension,
  .ci-section-frame {
    padding: 14px;
  }

  .ci-section-frame > .flex.items-start.justify-between {
    flex-direction: column;
    align-items: stretch;
  }

  .track-in-ac-btn {
    width: 100%;
    justify-content: center;
  }

  /* Tables in AC response content - scroll horizontally within container */
  .ac-response-content table {
    display: block;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }

  /* Timeline - use an explicit 5-column mobile grid instead of wrapping */
  .run-timeline-connector {
    display: none;
  }

  /* Workflow running animation */
  .workflow-header {
    flex-wrap: wrap;
  }

  /* AC/CI result cards */
  .ac-cited-domains-card,
  .ac-competitor-card {
    max-width: 100%;
    overflow: hidden;
  }

  .ac-competitor-header,
  .ac-cited-domains-header {
    flex-wrap: wrap;
  }

  .ac-competitor-total,
  .ac-cited-domains-total {
    flex-basis: 100%;
    margin-left: 24px;
  }

  .ac-competitor-row {
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    gap: 8px;
    padding: 10px;
  }

  .ac-competitor-rank {
    display: none;
  }

  .ac-competitor-name {
    text-align: center;
    font-weight: 600;
    overflow-wrap: anywhere;
  }

  .ac-competitor-stats {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 8px;
    min-width: 0;
    width: 100%;
    flex-shrink: 1;
  }

  .ac-competitor-stats .recent-status-pill,
  .ac-competitor-stat {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 3px;
    min-width: 0;
    width: 100%;
    padding: 6px 4px;
    text-align: center;
    white-space: normal;
  }

  .ac-competitor-stats .recent-status-pill::after {
    content: 'Rate';
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--text-muted);
  }

  .ac-stat-desktop-label {
    display: none;
  }

  .ac-stat-mobile-label {
    display: block;
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.08em;
    line-height: 1.1;
    text-transform: uppercase;
    color: var(--text-muted);
  }

  .ac-cited-domain-row {
    gap: 8px;
    padding: 9px 10px;
    min-width: 0;
  }

  .ac-cited-domain-name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .ac-cited-domain-count {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 2px;
    min-width: 56px;
    padding: 4px 8px;
  }

  .ac-cited-domain-count::after {
    content: 'Citations';
    font-size: 8px;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    color: var(--text-muted);
  }

  /* Prompts - allow text wrap */
  .ac-result-card,
  .ac-result-header,
  .ac-result-body,
  .ac-response-content {
    max-width: 100%;
    min-width: 0;
  }

  .ac-result-header {
    align-items: flex-start;
  }

  .ac-prompt-text {
    white-space: normal;
    overflow: visible;
    text-overflow: clip;
    word-break: break-word;
    overflow-wrap: anywhere;
    line-height: 1.45;
  }

  .ac-result-tags {
    display: flex;
    flex-wrap: wrap;
    gap: 4px;
  }

  .trend-card-header,
  .prompt-card-header {
    align-items: flex-start;
    padding: 12px 14px;
  }

  .trend-name {
    min-width: 0;
    overflow-wrap: anywhere;
    line-height: 1.45;
  }

  .trend-card-body {
    padding: 12px 14px 14px;
  }

  .ac-tag {
    margin-right: 0;
  }

  .ac-response-content,
  .ac-response-content p,
  .ac-response-content li {
    overflow-wrap: anywhere;
  }

  /* Password reset modal */
  .password-reset-modal {
    width: calc(100% - 32px);
    max-width: 100%;
    min-height: auto;
    padding: 24px;
  }
}

</style>
