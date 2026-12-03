import { describe, expect, it } from 'vitest'
import {
  SAVED_TEST_CREATE_FAILED_MESSAGE,
  SAVED_TEST_INVALID_MESSAGE,
  SAVED_TEST_LIMIT_MESSAGE,
  SavedTestCreateError,
  savedTestCreateErrorMessage,
} from './savedTests'

describe('saved test insert errors', () => {
  it('explains the saved test limit', () => {
    const error = { code: 'P0001', message: 'saved test limit reached', details: null, hint: null }
    expect(savedTestCreateErrorMessage(error)).toBe(SAVED_TEST_LIMIT_MESSAGE)
    expect(new SavedTestCreateError(error).limitReached).toBe(true)
  })

  it('finds the limit text in longer database messages', () => {
    expect(savedTestCreateErrorMessage({ message: 'Saved test limit reached (100)' })).toBe(SAVED_TEST_LIMIT_MESSAGE)
    expect(savedTestCreateErrorMessage({ message: 'insert failed', details: 'saved test limit reached' })).toBe(SAVED_TEST_LIMIT_MESSAGE)
  })

  it('shows which run limit a saved test breaks', () => {
    const error = {
      code: '22023',
      message: 'saved test is not valid',
      details: 'A saved test can have at most 100 prompts.',
      hint: null,
    }
    expect(savedTestCreateErrorMessage(error)).toBe('A saved test can have at most 100 prompts.')
    expect(new SavedTestCreateError(error).limitReached).toBe(false)
    expect(savedTestCreateErrorMessage({ message: 'saved test is not valid' })).toBe(SAVED_TEST_INVALID_MESSAGE)
  })

  it('uses a generic message for other failures', () => {
    expect(savedTestCreateErrorMessage({ message: 'new row violates row-level security policy' })).toBe(SAVED_TEST_CREATE_FAILED_MESSAGE)
    expect(savedTestCreateErrorMessage(null)).toBe(SAVED_TEST_CREATE_FAILED_MESSAGE)
    expect(new SavedTestCreateError(undefined).limitReached).toBe(false)
  })
})
