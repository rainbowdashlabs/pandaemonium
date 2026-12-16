import {ApiError} from '../api/client'
import {i18n, t} from './index'

/** The German message for a failed request: the backend's detail key if the catalogue knows it, else a general one. */
export function errorMessage(error: unknown): string {
    if (error instanceof ApiError) {
        const key = `errors.${error.detail}`
        if (i18n.global.te(key)) return t(key)
    }
    return t('errors.unknown')
}
