import {createRouter, type RouteRecordRaw, type RouterHistory} from 'vue-router'

const routes: RouteRecordRaw[] = [
    {path: '/', name: 'Home', component: () => import('../views/HomeView.vue'), meta: {titleKey: 'nav.home'}},
    {path: '/:pathMatch(.*)*', name: 'NotFound', component: () => import('../views/NotFoundView.vue'),
        meta: {titleKey: 'notFound.title'}},
]

/** The app's router. */
export function createAppRouter(history: RouterHistory) {
    return createRouter({history, routes, scrollBehavior: () => ({top: 0})})
}
