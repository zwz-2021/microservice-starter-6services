<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { cartApi, orderApi, productApi } from '@/api'
import { ApiError, errorMessage, newIdempotencyKey } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { Cart, Product } from '@/types'
import ProductArtwork from '@/components/shop/ProductArtwork.vue'
import { lineAmount, money, sumAmounts } from '@/components/shop/format'
import { clearCheckoutIntent, createCheckoutIntent, readCheckoutIntent, type CheckoutIntent } from '@/components/shop/checkoutIntent'
import { clearEditIntent, readEditIntent, saveEditIntent, type CartEditIntent } from '@/components/shop/cartIntent'

const auth = useAuthStore(); const router = useRouter()
const cart = ref<Cart | null>(null); const products = ref<Record<string, Product>>({}); const productErrors = ref<Record<string,string>>({})
const loading = ref(false); const busy = ref(false); const checkingOut = ref(false); const error = ref(''); const actionError = ref(''); const pending = ref<CheckoutIntent | null>(null)
const pendingEdit = ref<CartEditIntent | null>(null)
const count = computed(() => cart.value?.items.reduce((sum, item) => sum + item.quantity, 0) ?? 0)
const total = computed(() => sumAmounts((cart.value?.items ?? []).flatMap(item => products.value[item.productId] ? [lineAmount(products.value[item.productId]!.unitPrice, item.quantity)] : [])))
const completePrices = computed(() => cart.value?.items.every(item => !!products.value[item.productId]) ?? false)
const cannotCheckout = computed(() => !cart.value?.items.length || !completePrices.value || cart.value.items.some(item => products.value[item.productId]?.status !== 'ON_SALE'))
async function loadProducts() {
  const results = await Promise.allSettled((cart.value?.items ?? []).map(async item => ({ id: item.productId, product: await productApi.get(item.productId) })))
  const nextProducts: Record<string, Product> = {}; const nextErrors: Record<string, string> = {}
  results.forEach((result, index) => { if (result.status === 'fulfilled') nextProducts[result.value.id] = result.value.product; else { const id = cart.value?.items[index]?.productId; if (id) nextErrors[id] = errorMessage(result.reason) } })
  products.value = nextProducts; productErrors.value = nextErrors
}
async function load() {
  loading.value = true; error.value = ''
  try { cart.value = await cartApi.get(); await loadProducts(); if (auth.user) { pending.value = readCheckoutIntent(auth.user.id); pendingEdit.value = readEditIntent(auth.user.id) } }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
async function edit(id: string, quantity?: number) {
  if (!cart.value || !auth.user || busy.value || checkingOut.value) return
  const userId = auth.user.id
  if (quantity != null && (!Number.isInteger(quantity) || quantity < 1 || quantity > 999)) return
  busy.value = true; actionError.value = ''
  try {
    pendingEdit.value ??= { id, quantity, version: cart.value.version, key: newIdempotencyKey() }
    const intent = pendingEdit.value
    saveEditIntent(userId, intent)
    cart.value = intent.quantity == null ? await cartApi.remove(intent.id, intent.version, intent.key) : await cartApi.update(intent.id, { quantity: intent.quantity, expectedVersion: intent.version }, intent.key)
    clearEditIntent(userId); pendingEdit.value = null
    await loadProducts()
  } catch (e) {
    if (e instanceof ApiError && ['VERSION_CONFLICT', 'VALIDATION_ERROR', 'RESOURCE_NOT_FOUND', 'PRODUCT_NOT_PURCHASABLE'].includes(e.code)) { clearEditIntent(userId); pendingEdit.value = null; if (e.code === 'VERSION_CONFLICT') await load() }
    actionError.value = errorMessage(e)
  } finally { busy.value = false }
}
async function checkout() {
  if (!cart.value || !auth.user || checkingOut.value || busy.value) return
  const userId = auth.user.id
  checkingOut.value = true; actionError.value = ''
  const checkoutRoute = router.currentRoute.value.fullPath
  try {
    pending.value = createCheckoutIntent(userId, cart.value.version)
    const result = await orderApi.create(pending.value.cartVersion, pending.value.key)
    clearCheckoutIntent(userId); pending.value = null
    if (auth.user?.id === userId && router.currentRoute.value.fullPath === checkoutRoute) await router.push(`/orders/${result.orderId}`)
  } catch (e) {
    if (e instanceof ApiError && typeof e.details.orderId === 'string') {
      clearCheckoutIntent(userId); pending.value = null
      if (auth.user?.id === userId && router.currentRoute.value.fullPath === checkoutRoute) { ElMessage.warning(errorMessage(e)); await router.push(`/orders/${e.details.orderId}`) }
    } else {
      if (e instanceof ApiError && ['CART_VERSION_MISMATCH', 'CART_EMPTY', 'VALIDATION_ERROR'].includes(e.code)) { clearCheckoutIntent(userId); pending.value = null; if (['CART_VERSION_MISMATCH', 'CART_EMPTY'].includes(e.code)) await load() }
      actionError.value = errorMessage(e)
    }
  } finally { checkingOut.value = false }
}
onMounted(load)
</script>

<template>
  <div class="cart-page"><div class="page-heading"><div><p class="eyebrow">YOUR EVERYDAY FINDS</p><h1>我的购物车 <span v-if="cart">{{ count }} 件好物</span></h1></div><RouterLink to="/products">继续逛逛 →</RouterLink></div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon><template #default><el-button text @click="load">重新加载</el-button></template></el-alert>
    <el-skeleton v-else-if="loading" :rows="8" animated />
    <template v-else-if="cart"><el-alert v-if="pending" title="有一笔下单请求需要确认" description="上次请求的结果尚未确定。继续确认会复用原请求，不会重新创建另一笔订单。" type="warning" :closable="false" show-icon class="cart-alert"/><el-alert v-if="actionError" :title="actionError" type="error" :closable="false" class="cart-alert"/><el-alert v-if="pendingEdit" title="购物车修改结果尚未确认" type="warning" :closable="false" class="cart-alert"><template #default><el-button text :loading="busy" @click="edit(pendingEdit.id, pendingEdit.quantity)">确认上次修改</el-button></template></el-alert>
    <el-empty v-if="!cart.items.length && !pending" description="购物车还空着，去找一件喜欢的好物吧。"><el-button type="primary" @click="router.push('/products')">发现好物</el-button></el-empty>
    <div v-else class="cart-grid"><section class="cart-items"><div class="list-label"><span>商品</span><span>数量 / 金额</span></div><article v-for="item in cart.items" :key="item.productId" class="cart-row"><RouterLink :to="`/products/${item.productId}`"><ProductArtwork :name="products[item.productId]?.name || '?'" compact/></RouterLink><div class="cart-item-info"><RouterLink :to="`/products/${item.productId}`">{{ products[item.productId]?.name || '商品信息暂不可用' }}</RouterLink><p>{{ products[item.productId] ? money(products[item.productId]!.unitPrice) : '价格待确认' }}</p><el-tag v-if="products[item.productId] && products[item.productId]!.status !== 'ON_SALE'" type="warning" size="small">已下架</el-tag><p v-if="productErrors[item.productId]" class="item-error">{{ productErrors[item.productId] }}</p><el-button text size="small" class="remove-button" :aria-label="`移除${products[item.productId]?.name || '商品'}`" :disabled="busy || checkingOut || !!pending || !!pendingEdit" @click="edit(item.productId)">移除</el-button></div><div class="cart-item-quantity"><el-input-number :aria-label="`${products[item.productId]?.name || '商品'}的购买数量`" :model-value="item.quantity" :min="1" :max="999" :precision="0" size="small" :disabled="busy || checkingOut || !!pending || !!pendingEdit" @change="(value: number | undefined) => value !== undefined && value !== item.quantity && edit(item.productId, value)"/><strong>{{ products[item.productId] ? money(lineAmount(products[item.productId]!.unitPrice, item.quantity)) : '待确认' }}</strong></div></article><p class="cart-tip">全购物车一起结算 · 当前价格仅供参考，以订单快照为准</p></section><aside class="checkout-card"><p class="eyebrow">ORDER SUMMARY</p><h2>把喜欢带回家</h2><div class="summary-line"><span>商品数量</span><span>{{ count }} 件</span></div><div class="summary-total"><span>预计合计</span><strong>{{ completePrices ? money(total) : '待确认' }}</strong></div><p class="checkout-note">点击后创建订单并预留库存。<br>你可以在订单详情中完成模拟付款。</p><el-button type="primary" size="large" :loading="checkingOut" :disabled="busy || !!pendingEdit || (cannotCheckout && !pending)" class="checkout-button" @click="checkout">{{ pending ? '确认上次下单结果' : '创建订单' }} →</el-button><p class="simulation-note">本地模拟交易 · 不涉及真实资金</p></aside></div></template>
  </div>
</template>

<style scoped>
.cart-page{padding:25px 0 60px}.page-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:35px}.eyebrow{font-size:10px;letter-spacing:2px;color:#8e987f}.page-heading h1{font-size:29px;font-weight:500;margin:15px 0}.page-heading h1 span{font-size:12px;font-weight:400;color:#929a88;margin-left:12px}.page-heading>a{font-size:12px;color:#687b5b;text-decoration:none}.cart-grid{display:grid;grid-template-columns:minmax(0,1fr) 310px;gap:45px}.list-label{display:flex;justify-content:space-between;font-size:11px;color:#939c88;border-bottom:1px solid #e2e7da;padding-bottom:15px}.cart-row{display:grid;grid-template-columns:88px minmax(0,1fr) auto;gap:20px;padding:25px 0;border-bottom:1px solid #e2e7da}.cart-item-info>a{font-size:14px;color:#35462d;text-decoration:none;line-height:1.6}.cart-item-info p{font-size:12px;color:#8a9480;margin:9px 0}.cart-item-info .item-error{font-size:10px;color:#b87752}.remove-button{padding:0!important;color:#969d8c}.cart-item-quantity{display:flex;flex-direction:column;align-items:flex-end;gap:20px;justify-content:center}.cart-item-quantity strong{font-size:15px;font-weight:500}.cart-tip{font-size:11px;color:#9ba48f;line-height:1.8;margin-top:20px}.checkout-card{background:#eff1e9;padding:30px 25px;align-self:start;border-radius:4px}.checkout-card h2{font-size:22px;font-weight:500;margin:18px 0 35px}.summary-line{font-size:12px;display:flex;justify-content:space-between;color:#879378}.summary-total{display:flex;justify-content:space-between;border-top:1px solid #dce2d1;margin-top:24px;padding-top:23px;align-items:center;font-size:12px}.summary-total strong{font-size:26px;font-weight:500}.checkout-note{font-size:11px;color:#929c86;line-height:1.9;margin:20px 0 28px}.checkout-button{width:100%;font-size:13px}.simulation-note{font-size:10px;color:#9ba48f;text-align:center;margin-top:18px}.cart-alert{margin-bottom:20px}@media(max-width:900px){.cart-grid{grid-template-columns:1fr;gap:30px}.checkout-card{max-width:430px;width:100%;box-sizing:border-box;justify-self:end}}@media(max-width:550px){.cart-row{grid-template-columns:68px minmax(0,1fr);gap:13px}.cart-row :deep(.product-artwork){min-height:68px}.cart-item-quantity{grid-column:2;flex-direction:row;align-items:center;justify-content:space-between;gap:10px}.page-heading h1{font-size:25px}.page-heading h1 span{display:block;margin:10px 0 0}.checkout-card{max-width:none}.cart-item-info>a{font-size:13px}}
</style>
