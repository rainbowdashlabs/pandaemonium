/** An error answer of the API; `detail` is a key of the `errors` catalogue where the backend sets one. */
export class ApiError extends Error {
    constructor(readonly status: number, readonly detail: string) {
        super(detail)
    }
}

let sessionEnded: () => void = () => {}

/** Registers what happens when a request finds the session gone (`auth.required`), such as sending the user to the login. */
export function onSessionEnded(handler: () => void): void {
    sessionEnded = handler
}

/**
 * Sends a request to the API with the session cookie and the header the backend requires on
 * every changing request, and returns the parsed JSON (undefined for an empty answer).
 */
export async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
    const response = await send(method, path, body)
    if (response.status === 204) return undefined as T
    return await response.json() as T
}

/** Like `request`, for an answer that is plain text. */
export async function requestText(method: string, path: string): Promise<string> {
    return (await send(method, path)).text()
}

async function send(method: string, path: string, body?: unknown): Promise<Response> {
    const headers: Record<string, string> = {'X-Requested-With': 'pandaemonium'}
    if (body !== undefined) headers['Content-Type'] = 'application/json'
    const response = await fetch(`/api${path}`, {
        method,
        headers,
        credentials: 'same-origin',
        body: body === undefined ? undefined : JSON.stringify(body),
    })
    if (!response.ok) {
        const error = new ApiError(response.status, await detailOf(response))
        if (error.detail === 'auth.required') sessionEnded()
        throw error
    }
    return response
}

async function detailOf(response: Response): Promise<string> {
    try {
        const body = await response.json() as { detail?: unknown }
        return typeof body.detail === 'string' ? body.detail : `http.${response.status}`
    } catch {
        return `http.${response.status}`
    }
}
