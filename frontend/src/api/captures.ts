import {request} from './client'

/** Answers an open review of a scan with "none of these"; the capture is kept with that label. */
export const dismissCapture = (id: string) => request<void>('POST', `/captures/${encodeURIComponent(id)}/dismiss`)

/** Marks an open review as replaced by a newer suggestion for the same card. */
export const supersedeCapture = (id: string) => request<void>('POST', `/captures/${encodeURIComponent(id)}/supersede`)
