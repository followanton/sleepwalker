/** Text the database raises when an account already has the maximum number of saved tests. */
export const SAVED_TEST_LIMIT_ERROR = 'saved test limit reached'

export const SAVED_TEST_LIMIT_MESSAGE =
  'You have reached the saved test limit on this instance. Delete a saved test to create a new one.'

/**
 * Text the database raises when a saved test's prompts or competitors are outside
 * the run limits. Its detail says which limit, in plain language.
 */
export const SAVED_TEST_INVALID_ERROR = 'saved test is not valid'

export const SAVED_TEST_INVALID_MESSAGE =
  'This test is outside the run limits. Use fewer or shorter prompts and competitors.'

export const SAVED_TEST_CREATE_FAILED_MESSAGE = 'Could not create the test. Please try again.'

interface DatabaseErrorLike {
  message?: unknown
  details?: unknown
  hint?: unknown
}

export function isSavedTestLimitError(error: DatabaseErrorLike | null | undefined): boolean {
  if (!error) return false
  return [error.message, error.details, error.hint]
    .some(value => typeof value === 'string' && value.toLowerCase().includes(SAVED_TEST_LIMIT_ERROR))
}

export function isSavedTestInvalidError(error: DatabaseErrorLike | null | undefined): boolean {
  return typeof error?.message === 'string' && error.message.toLowerCase().includes(SAVED_TEST_INVALID_ERROR)
}

/** User-facing message for a failed saved test insert. */
export function savedTestCreateErrorMessage(error: DatabaseErrorLike | null | undefined): string {
  if (isSavedTestLimitError(error)) return SAVED_TEST_LIMIT_MESSAGE
  if (isSavedTestInvalidError(error)) {
    // The database's detail names the limit, for example "A saved test can have at most 100 prompts."
    const detail = typeof error?.details === 'string' ? error.details.trim() : ''
    return detail || SAVED_TEST_INVALID_MESSAGE
  }
  return SAVED_TEST_CREATE_FAILED_MESSAGE
}

export class SavedTestCreateError extends Error {
  readonly limitReached: boolean

  constructor(error: DatabaseErrorLike | null | undefined) {
    super(savedTestCreateErrorMessage(error))
    this.name = 'SavedTestCreateError'
    this.limitReached = isSavedTestLimitError(error)
  }
}
