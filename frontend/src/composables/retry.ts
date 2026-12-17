/** The wait before the first try to connect again after a lost connection. */
export const RETRY_FIRST_MS = 1000
/** The longest wait between two tries. */
export const RETRY_MAX_MS = 30000
/** How many tries in a row before a lost connection counts as ended: about ten minutes. */
export const RETRY_ATTEMPTS = 25

/** The wait before try number `attempt` (from 0): doubling from RETRY_FIRST_MS up to RETRY_MAX_MS. */
export function retryDelay(attempt: number): number {
    return Math.min(RETRY_MAX_MS, RETRY_FIRST_MS * 2 ** attempt)
}
