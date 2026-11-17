import { describe, expect, it } from 'vitest'
import {
  CURRENT_ONBOARDING_VERSION,
  shouldStartInfrastructureOnboarding,
  type OnboardingEligibility,
} from './onboarding'

const eligibleState: OnboardingEligibility = {
  onboardingVersion: 0,
  testsLoaded: true,
  testsLoadError: '',
  testCount: 0,
  apiKeysLoaded: true,
  apiKeysLoadError: '',
  apiKeyCount: 0,
  mcpTokensLoaded: true,
  mcpTokensLoadError: '',
  mcpTokenCount: 0,
}

describe('shouldStartInfrastructureOnboarding', () => {
  it('starts for an account with no tests or access credentials', () => {
    expect(shouldStartInfrastructureOnboarding(eligibleState)).toBe(true)
  })

  it('does not restart after the current onboarding version is complete', () => {
    expect(shouldStartInfrastructureOnboarding({
      ...eligibleState,
      onboardingVersion: CURRENT_ONBOARDING_VERSION,
    })).toBe(false)
  })

  it.each([
    ['saved test', { testCount: 1 }],
    ['API key', { apiKeyCount: 1 }],
    ['MCP connection', { mcpTokenCount: 1 }],
  ])('does not start when the account has a %s', (_label, patch) => {
    expect(shouldStartInfrastructureOnboarding({ ...eligibleState, ...patch })).toBe(false)
  })

  it.each([
    ['tests still loading', { testsLoaded: false }],
    ['API keys still loading', { apiKeysLoaded: false }],
    ['MCP tokens still loading', { mcpTokensLoaded: false }],
    ['tests failed', { testsLoadError: 'Request failed' }],
    ['API keys failed', { apiKeysLoadError: 'Request failed' }],
    ['MCP tokens failed', { mcpTokensLoadError: 'Request failed' }],
  ])('does not start when %s', (_label, patch) => {
    expect(shouldStartInfrastructureOnboarding({ ...eligibleState, ...patch })).toBe(false)
  })
})
