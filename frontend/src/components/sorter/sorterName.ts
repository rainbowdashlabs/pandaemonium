import type {Sorter} from '../../api/sorter'
import {t} from '../../i18n'

/** A sorter's name as the page shows it: its own, or a numbered default while it has none. */
export function sorterName(sorter: Pick<Sorter, 'name'>, index: number): string {
    return sorter.name || t('sorter.defaultName', {number: index + 1})
}
