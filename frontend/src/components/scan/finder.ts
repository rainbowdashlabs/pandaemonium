import type {CardSummary, Printing} from '../../api/cards'
import {isBasicLand} from '../../api/collection'
import type {ScanCard} from './scanSocket'

/** How many printings the finder offers at most, newest first. */
export const PRINTING_LIMIT = 24

/** Whether a picked card needs its printing chosen first: when printings are kept, and always for a basic land. */
export function needsPrinting(choosePrinting: boolean, typeLine: string): boolean {
    return choosePrinting || isBasicLand(typeLine)
}

/** A card found by hand as the scan would report it, with the chosen printing's set, image and printed name where one was chosen. */
export function asScanned(card: CardSummary, printing: Printing | null): ScanCard {
    return {
        oracle_id: card.oracle_id, name: card.name, similarity: 1, printing_id: printing?.scryfall_id ?? '',
        set_code: printing?.set_code ?? '', image_normal: printing?.image_normal ?? card.image_normal,
        basic_land: isBasicLand(card.type_line), printed_name: printing?.printed_name ?? null,
    }
}
