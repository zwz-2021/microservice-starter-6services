<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { cartApi, inventoryApi, productApi } from '@/api'
import { ApiError, errorMessage, newIdempotencyKey } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { Product, PublicStock } from '@/types'
import ProductArtwork from '@/components/shop/ProductArtwork.vue'
import { money } from '@/components/shop/format'
import { clearAddIntent, readAddIntent, saveAddIntent, type CartAddIntent } from '@/components/shop/cartIntent'
const route = useRoute(); const router = useRouter(); const auth = useAuthStore()
const product = ref<Product | null>(null); const stock = ref<PublicStock | null>(null)
const loading = ref(false); const busy = ref(false); const error = ref(''); const stockError = ref(''); const actionError = ref(''); const quantity = ref(1)
const recoveryBlocked = ref(false)
const purchasable = computed(() => product.value?.status === 'ON_SALE' && stock.value !== null && stock.value.availableQty > 0)
let sequence = 0
const pendingAdd = ref<CartAddIntent | null>(null)
async function load() {
  const current = ++sequence; loading.value = true; error.value = ''; stockError.value = ''; stock.value = null; product.value = null; quantity.value = 1
  const id = String(route.params.id)
  const results = await Promise.allSettled([productApi.get(id), inventoryApi.get(id)])
  if (current !== sequence) return
  if (results[0].status === 'fulfilled') product.value = results[0].value; else error.value = errorMessage(results[0].reason)
  if (results[1].status === 'fulfilled') stock.value = results[1].value; else stockError.value = errorMessage(results[1].reason)
  loading.value = false
}
async function add() {
  if (!product.value || busy.value) return
  if (!pendingAdd.value && (!Number.isInteger(quantity.value) || quantity.value < 1 || quantity.value > 999)) { actionError.value = '请选择 1–999 之间的整数数量。'; return }
  if (!auth.isAuthenticated) { await router.push({ path: '/login', query: { next: route.fullPath } }); return }
  if (!auth.user) return
  const userId = auth.user.id
  const productId = product.value.id; const current = sequence
  busy.value = true; actionError.value = ''
  try {
    if (!pendingAdd.value) { const cart = await cartApi.get(); if (current !== sequence || auth.user?.id !== userId) return; pendingAdd.value = { productId, quantity: quantity.value, expectedVersion: cart.version, key: newIdempotencyKey() } }
    saveAddIntent(userId, pendingAdd.value)
    const { key, ...body } = pendingAdd.value
    await cartApi.add(body, key)
    clearAddIntent(userId, body.productId); if (current === sequence) pendingAdd.value = null; ElMessage.success('已加入购物车')
  } catch (e) {
    if (e instanceof ApiError && ['VERSION_CONFLICT', 'VALIDATION_ERROR', 'RESOURCE_NOT_FOUND', 'PRODUCT_NOT_PURCHASABLE'].includes(e.code)) { clearAddIntent(userId, productId); if (current === sequence) pendingAdd.value = null }
    if (current !== sequence) return
    actionError.value = errorMessage(e) + (pendingAdd.value ? ' 再次点击将确认本次加入结果，不会重复增加。' : '')
  } finally { busy.value = false }
}
watch(() => [route.params.id, auth.user?.id], () => {
  actionError.value = ''; pendingAdd.value = null; recoveryBlocked.value = false
  try { pendingAdd.value = auth.user ? readAddIntent(auth.user.id, String(route.params.id)) : null }
  catch (e) { recoveryBlocked.value = true; actionError.value = errorMessage(e) }
  if (pendingAdd.value) actionError.value = '上次加入购物车的结果需要确认，再次点击会复用原请求。'
  void load()
}, { immediate: true })
</script>
<template>
  <div class="detail-page"><RouterLink to="/products" class="back-link">← 返回全部好物</RouterLink><el-skeleton v-if="loading" :rows="8" animated class="detail-loading"/><el-alert v-else-if="error" :title="error" type="error" show-icon :closable="false"><template #default><el-button text @click="load">重新加载</el-button></template></el-alert><div v-else-if="product" class="detail-grid"><ProductArtwork :name="product.name" class="detail-art"/><section class="detail-information"><p class="eyebrow">SIX / EVERYDAY OBJECTS</p><h1>{{ product.name }}</h1><p class="detail-price">{{ money(product.unitPrice) }}<span>CNY</span></p><div class="detail-rule"></div><p class="detail-description">{{ product.description || '这件商品暂未填写详细介绍。' }}</p><el-tag v-if="product.status !== 'ON_SALE'" type="info">该商品暂未上架</el-tag><p v-if="stock" class="stock-state"><span :class="{ empty: !stock.availableQty }"></span>{{ stock.availableQty > 0 ? `有货 · 当前可用 ${stock.availableQty} 件` : '暂时缺货' }}</p><el-alert v-if="stockError" title="暂时无法确认库存" :description="stockError" type="warning" :closable="false"/><div class="quantity-row"><span>数量</span><el-input-number aria-label="购买数量" v-model="quantity" :min="1" :max="Math.max(1, Math.min(999, stock?.availableQty ?? 999))" :precision="0" :disabled="busy || !purchasable || !!pendingAdd" /></div><el-alert v-if="actionError" :title="actionError" type="error" :closable="false" class="action-error"/><el-button type="primary" size="large" class="add-button" :loading="busy" :disabled="recoveryBlocked || (!purchasable && !pendingAdd)" @click="add">{{ pendingAdd ? '确认上次加入结果' : '加入购物车' }} <span>＋</span></el-button><RouterLink to="/cart" class="cart-link">查看我的购物车 →</RouterLink><p class="purchase-note">商品金额以创建订单时的价格为准。<br>本项目使用模拟支付，不涉及真实资金。</p></section></div></div>
