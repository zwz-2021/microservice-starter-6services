<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { orderApi } from '@/api'
import { errorMessage } from '@/api/client'
import type { Order } from '@/types'
import OrderStatus from '@/components/shop/OrderStatus.vue'
import { dateTime, money } from '@/components/shop/format'
const router = useRouter()
const orders = ref<Order[]>([]); const total = ref(0); const page = ref(1); const loading = ref(false); const error = ref(''); const filter = ref('all')
const shownOrders = computed(() => orders.value.filter(order => filter.value === 'all' || (filter.value === 'pending' ? !['PAID','CANCELLED','EXPIRED','PAYMENT_FAILED','CREATE_FAILED'].includes(order.status) : filter.value === 'paid' ? order.status === 'PAID' : ['CANCELLED','EXPIRED','PAYMENT_FAILED','CREATE_FAILED'].includes(order.status))))
let sequence = 0
async function load() {
  const current = ++sequence; loading.value = true; error.value = ''
  try { const result = await orderApi.list({ page: page.value - 1, size: 10 }); if (current === sequence) { orders.value = result.items; total.value = result.totalElements } }
  catch (e) { if (current === sequence) error.value = errorMessage(e) }
  finally { if (current === sequence) loading.value = false }
}
onMounted(load)
</script>
<template>
  <div class="orders-page"><div class="page-heading"><div><p class="eyebrow">YOUR COLLECTION, IN MOTION</p><h1>我的订单</h1></div><el-button :loading="loading" @click="load">刷新订单</el-button></div><div class="orders-toolbar"><el-radio-group v-model="filter"><el-radio-button value="all">全部</el-radio-button><el-radio-button value="pending">处理中</el-radio-button><el-radio-button value="paid">已付款</el-radio-button><el-radio-button value="closed">已结束</el-radio-button></el-radio-group><span>状态筛选仅作用于当前页</span></div>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon/><el-skeleton v-else-if="loading" :rows="8" animated/><el-empty v-else-if="!shownOrders.length" :description="total ? '当前页没有符合筛选条件的订单。' : '你还没有订单，去发现喜欢的好物吧。'"><el-button v-if="!total" type="primary" @click="router.push('/products')">去逛逛</el-button></el-empty><div v-else class="order-list"><article v-for="order in shownOrders" :key="order.id" class="order-card"><header><div><span class="order-number">订单 {{ order.id.slice(0,8).toUpperCase() }}</span><time>{{ dateTime(order.createdAt) }}</time></div><OrderStatus :status="order.status"/></header><div class="order-body"><div class="order-mini-art" aria-hidden="true">{{ order.items[0]?.productName.slice(0,1) || '拾' }}</div><div class="order-items"><h2>{{ order.items[0]?.productName || '正在确认商品信息' }}</h2><p v-if="order.items.length">{{ order.items.length > 1 ? `等 ${order.items.length} 种商品 · ` : '' }}共 {{ order.items.reduce((sum,item) => sum + item.quantity, 0) }} 件</p><p v-else>订单已接受，等待快照确认</p><p v-if="order.manualReviewRequired" class="manual-note">此订单需要人工核对</p></div><div class="order-amount"><strong>{{ money(order.totalAmount) }}</strong><el-button :type="order.status === 'PENDING_PAYMENT' ? 'primary' : 'default'" @click="router.push(`/orders/${order.id}`)">{{ order.status === 'PENDING_PAYMENT' ? '去付款' : '查看订单' }} →</el-button></div></div></article></div><el-pagination v-if="total > 10" v-model:current-page="page" :page-size="10" :total="total" layout="prev, pager, next" class="orders-pagination" @current-change="load"/>
  </div>
</template>
<style scoped>
.orders-page{padding:25px 0 60px}.page-heading{display:flex;align-items:center;justify-content:space-between;margin-bottom:25px}.eyebrow{font-size:10px;letter-spacing:2px;color:#8c987e}.page-heading h1{font-size:29px;font-weight:500;margin:15px 0}.orders-toolbar{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:28px}.orders-toolbar>span{font-size:11px;color:#a0a68f}.order-list{display:grid;gap:20px}.order-card{border:1px solid #e2e6da;border-radius:6px;overflow:hidden;background:#fffefa}.order-card header{background:#f0f2eb;padding:16px 23px;display:flex;align-items:center;justify-content:space-between;gap:15px}.order-card header>div{display:flex;gap:22px;align-items:center}.order-number{font-size:12px;font-weight:500;letter-spacing:1px}.order-card time{font-size:11px;color:#98a18b}.order-body{display:flex;align-items:center;gap:20px;padding:25px 23px}.order-mini-art{width:72px;height:80px;border-radius:4px;background:#e8ecdf;display:grid;place-items:center;color:#8c9c7d;font-size:27px;font-family:serif;flex-shrink:0}.order-items{min-width:0}.order-items h2{font-size:15px;font-weight:500;margin:0 0 11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.order-items p{font-size:11px;color:#919c82;margin:0;line-height:1.7}.order-items .manual-note{color:#ae8451;margin-top:8px}.order-amount{margin-left:auto;display:flex;align-items:flex-end;flex-direction:column;gap:14px;flex-shrink:0}.order-amount strong{font-size:19px;font-weight:500}.orders-pagination{justify-content:center;margin-top:30px}@media(max-width:600px){.orders-toolbar{align-items:flex-start;flex-direction:column}.order-card header{padding:14px}.order-card header>div{gap:7px;flex-direction:column;align-items:flex-start}.order-body{padding:18px 14px;gap:12px;flex-wrap:wrap}.order-mini-art{width:55px;height:65px}.order-items{flex:1}.order-amount{width:100%;flex-direction:row;justify-content:space-between;align-items:center;padding-top:8px}.order-items h2{font-size:13px}}
</style>
