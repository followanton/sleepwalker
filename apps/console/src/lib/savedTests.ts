/** Text the database raises when an account already has the maximum number of saved tests. */
export const SAVED_TEST_LIMIT_ERROR = 'saved test limit reached'

export const SAVED_TEST_LIMIT_MESSAGE =
  'You have reached the saved test limit on this instance. Delete a saved test to create a new one.'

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

/** User-facing message for a failed saved test insert. */
export function savedTestCreateErrorMessage(error: DatabaseErrorLike | null | undefined): string {
  return isSavedTestLimitError(error) ? SAVED_TEST_LIMIT_MESSAGE : SAVED_TEST_CREATE_FAILED_MESSAGE
}

export class SavedTestCreateError extends Error {
  readonly limitReached: boolean

  constructor(error: DatabaseErrorLike | null | undefined) {
    super(savedTestCreateErrorMessage(error))
    this.name = 'SavedTestCreateError'
    this.limitReached = isSavedTestLimitError(error)
  }
}
