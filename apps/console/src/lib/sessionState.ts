export interface UserSessionSnapshot {
  generation: number
  userId: string
}

let generation = 0
let activeUserId: string | null = null

export function beginUserSession(userId: string): UserSessionSnapshot {
  generation += 1
  activeUserId = userId
  return { generation, userId }
}

export function invalidateUserSession(): void {
  generation += 1
  activeUserId = null
}

export function getUserSessionSnapshot(): UserSessionSnapshot | null {
  if (!activeUserId) return null
  return { generation, userId: activeUserId }
}

export function isUserSessionCurrent(snapshot: UserSessionSnapshot | null): boolean {
  return Boolean(
    snapshot &&
    snapshot.generation === generation &&
    snapshot.userId === activeUserId,
  )
}
