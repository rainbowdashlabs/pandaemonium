import {i18n, t} from '../../i18n'

/**
 * The text for a code a sorting session or a sorter ended, paused or failed with, or a card's
 * problem: the sorter's own text where there is one (`sorter.reasons`, `sorter.problems`), else
 * the error text of that code, else the code itself.
 */
export function codeText(code: string | null, group: 'reasons' | 'problems' = 'reasons'): string {
    if (!code) return ''
    for (const key of [`sorter.${group}.${code}`, `errors.${code}`]) {
        if (i18n.global.te(key)) return t(key)
    }
    return code
}
