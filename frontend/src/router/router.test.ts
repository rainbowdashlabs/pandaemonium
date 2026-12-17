import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest'
import {createMemoryHistory} from 'vue-router'

function answer(status: number, body: unknown) {
    return Promise.resolve(new Response(JSON.stringify(body), {status, headers: {'Content-Type': 'application/json'}}))
}

async function routerWith(me: { status: number, body: unknown }) {
    vi.resetModules()
    vi.stubGlobal('fetch', vi.fn(() => answer(me.status, me.body)))
    const {createAppRouter} = await import('./index')
    return createAppRouter(createMemoryHistory())
}

describe('router', () => {
    beforeEach(() => vi.unstubAllGlobals())
    afterEach(() => vi.unstubAllGlobals())

    it('sends visitors without a session to the login and keeps the wanted path', async () => {
        const router = await routerWith({status: 401, body: {detail: 'auth.required'}})
        await router.push('/konto')
        expect(router.currentRoute.value.name).toBe('Login')
        expect(router.currentRoute.value.query.weiter).toBe('/konto')
    })

    it('shows the not-found page without a session', async () => {
        const router = await routerWith({status: 401, body: {detail: 'auth.required'}})
        await router.push('/does/not/exist')
        expect(router.currentRoute.value.name).toBe('NotFound')
    })

    it('keeps users out of admin routes', async () => {
        const router = await routerWith({status: 200, body: {id: 1, username: 'bob', role: 'user', active: true}})
        await router.push('/admin/nutzer')
        expect(router.currentRoute.value.name).toBe('Home')
    })

    it('lets admins into admin routes and away from the login', async () => {
        const router = await routerWith({status: 200, body: {id: 1, username: 'root', role: 'admin', active: true}})
        await router.push('/admin/nutzer')
        expect(router.currentRoute.value.name).toBe('AdminUsers')
        await router.push('/anmelden')
        expect(router.currentRoute.value.name).toBe('Home')
    })
})

describe('ended session', () => {
    it('sends the user to the login when a request finds the session gone', async () => {
        const router = await routerWith({status: 200, body: {id: 1, username: 'bob', role: 'user', active: true}})
        await router.push('/konto')
        vi.stubGlobal('fetch', vi.fn(() => answer(401, {detail: 'auth.required'})))
        const {request} = await import('../api/client')
        await expect(request('GET', '/anything')).rejects.toThrow()
        await vi.waitFor(() => expect(router.currentRoute.value.name).toBe('Login'))
        expect(router.currentRoute.value.query.weiter).toBe('/konto')
    })
})
