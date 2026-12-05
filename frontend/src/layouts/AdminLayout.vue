<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Grid, Goods, Box, User, SwitchButton, Menu, TopRight } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const mobileOpen = ref(false)
const links = [{ to: '/admin', text: '工作台', icon: Grid }, { to: '/admin/products', text: '商品管理', icon: Goods }, { to: '/admin/inventory', text: '库存管理', icon: Box }, { to: '/admin/users', text: '用户状态', icon: User }]
function logout() { auth.logout(); void router.push('/admin/login') }
</script>

<template>
  <div class="admin-shell">
    <a href="#admin-content" class="skip-link">跳转到主要内容</a>
    <button v-if="mobileOpen" class="sidebar-overlay" aria-label="关闭菜单" @click="mobileOpen = false"></button>
    <aside class="admin-sidebar" :class="{ open: mobileOpen }">
      <RouterLink to="/admin" class="brand admin-brand"><span class="brand-symbol">6</span><span>拾物 <em>SIX</em><small>管理中心</small></span></RouterLink>
      <p class="nav-label">工作空间</p>
      <nav aria-label="管理导航"><RouterLink v-for="link in links" :key="link.to" :to="link.to" :class="{ selected: route.path === link.to }" @click="mobileOpen = false"><el-icon><component :is="link.icon" /></el-icon>{{ link.text }}</RouterLink></nav>
      <div class="sidebar-bottom"><span class="workspace-indicator">本地商店 · 运营工作空间</span><RouterLink to="/products">访问用户商店 <el-icon><TopRight /></el-icon></RouterLink></div>
    </aside>
    <div class="admin-workspace">
      <header class="admin-topbar"><div class="breadcrumb"><button class="mobile-menu icon-button" aria-label="展开菜单" @click="mobileOpen = true"><el-icon><Menu /></el-icon></button><span>管理中心</span><span class="breadcrumb-divider">/</span><strong>{{ route.meta.title }}</strong></div><div class="admin-account"><span class="admin-avatar">{{ auth.user?.username.charAt(0).toUpperCase() }}</span><span>{{ auth.user?.username }}<small>管理员</small></span><el-button text aria-label="退出管理中心" title="退出登录" @click="logout"><el-icon><SwitchButton /></el-icon></el-button></div></header>
      <main id="admin-content" class="admin-content"><RouterView /></main>
      <footer class="admin-footer">拾物 SIX 管理中心<span>模拟交易环境 · CNY</span></footer>
    </div>
  </div>
</template>
