import {describe, expect, it} from 'vitest'
import {ApiError} from '../api/client'
import {errorMessage} from './errors'

describe('errorMessage', () => {
    it('uses the catalogue entry of a known detail', () => {
        expect(errorMessage(new ApiError(401, 'auth.invalid'))).toBe('Benutzername oder Passwort stimmen nicht.')
    })

    it('falls back to the general message', () => {
        expect(errorMessage(new ApiError(500, 'http.500'))).toBe('Das hat nicht geklappt. Bitte versuche es noch einmal.')
        expect(errorMessage(new Error('boom'))).toBe('Das hat nicht geklappt. Bitte versuche es noch einmal.')
    })
})
