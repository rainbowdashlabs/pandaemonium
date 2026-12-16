import {request} from './client'

export type Role = 'admin' | 'user'

/** A user as the API returns it. */
export interface User {
    id: number
    username: string
    role: Role
    active: boolean
    created_at: string
}

/** Signs in and returns the user. */
export const login = (username: string, password: string) =>
    request<User>('POST', '/auth/login', {username, password})

/** Ends the current session. */
export const logout = () => request<void>('POST', '/auth/logout')

/** The signed-in user; fails with 401 without a session. */
export const fetchMe = () => request<User>('GET', '/auth/me')

/** Changes the own password. */
export const changePassword = (current: string, next: string) =>
    request<void>('POST', '/auth/password', {current, new: next})

/** All users; admins only. */
export const listUsers = () => request<User[]>('GET', '/admin/users')

/** Creates a user; admins only. */
export const createUser = (username: string, password: string, role: Role) =>
    request<User>('POST', '/admin/users', {username, password, role})

/** Changes role or active flag of a user; admins only. */
export const updateUser = (id: number, change: { role?: Role, active?: boolean }) =>
    request<User>('PATCH', `/admin/users/${id}`, change)

/** Sets a new password for a user; admins only. */
export const resetPassword = (id: number, password: string) =>
    request<void>('POST', `/admin/users/${id}/password`, {password})
