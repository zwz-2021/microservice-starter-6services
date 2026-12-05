<script setup lang="ts">
import { ShoppingBag, User, ArrowRight } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { useRouter } from 'vue-router'
const auth = useAuthStore()
const router = useRouter()
function logout() { auth.logout(); void router.push('/products') }
</script>

<template>
  <div class="shop-shell">
    <a href="#main-content" class="skip-link">跳转到主要内容</a>
    <div class="announcement">留一点时间，发现生活的好物。<span>有序选购 · 从容生活</span></div>
    <header class="shop-header">
      <RouterLink to="/products" class="brand" aria-label="拾物 SIX 首页"><span class="brand-symbol">6</span><span>拾物 <em>SIX</em><small>EVERYDAY, CONSIDERED.</small></span></RouterLink>
      <nav class="shop-nav" aria-label="用户导航"><RouterLink to="/products">发现好物</RouterLink><RouterLink to="/orders">我的订单</RouterLink></nav>
      <div class="shop-actions">
        <RouterLink to="/cart" class="nav-action" aria-label="购物袋"><el-icon><ShoppingBag /></el-icon><span>购物袋</span></RouterLink>
        <el-dropdown v-if="auth.isAuthenticated" trigger="click">
          <button class="profile-trigger" aria-label="账户菜单"><el-icon><User /></el-icon><span>{{ auth.user?.username }}</span></button>
          <template #dropdown><el-dropdown-menu><el-dropdown-item @click="router.push('/profile')">个人中心</el-dropdown-item><el-dropdown-item v-if="auth.isAdmin" @click="router.push('/admin')">管理中心</el-dropdown-item><el-dropdown-item divided @click="logout">退出登录</el-dropdown-item></el-dropdown-menu></template>
        </el-dropdown>
        <RouterLink v-else to="/login" class="nav-action" aria-label="登录或注册"><el-icon><User /></el-icon><span>登录 / 注册</span></RouterLink>
      </div>
    </header>
    <main id="main-content" class="shop-main"><RouterView /></main>
    <footer class="shop-footer"><div><strong>拾物 SIX</strong><p>日常所需，认真挑选。</p></div><div class="footer-note">本地模拟交易，不涉及真实资金。<RouterLink to="/admin/login">管理中心 <el-icon><ArrowRight /></el-icon></RouterLink></div><span class="footer-copyright">© {{ new Date().getFullYear() }} SIX COMMERCE</span></footer>
  </div>
</template>