</template>
<style scoped>
.detail-page{padding:20px 0 55px}.back-link{font-size:12px;text-decoration:none;color:#76806f}.detail-loading{margin-top:40px}.detail-grid{display:grid;grid-template-columns:1.1fr 1fr;gap:8%;margin-top:35px}.detail-art{min-height:520px;border-radius:4px}.detail-art :deep(.artwork-shape){width:190px;height:250px}.detail-art :deep(.artwork-shape span){font-size:80px}.detail-information{padding:20px 0}.eyebrow{font-size:10px;letter-spacing:2px;color:#89947e}.detail-information h1{font-size:30px;line-height:1.5;font-weight:500;margin:24px 0}.detail-price{font-size:30px;font-weight:500}.detail-price span{font-size:11px;letter-spacing:1px;color:#909786;margin-left:15px}.detail-rule{height:1px;background:#e0e4d9;margin:25px 0}.detail-description{font-size:14px;line-height:1.9;color:#7c8476;white-space:pre-wrap;overflow-wrap:anywhere}.stock-state{font-size:12px;color:#5e7453;margin-top:30px;display:flex;gap:8px;align-items:center}.stock-state span{display:inline-block;width:6px;height:6px;border-radius:50%;background:#6e8b5c}.stock-state span.empty{background:#b4a181}.quantity-row{display:flex;justify-content:space-between;align-items:center;margin:25px 0;font-size:13px}.add-button{width:100%;height:49px;justify-content:space-between}.cart-link{display:block;text-align:center;margin:20px 0;color:#627559;text-decoration:none;font-size:12px}.purchase-note{font-size:11px;line-height:1.9;color:#9a9f92;border-top:1px solid #e5e8df;padding-top:20px;margin-top:25px}.action-error{margin-bottom:15px}@media(max-width:750px){.detail-grid{grid-template-columns:1fr;gap:15px;margin-top:25px}.detail-art{min-height:330px}.detail-art :deep(.artwork-shape){width:125px;height:160px}.detail-art :deep(.artwork-shape span){font-size:55px}.detail-information h1{font-size:26px}}
</style>
