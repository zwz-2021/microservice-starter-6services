<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { ArrowRight, Box, Goods, User, Refresh, Check } from '@element-plus/icons-vue'
import { productApi } from '@/api'
import { errorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()
const total = ref<number | null>(null)
const busy = ref(false)
const error = ref('')
async function load() {
  busy.value = true
  error.value = ''
  try { total.value = (await productApi.list({ page: 0, size: 1 })).totalElements }
  catch (cause) { total.value = null; error.value = errorMessage(cause) }
  finally { busy.value = false }
}
onMounted(load)
</script>

<template>
  <div class="dashboard">
    <header class="page-heading"><div><p class="eyebrow">OVERVIEW</p><h1>工作台</h1><p class="page-caption">你好，{{ auth.user?.username }}。从这里开始今天的管理工作。</p></div><el-button :icon="Refresh" :loading="busy" @click="load">刷新数据</el-button></header>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="feedback" role="alert" />
    <section class="welcome-banner"><div><span class="banner-label">拾物 SIX · 管理中心</span><h2>每一件好物，<br>都值得用心经营。</h2><p>商品、库存与账户，在一个清晰的工作空间里协作。</p><RouterLink to="/admin/products">管理商品 <el-icon><ArrowRight /></el-icon></RouterLink></div><div class="banner-art" aria-hidden="true"><div class="art-label">SIX<br><small>CURATED GOODS</small></div><div class="art-line"></div></div></section>
    <section class="summary-grid" aria-label="当前工作台信息">
      <article class="summary-card"><span class="summary-label"><el-icon><Goods /></el-icon> 在售商品</span><strong>{{ total === null ? '—' : total }}</strong><span class="summary-foot">商品服务实时读取 · 不含草稿和下架</span></article>
      <article class="summary-card"><span class="summary-label"><el-icon><User /></el-icon> 当前身份</span><strong class="text-value">管理员</strong><span class="summary-foot">已通过账户角色验证</span></article>
      <article class="summary-card"><span class="summary-label"><el-icon><Check /></el-icon> 账户状态</span><strong class="text-value">{{ auth.user?.status === 'ACTIVE' ? '正常使用' : '待确认' }}</strong><span class="summary-foot">{{ auth.user?.username || '—' }}</span></article>
    </section>
    <section class="workspace-section"><div class="section-heading"><h2>常用工作</h2><span>让管理更有条理</span></div><div class="quick-grid">
      <RouterLink to="/admin/products" class="quick-card"><span class="quick-icon"><el-icon><Goods /></el-icon></span><h3>商品管理</h3><p>创建商品，维护定价、介绍和上架状态。</p><span class="quick-link">进入商品管理 <el-icon><ArrowRight /></el-icon></span></RouterLink>
      <RouterLink to="/admin/inventory" class="quick-card"><span class="quick-icon"><el-icon><Box /></el-icon></span><h3>库存管理</h3><p>查询可售库存，完成初始化与增减调整。</p><span class="quick-link">进入库存管理 <el-icon><ArrowRight /></el-icon></span></RouterLink>
      <RouterLink to="/admin/users" class="quick-card"><span class="quick-icon"><el-icon><User /></el-icon></span><h3>账户状态</h3><p>通过用户标识，启用或停用指定账户。</p><span class="quick-link">进入账户管理 <el-icon><ArrowRight /></el-icon></span></RouterLink>
    </div></section>
    <section class="workflow"><div><p class="eyebrow">A THOUGHTFUL WORKFLOW</p><h2>新商品，从这里开始</h2></div><ol><li><span>01</span><div><b>建立商品</b><p>完善名称、介绍和价格</p></div></li><li><span>02</span><div><b>初始化库存</b><p>填写商品可售数量</p></div></li><li><span>03</span><div><b>确认上架</b><p>让用户发现你的好物</p></div></li></ol></section>
  </div>
</template>

<style scoped>
.page-heading{display:flex;align-items:center;justify-content:space-between;gap:20px;margin-bottom:26px}.eyebrow{font-size:10px;letter-spacing:2px;color:#85917f;margin:0 0 10px}.page-heading h1{font-size:27px;letter-spacing:1px;margin:0 0 10px;font-weight:600}.page-caption{font-size:13px;color:#8a918b;margin:0}.feedback{margin-bottom:20px}.welcome-banner{display:flex;justify-content:space-between;background:#e9edde;border-radius:12px;min-height:260px;padding:34px 42px;overflow:hidden;border:1px solid #dfe6d4}.banner-label{font-size:11px;color:#768467;letter-spacing:1px}.welcome-banner h2{font-size:32px;line-height:1.5;font-weight:500;letter-spacing:2px;margin:14px 0 10px}.welcome-banner p{font-size:12px;color:#7e8874}.welcome-banner a{display:flex;align-items:center;gap:10px;font-size:12px;color:#3d5942;text-decoration:none;margin-top:23px;font-weight:600}.banner-art{width:210px;position:relative;display:flex;align-items:center;justify-content:center;margin-right:35px}.art-label{font-family:Georgia,serif;font-size:85px;line-height:.9;color:#607654;letter-spacing:-8px;transform:rotate(-9deg);border:1px solid #8a9d7660;padding:40px 28px;background:#f8f8ed65;box-shadow:16px 17px 0 #cfd7bc55}.art-label small{display:block;font-family:Arial,sans-serif;font-size:8px;letter-spacing:2px;margin-top:22px}.summary-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:20px;margin-top:23px}.summary-card{background:white;border:1px solid #e9ece4;border-radius:10px;padding:23px 25px;display:flex;flex-direction:column;gap:14px}.summary-label{display:flex;align-items:center;gap:8px;font-size:12px;color:#7f897b}.summary-label .el-icon{font-size:16px}.summary-card strong{font-size:32px;color:#253b2c;font-weight:500;font-variant-numeric:tabular-nums;line-height:1.2}.summary-card .text-value{font-size:24px;line-height:1.6}.summary-foot{font-size:10px;color:#9aA18f}.workspace-section{margin-top:34px}.section-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:17px}.section-heading h2,.workflow h2{font-size:17px;margin:0;font-weight:600}.section-heading>span{font-size:11px;color:#9ca390}.quick-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:20px}.quick-card{display:block;background:white;border:1px solid #e7ebe2;border-radius:10px;padding:25px;text-decoration:none;color:inherit;transition:transform .2s,border-color .2s}.quick-card:hover{transform:translateY(-3px);border-color:#b1c2a0}.quick-icon{display:grid;place-items:center;background:#f0f3e9;width:40px;height:40px;border-radius:10px;font-size:21px;color:#6d8257}.quick-card h3{font-size:15px;font-weight:600;margin:17px 0 10px}.quick-card p{font-size:12px;color:#8c9487;line-height:1.8;min-height:38px}.quick-link{font-size:11px;color:#668054;display:flex;align-items:center;gap:8px;margin-top:24px}.workflow{display:flex;align-items:center;gap:40px;background:#f0f2ea;border-radius:10px;margin-top:24px;padding:25px 30px}.workflow ol{display:flex;justify-content:space-between;gap:25px;list-style:none;padding:0;margin:0;flex:1}.workflow li{display:flex;gap:12px;align-items:center}.workflow li>span{font-size:21px;font-family:Georgia,serif;color:#a8b49c}.workflow b{font-size:12px;font-weight:500}.workflow li p{font-size:10px;color:#8c9685;margin:7px 0 0}@media(max-width:1000px){.workflow{align-items:flex-start;flex-direction:column;gap:23px}.workflow ol{width:100%}.banner-art{margin-right:0;width:180px}.welcome-banner{padding:30px}}@media(max-width:700px){.page-heading{align-items:flex-start}.page-heading h1{font-size:23px}.page-caption{line-height:1.7}.summary-grid,.quick-grid{grid-template-columns:1fr}.summary-card{padding:20px}.banner-art{display:none}.welcome-banner{padding:26px;min-height:250px}.welcome-banner h2{font-size:28px}.workflow ol{flex-direction:column;gap:20px}.summary-foot{font-size:11px}.quick-card p{min-height:0}}
</style>
