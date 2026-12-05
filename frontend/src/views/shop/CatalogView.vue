<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { productApi } from '@/api'
import { errorMessage } from '@/api/client'
import type { Product } from '@/types'
import ProductArtwork from '@/components/shop/ProductArtwork.vue'
import { money } from '@/components/shop/format'

const products = ref<Product[]>([])
const loading = ref(false)
const error = ref('')
const query = ref('')
const appliedQuery = ref('')
const page = ref(1)
const total = ref(0)
let requestSequence = 0
async function load() {
  const sequence = ++requestSequence
  loading.value = true; error.value = ''
  try {
    const result = await productApi.list({ page: page.value - 1, size: 12, q: appliedQuery.value })
    if (sequence !== requestSequence) return
    products.value = result.items; total.value = result.totalElements
  } catch (e) { if (sequence === requestSequence) error.value = errorMessage(e) }
  finally { if (sequence === requestSequence) loading.value = false }
}
function search() { appliedQuery.value = query.value.trim(); page.value = 1; void load() }
onMounted(load)
</script>

<template>
  <div class="catalog-page">
    <section class="catalog-hero">
      <div class="hero-copy"><p class="eyebrow">THE EVERYDAY COLLECTION / 拾物日常</p><h1>好物不必很多，<br>喜欢就刚刚好。</h1><p class="hero-description">为日常留一点空间，<br>也为新的喜欢留一点期待。</p><a href="#collection" class="hero-link">探索全部好物 <span>↘</span></a></div>
      <div class="hero-art" aria-hidden="true"><span class="art-note">SIMPLE OBJECTS.<br>BETTER EVERYDAYS.</span><div class="art-circle"></div><div class="art-vase"></div><div class="art-book book-back"></div><div class="art-book book-front"></div><span class="art-caption">SIX · 日常灵感插画</span></div>
      <span class="hero-edition">VOL. 01 — THE SIMPLE THINGS</span>
    </section>
    <section class="collection-section" id="collection">
      <div class="collection-heading"><div><p class="eyebrow">CURATED FOR YOUR EVERYDAY</p><h2>发现好物 <span v-if="!error && !loading">{{ total }} 件在售</span></h2></div><form class="catalog-search" @submit.prevent="search"><el-input v-model="query" aria-label="搜索商品" placeholder="寻找你喜欢的好物" clearable maxlength="120" @clear="search"><template #prefix><span aria-hidden="true">⌕</span></template></el-input><el-button native-type="submit" :loading="loading">搜索</el-button></form></div>
      <div class="collection-meta"><span>{{ appliedQuery ? `“${appliedQuery}” 的搜索结果` : '全部在售商品' }}</span><span>认真选择 · 简单生活</span></div>
      <el-alert v-if="error" :title="error" type="error" show-icon :closable="false"><template #default><el-button text @click="load">重新加载</el-button></template></el-alert>
      <div v-else-if="loading" class="product-grid"><el-skeleton v-for="n in 4" :key="n" animated><template #template><el-skeleton-item variant="image" style="height:260px"/><el-skeleton-item variant="h3" style="width:60%;margin-top:18px"/><el-skeleton-item variant="text" style="width:30%;margin-top:12px"/></template></el-skeleton></div>
      <el-empty v-else-if="!products.length" :description="appliedQuery ? '没有找到匹配的商品，换个关键词试试。' : '还没有上架的商品，欢迎稍后再来。'"><el-button v-if="appliedQuery" @click="query = ''; search()">查看全部商品</el-button></el-empty>
      <div v-else class="product-grid"><RouterLink v-for="(product,index) in products" :key="product.id" :to="`/products/${product.id}`" class="product-card" :class="`tone-${index % 4}`"><div class="product-cover"><ProductArtwork :name="product.name"/><span class="product-open" aria-hidden="true">↗</span></div><div class="product-description"><span class="product-kicker">SIX / 日常选物</span><h3>{{ product.name }}</h3><p>{{ product.description || '把喜欢的好物，带回日常。' }}</p><div class="product-price"><strong>{{ money(product.unitPrice) }}</strong><span>查看详情 →</span></div></div></RouterLink></div>
      <el-pagination v-if="total > 12 && !error" v-model:current-page="page" :page-size="12" :total="total" layout="prev, pager, next" class="catalog-pagination" @current-change="load" />
    </section>
    <section class="catalog-footnote"><span class="footnote-mark">拾</span><div><h3>把每一天，过成喜欢的样子。</h3><p>不追赶复杂，只发现日常里值得留下的好物。</p></div><span class="footnote-small">SIX / LIFE, SIMPLIFIED.</span></section>
  </div>
</template>

