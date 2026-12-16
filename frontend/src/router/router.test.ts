import {describe, expect, it} from 'vitest'
import {createMemoryHistory} from 'vue-router'
import {createAppRouter} from './index'

describe('router', () => {
    it('sends unknown paths to the not-found page', () => {
        const router = createAppRouter(createMemoryHistory())
        expect(router.resolve('/does/not/exist').name).toBe('NotFound')
        expect(router.resolve('/').name).toBe('Home')
    })
})
