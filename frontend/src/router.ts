import { createRouter, createWebHistory } from 'vue-router'
import { useAuthStore } from './stores/auth'
import ShopLayout from './layouts/ShopLayout.vue'
import AdminLayout from './layouts/AdminLayout.vue'
import { AUTH_EXPIRED_EVENT } from './api/client'

export const router = createRouter({
  history: createWebHistory(),
  scrollBehavior: (_to, _from, saved) => saved || { top: 0 },
  routes: [
    { path: '/login', component: () => import('./views/shop/ShopLoginView.vue'), meta: { title: '用户登录' } },
    { path: '/admin/login', component: () => import('./views/admin/AdminLoginView.vue'), meta: { title: '管理中心登录' } },
    {
      path: '/', component: ShopLayout, children: [
        { path: '', redirect: '/products' },
        { path: 'products', component: () => import('./views/shop/CatalogView.vue'), meta: { title: '发现好物' } },
        { path: 'products/:id', component: () => import('./views/shop/ProductDetailView.vue'), meta: { title: '商品详情' } },
        { path: 'cart', component: () => import('./views/shop/CartView.vue'), meta: { title: '购物袋', requiresAuth: true } },
        { path: 'orders', component: () => import('./views/shop/OrdersView.vue'), meta: { title: '我的订单', requiresAuth: true } },
        { path: 'orders/:id', component: () => import('./views/shop/OrderDetailView.vue'), meta: { title: '订单详情', requiresAuth: true } },
        { path: 'profile', component: () => import('./views/shop/ProfileView.vue'), meta: { title: '个人中心', requiresAuth: true } },
      ],
    },
    {
      path: '/admin', component: AdminLayout, meta: { requiresAuth: true, admin: true }, children: [
        { path: '', component: () => import('./views/admin/DashboardView.vue'), meta: { title: '工作台' } },
        { path: 'products', component: () => import('./views/admin/ProductsView.vue'), meta: { title: '商品管理' } },
        { path: 'inventory', component: () => import('./views/admin/InventoryView.vue'), meta: { title: '库存管理' } },
        { path: 'users', component: () => import('./views/admin/UsersView.vue'), meta: { title: '用户状态管理' } },
      ],
    },
    { path: '/:pathMatch(.*)*', component: () => import('./views/NotFoundView.vue'), meta: { title: '页面未找到' } },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  if (!auth.ready) await auth.restore()
  if (to.meta.requiresAuth && !auth.isAuthenticated) {
    return { path: to.meta.admin ? '/admin/login' : '/login', query: { next: to.fullPath } }
  }
  if (to.meta.admin && !auth.isAdmin) return { path: '/admin/login' }
  document.title = `${String(to.meta.title || '日常好物')} · 拾物 SIX`
})

window.addEventListener(AUTH_EXPIRED_EVENT, () => {
  const current = router.currentRoute.value
  if (current.meta.requiresAuth) {
    void router.replace({ path: current.meta.admin ? '/admin/login' : '/login', query: { next: current.fullPath, expired: '1' } })
  }
})
