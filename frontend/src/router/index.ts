import {createRouter, type RouteRecordRaw, type RouterHistory} from 'vue-router'
import {onSessionEnded} from '../api/client'
import {useSession} from '../session'

const routes: RouteRecordRaw[] = [
    {path: '/', name: 'Home', component: () => import('../views/HomeView.vue'), meta: {titleKey: 'nav.home'}},
    {path: '/anmelden', name: 'Login', component: () => import('../views/LoginView.vue'),
        meta: {titleKey: 'login.title', public: true}},
    {path: '/sammlung', name: 'Collection', component: () => import('../views/CollectionView.vue'),
        meta: {titleKey: 'collection.title'}},
    {path: '/sammlung/scans', name: 'Captures', component: () => import('../views/CapturesView.vue'),
        meta: {titleKey: 'captures.title'}},
    {path: '/scannen', name: 'Scan', component: () => import('../views/ScanView.vue'),
        meta: {titleKey: 'scan.title'}},
    {path: '/decks', name: 'Decks', component: () => import('../views/DecksView.vue'), meta: {titleKey: 'decks.title'}},
    {path: '/pruefungen/:id(\\d+)', name: 'DeckCheck', component: () => import('../views/DeckCheckView.vue'),
        meta: {titleKey: 'deckChecks.pageTitle'}},
    {path: '/decks/:id(\\d+)', name: 'Deck', component: () => import('../views/DeckView.vue'), meta: {titleKey: 'decks.title'}},
    {path: '/scannen/vorlage', name: 'Templates', component: () => import('../views/TemplatesView.vue'),
        meta: {titleKey: 'templates.title'}},
    {path: '/sortierer', name: 'Sorters', component: () => import('../views/SorterView.vue'),
        meta: {titleKey: 'sorter.title'}},
    {path: '/sortierer/plaene', name: 'SortPlans', component: () => import('../views/SortPlansView.vue'),
        meta: {titleKey: 'plans.title'}},
    {path: '/karten', name: 'Cards', component: () => import('../views/CardsView.vue'),
        meta: {titleKey: 'cards.title'}},
    {path: '/konto', name: 'Account', component: () => import('../views/AccountView.vue'),
        meta: {titleKey: 'account.title'}},
    {path: '/admin/nutzer', name: 'AdminUsers', component: () => import('../views/AdminUsersView.vue'),
        meta: {titleKey: 'admin.users.title', admin: true}},
    {path: '/admin/kartendaten', name: 'AdminCardData', component: () => import('../views/AdminCardDataView.vue'),
        meta: {titleKey: 'admin.cardData.title', admin: true}},
    {path: '/handy/:token', name: 'Phone', component: () => import('../views/PhoneView.vue'),
        meta: {titleKey: 'phone.title', public: true, bare: true}},
    {path: '/:pathMatch(.*)*', name: 'NotFound', component: () => import('../views/NotFoundView.vue'),
        meta: {titleKey: 'notFound.title', public: true}},
]

/**
 * The app's router. Every route except the public ones needs a signed-in user and sends everyone
 * else to the login with the wanted path in `weiter`; admin routes send users home. A request that
 * finds the session of a signed-in user gone sends them to the login as well.
 */
export function createAppRouter(history: RouterHistory) {
    const router = createRouter({history, routes, scrollBehavior: () => ({top: 0})})
    onSessionEnded(() => {
        const session = useSession()
        if (!session.user.value) return
        session.forget()
        const current = router.currentRoute.value
        if (!current.meta.public) void router.push({name: 'Login', query: {weiter: current.fullPath}})
    })
    router.beforeEach(async to => {
        const session = useSession()
        await session.load()
        if (to.name === 'Login' && session.user.value) return {name: 'Home'}
        if (to.meta.public) return true
        if (!session.user.value) return {name: 'Login', query: {weiter: to.fullPath}}
        if (to.meta.admin && !session.isAdmin.value) return {name: 'Home'}
        return true
    })
    return router
}