<style scoped>
.catalog-page{padding-bottom:20px}.catalog-hero{min-height:440px;background:#e9ecdf;border-radius:3px;position:relative;display:grid;grid-template-columns:1.05fr 1fr;overflow:hidden;padding:54px 6% 58px}.eyebrow{font-size:10px;letter-spacing:2px;font-weight:600;color:#657361}.hero-copy{position:relative;z-index:2}.hero-copy h1{font-size:clamp(32px,3.1vw,48px);font-weight:500;line-height:1.5;letter-spacing:3px;margin:27px 0 21px;color:#263d30}.hero-description{font-size:13px;line-height:1.9;color:#72806b}.hero-link{display:flex;justify-content:space-between;max-width:165px;border-bottom:1px solid #60705c;padding:17px 0 10px;margin-top:18px;text-decoration:none;color:#344f3c;font-size:13px}.hero-link span{font-size:22px}.hero-art{position:relative;min-height:320px;align-self:center}.art-note{position:absolute;right:0;top:12px;font-size:10px;line-height:1.8;letter-spacing:2px;color:#7b816e}.art-circle{position:absolute;width:240px;height:240px;left:8%;top:40px;border:1px solid #c3cbb9;border-radius:50%}.art-vase{position:absolute;bottom:40px;left:28%;width:120px;height:195px;background:linear-gradient(100deg,#ae987b,#c9b99f 55%,#b69d7c);border-radius:46% 46% 40% 40%;box-shadow:15px 16px 30px #5f614020;transform:rotate(-8deg)}.art-vase:before{content:'';position:absolute;top:-20px;left:35px;width:50px;height:45px;background:#c3af92;border-radius:10px 10px 20px 20px}.art-book{position:absolute;width:145px;height:28px;right:3%;bottom:40px;background:#5c745c;transform:rotate(-8deg);box-shadow:6px 6px 15px #3f523320}.book-front{bottom:68px;right:5%;background:#d7cbaa;transform:rotate(5deg);height:25px}.art-caption{position:absolute;bottom:0;right:10px;font-size:10px;letter-spacing:1px;color:#77836f}.hero-edition{position:absolute;bottom:22px;left:6%;font-size:9px;letter-spacing:2px;color:#7a856e}.collection-section{padding-top:55px}.collection-heading{display:flex;align-items:center;justify-content:space-between;gap:25px}.collection-heading h2{font-size:28px;font-weight:500;margin:12px 0 20px}.collection-heading h2 span{font-size:11px;color:#90948a;margin-left:13px;font-weight:400}.catalog-search{display:flex;gap:9px;width:325px}.collection-meta{display:flex;justify-content:space-between;border-top:1px solid #e2e5db;padding:18px 0 23px;font-size:12px;color:#727b6c}.collection-meta>span:last-child{font-size:11px;color:#a0a498}.product-grid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:25px}.product-card{color:inherit;text-decoration:none;min-width:0}.product-cover{position:relative;overflow:hidden;border-radius:3px}.product-card :deep(.product-artwork){transition:transform .35s;min-height:250px}.product-card:hover :deep(.product-artwork){transform:scale(1.035)}.tone-1 :deep(.product-artwork){background:#ece5db}.tone-1 :deep(.artwork-shape){background:#d2c4ae;color:#766141}.tone-2 :deep(.product-artwork){background:#e1e7e7}.tone-2 :deep(.artwork-shape){background:#bdcdcb;color:#3e6664}.tone-3 :deep(.product-artwork){background:#eee8df}.tone-3 :deep(.artwork-shape){background:#d6c6b5;color:#72513a}.product-open{position:absolute;bottom:15px;right:15px;width:31px;height:31px;border-radius:50%;display:grid;place-items:center;background:#ffffffb8;color:#50604c}.product-description{padding:18px 2px 24px}.product-kicker{font-size:9px;letter-spacing:1.7px;color:#a0a393}.product-description h3{font-size:15px;font-weight:500;line-height:1.5;margin:9px 0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.product-description>p{font-size:11px;color:#969a8f;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin:0 0 17px}.product-price{display:flex;justify-content:space-between;align-items:center}.product-price strong{font-size:16px;font-weight:500}.product-price span{font-size:10px;color:#7f8977}.catalog-pagination{justify-content:center;margin-top:35px}.catalog-footnote{border-top:1px solid #e0e4d9;margin-top:50px;padding:35px 0 20px;display:flex;gap:20px;align-items:center}.footnote-mark{border:1px solid #d7dfd0;padding:12px;font-size:24px;font-family:serif;color:#6d8161}.catalog-footnote h3{font-size:15px;font-weight:500;margin:0 0 9px}.catalog-footnote p{font-size:11px;color:#939c89;margin:0}.footnote-small{margin-left:auto;font-size:9px;letter-spacing:1.5px;color:#939c89}@media(max-width:1100px){.product-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}@media(max-width:850px){.product-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}.catalog-hero{min-height:340px;padding:35px 6% 55px}.hero-art{transform:scale(.8);transform-origin:right center}.catalog-search{width:260px}}@media(max-width:600px){.catalog-hero{grid-template-columns:1fr;min-height:auto;padding:32px 8% 55px}.hero-art{display:none}.hero-copy h1{font-size:32px}.collection-heading{align-items:flex-start;flex-direction:column;gap:0}.catalog-search{width:100%;margin-bottom:20px}.collection-section{padding-top:35px}.product-card :deep(.product-artwork){min-height:190px}.product-card :deep(.artwork-shape){width:80px;height:105px}.product-price span,.footnote-small{display:none}.product-description h3{font-size:13px}.product-description{padding:13px 0 18px}.catalog-footnote{margin-top:25px}.catalog-footnote h3{font-size:13px}}
</style>
