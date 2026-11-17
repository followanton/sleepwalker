export const CURRENT_ONBOARDING_VERSION = 1

export interface OnboardingEligibility {
  onboardingVersion: number
  testsLoaded: boolean
  testsLoadError: string
  testCount: number
  apiKeysLoaded: boolean
  apiKeysLoadError: string
  apiKeyCount: number
  mcpTokensLoaded: boolean
  mcpTokensLoadError: string
  mcpTokenCount: number
}

export function shouldStartInfrastructureOnboarding(state: OnboardingEligibility): boolean {
  if (state.onboardingVersion >= CURRENT_ONBOARDING_VERSION) return false
  if (!state.testsLoaded || state.testsLoadError) return false
  if (!state.apiKeysLoaded || state.apiKeysLoadError) return false
  if (!state.mcpTokensLoaded || state.mcpTokensLoadError) return false

  return state.testCount === 0
    && state.apiKeyCount === 0
    && state.mcpTokenCount === 0
}
