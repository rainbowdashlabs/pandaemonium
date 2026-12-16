import {computed, ref} from 'vue'
import {ApiError} from './api/client'
import {fetchMe, login as signIn, logout as signOut, type User} from './api/users'

const user = ref<User | null>(null)
let loading: Promise<void> | null = null

/**
 * Loads the signed-in user once per page load; later calls reuse the first answer. A 401 means
 * nobody is signed in, any other failure is passed on.
 */
function load(): Promise<void> {
    loading ??= fetchMe().then(
        found => { user.value = found },
        (error: unknown) => {
            loading = null
            if (error instanceof ApiError && error.status === 401) {
                user.value = null
                loading = Promise.resolve()
                return
            }
            throw error
        },
    )
    return loading
}

async function login(username: string, password: string): Promise<void> {
    user.value = await signIn(username, password)
    loading = Promise.resolve()
}

/** Fetches the signed-in user again, such as after an admin changed their own account. */
async function reload(): Promise<void> {
    loading = null
    await load()
}

/** Forgets the user without asking the backend, once a request found the session gone. */
function forget(): void {
    user.value = null
    loading = Promise.resolve()
}

async function logout(): Promise<void> {
    await signOut()
    user.value = null
}

/** The signed-in user, shared by the whole app. */
export function useSession() {
    return {
        user: computed(() => user.value),
        isAdmin: computed(() => user.value?.role === 'admin'),
        load,
        reload,
        forget,
        login,
        logout,
    }
}
