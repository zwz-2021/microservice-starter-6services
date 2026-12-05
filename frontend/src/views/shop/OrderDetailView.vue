<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { orderApi } from '@/api'
import { errorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { Order } from '@/types'
import OrderStatus from '@/components/shop/OrderStatus.vue'
import { dateTime, money, orderLabels, terminalStatuses } from '@/components/shop/format'
import { clearOrderAction, orderActionKey, readOrderAction, saveOrderAction } from '@/components/shop/checkoutIntent'

const route = useRoute(); const auth = useAuthStore()
const order = ref<Order | null>(null); const loading = ref(false); const busy = ref<'pay' | 'cancel' | null>(null); const error = ref(''); const actionError = ref(''); const waiting = ref(false); const pollingStopped = ref(false)
const uncertainAction = ref<'pay' | 'cancel' | null>(null)
const confirming = ref(false)
const polls = ref(0); let timer: ReturnType<typeof setTimeout> | undefined; let generation = 0; let readSequence = 0
const paymentLabels: Record<string,string> = { NOT_STARTED:'尚未付款', UNKNOWN:'结果待确认', PROCESSING:'付款处理中', SUCCESS:'付款成功', FAILED:'付款失败', CLOSED:'付款已关闭' }
const reservationLabels: Record<string,string> = { UNKNOWN:'待确认', RESERVED:'已预留', CONFIRMED:'已确认', RELEASED:'已释放', EXPIRED:'已过期' }
const descriptions: Record<string,string> = {
  CREATING:'正在确认商品价格与库存，请稍候。', PENDING_PAYMENT:'好物已经为你预留，请在到期前完成模拟付款。',
  PAYING:'付款请求已提交，正在等待最终结果。', PAYMENT_RECONCILING:'付款结果暂时不确定，系统正在核对，请勿重复创建订单。',
  STOCK_CONFIRMING:'付款已确认，正在完成库存确认。', COMPENSATING:'正在完成订单取消或资源释放，请以最终订单状态为准。',
  PAID:'付款与库存均已确认，感谢你的选择。', CANCELLED:'订单已取消，相关库存已释放。', EXPIRED:'订单已过期，相关库存已释放。',
  PAYMENT_FAILED:'本次模拟付款未成功，该订单已结束。', CREATE_FAILED:'订单未能创建成功，请核对原因后重新选购。',
}
const isTerminal = computed(() => !!order.value && terminalStatuses.has(order.value.status))
const canPay = computed(() => order.value?.status === 'PENDING_PAYMENT')
const canCancel = computed(() => !!order.value && ['CREATING','PENDING_PAYMENT','PAYING','PAYMENT_RECONCILING'].includes(order.value.status))
const activeStep = computed(() => order.value?.status === 'PAID' ? 4 : ['STOCK_CONFIRMING'].includes(order.value?.status ?? '') ? 3 : ['PAYING','PAYMENT_RECONCILING'].includes(order.value?.status ?? '') ? 2 : order.value?.status === 'PENDING_PAYMENT' ? 1 : 0)
function stopTimer() { if (timer) clearTimeout(timer); timer = undefined }
function schedule(delay = 2000) {
  stopTimer()
  if (isTerminal.value || (order.value?.status === 'PENDING_PAYMENT' && !uncertainAction.value)) { waiting.value = false; return }
  if (polls.value >= 30) { waiting.value = false; pollingStopped.value = true; return }
  waiting.value = true
  timer = setTimeout(() => { polls.value++; void load(false) }, Math.min(10000, Math.max(2000, delay)))
}
async function load(manual = true) {
  stopTimer(); const current = generation; const currentRead = ++readSequence
  if (manual) { polls.value = 0; pollingStopped.value = false; loading.value = true }
  error.value = ''
  try {
    const result = await orderApi.get(String(route.params.id))
    if (current !== generation || currentRead !== readSequence) return
    order.value = result
    if (terminalStatuses.has(result.status)) { uncertainAction.value = null; waiting.value = false; actionError.value = ''; if (auth.user) clearOrderAction(auth.user.id, result.id) }
    schedule()
  } catch (e) { if (current === generation && currentRead === readSequence) { error.value = errorMessage(e); waiting.value = false; pollingStopped.value = true } }
  finally { if (current === generation && currentRead === readSequence) loading.value = false }
}
async function command(action: 'pay' | 'cancel', retry = false) {
  if (!auth.user || !order.value || busy.value || confirming.value) return
  const userId = auth.user.id; const current = generation; const id = order.value.id
  if (!retry) {
    confirming.value = true
    try { await ElMessageBox.confirm(action === 'pay' ? `确认模拟付款 ${money(order.value.totalAmount)}？本操作不涉及真实资金。` : '确认取消这笔订单？若付款已成功，最终结果可能仍为已付款。', action === 'pay' ? '确认模拟付款' : '取消订单', { confirmButtonText: action === 'pay' ? '确认付款' : '确认取消', cancelButtonText: '再想一下', type: action === 'pay' ? 'info' : 'warning' }) }
    catch { return }
    finally { confirming.value = false }
  }
  if (generation !== current || auth.user?.id !== userId || order.value?.id !== id || busy.value) return
  stopTimer(); readSequence++; loading.value = false; busy.value = action; actionError.value = ''; pollingStopped.value = false; polls.value = 0
  try {
    const key = orderActionKey(userId, id, action)
    saveOrderAction(userId, id, action)
    uncertainAction.value = action
    const result = action === 'pay' ? await orderApi.pay(id, key) : await orderApi.cancel(id, key)
    if (current !== generation) return
    if (result.order) order.value = result.order
    if (result.order && terminalStatuses.has(result.order.status)) {
      uncertainAction.value = null; waiting.value = false
      clearOrderAction(userId, id)
      if (result.order.status === 'PAID') ElMessage.success(action === 'cancel' ? '付款已经完成，订单最终为已付款。' : '模拟付款已完成')
      else if (result.order.status === 'CANCELLED') ElMessage.success('订单已取消')
      else ElMessage.info(orderLabels[result.order.status] || '订单状态已更新')
    } else { schedule(result.retryAfter * 1000); if (!result.order) await load(false) }
  } catch (e) {
    if (current !== generation) return
    actionError.value = `${errorMessage(e)} 请查询订单状态，或用原请求再次确认结果。`
    schedule()
  } finally { if (current === generation) busy.value = null }
}
watch(() => route.params.id, () => {
  generation++; stopTimer(); order.value = null; actionError.value = ''; busy.value = null
  try { uncertainAction.value = auth.user ? readOrderAction(auth.user.id, String(route.params.id)) : null }
  catch (e) { uncertainAction.value = null; actionError.value = errorMessage(e) }
  if (uncertainAction.value) actionError.value = '上次操作需要确认，正在查询订单最新状态。'
  void load()
}, { immediate:true })
onBeforeUnmount(() => { generation++; stopTimer() })
</script>

<template>
  <div class="order-detail-page"><RouterLink to="/orders" class="back-link">← 返回我的订单</RouterLink><div class="detail-heading"><div><p class="eyebrow">EVERY ORDER, THOUGHTFULLY HANDLED</p><h1>订单详情</h1></div><el-button :loading="loading" :disabled="!!busy" @click="load()">刷新状态</el-button></div><el-alert v-if="error" :title="error" type="error" show-icon :closable="false" class="detail-alert"/><el-skeleton v-if="loading && !order" :rows="10" animated/><template v-if="order"><section class="status-panel"><div><OrderStatus :status="order.status"/><h2>{{ orderLabels[order.status] || '状态待确认' }}</h2><p>{{ descriptions[order.status] || '此订单状态需要进一步确认，请稍后刷新。' }}</p><p v-if="order.status === 'PENDING_PAYMENT' && order.expiresAt" class="expires">请在 {{ dateTime(order.expiresAt) }} 前付款</p><span v-if="waiting" class="polling-note">正在自动查询最新状态…</span></div><div class="status-actions"><el-button v-if="canPay" type="primary" size="large" :loading="busy === 'pay'" :disabled="!!busy" @click="command('pay')">模拟付款 {{ money(order.totalAmount) }}</el-button><el-button v-if="canCancel" :loading="busy === 'cancel'" :disabled="!!busy" @click="command('cancel')">取消订单</el-button></div></section><el-steps v-if="!isTerminal || order.status === 'PAID'" :active="activeStep" finish-status="success" align-center class="order-steps"><el-step title="创建订单"/><el-step title="等待付款"/><el-step title="确认结果"/><el-step title="完成订单"/></el-steps><el-alert v-if="actionError" :title="actionError" type="warning" :closable="false" show-icon class="detail-alert"><template #default><el-button v-if="uncertainAction && !isTerminal" text :disabled="!!busy" @click="command(uncertainAction, true)">用原请求确认{{ uncertainAction === 'pay' ? '付款' : '取消' }}结果</el-button></template></el-alert><el-alert v-if="pollingStopped && !isTerminal" title="自动查询已暂停，可以点击“刷新状态”继续确认。" type="info" :closable="false" class="detail-alert"/><el-alert v-if="order.manualReviewRequired" title="此订单需要人工核对，请联系管理员并提供下方订单编号。" type="warning" :closable="false" show-icon class="detail-alert"/>
      <section class="order-section"><h2>这次选择的好物</h2><div v-if="!order.items.length" class="snapshot-pending">订单快照尚在确认中，商品与金额将在确认后显示。</div><div v-for="item in order.items" :key="item.productId" class="order-item"><div><RouterLink :to="`/products/${item.productId}`">{{ item.productName }}</RouterLink><p>{{ money(item.unitPrice) }} × {{ item.quantity }}</p></div><strong>{{ money(item.lineAmount) }}</strong></div><div class="order-total"><span>订单合计</span><strong>{{ money(order.totalAmount) }}</strong></div></section>
      <section class="order-section"><h2>订单信息</h2><dl class="order-metadata"><div><dt>订单编号</dt><dd class="order-id">{{ order.id }}</dd></div><div><dt>创建时间</dt><dd>{{ dateTime(order.createdAt) }}</dd></div><div><dt>支付状态</dt><dd>{{ paymentLabels[order.paymentStatus] || '待确认' }}</dd></div><div><dt>库存状态</dt><dd>{{ reservationLabels[order.reservationStatus] || '待确认' }}</dd></div><div v-if="order.failureCode"><dt>处理提示</dt><dd>{{ order.failureCode }}</dd></div><div><dt>最近更新</dt><dd>{{ dateTime(order.updatedAt) }}</dd></div></dl></section><p class="payment-disclaimer">这是本地模拟交易，不涉及真实资金。付款与取消请求的最终结果以订单状态为准。</p></template>
  </div>
</template>
<style scoped>
.order-detail-page{padding:20px 0 60px;max-width:980px;margin:0 auto}.back-link{font-size:12px;color:#819174;text-decoration:none}.detail-heading{display:flex;align-items:center;justify-content:space-between;margin:28px 0}.eyebrow{font-size:10px;color:#9aa48d;letter-spacing:2px}.detail-heading h1{font-size:29px;font-weight:500;margin:14px 0}.status-panel{background:#edf1e5;border:1px solid #e0e7d5;border-radius:5px;padding:30px;display:flex;align-items:center;justify-content:space-between;gap:25px}.status-panel h2{font-size:24px;font-weight:500;margin:17px 0 13px}.status-panel p{font-size:12px;color:#7c8d6b;line-height:1.9;margin:0}.status-panel .expires{color:#9d8056;margin-top:12px}.status-actions{display:flex;flex-direction:column;gap:12px;flex-shrink:0}.status-actions .el-button{margin:0}.polling-note{display:inline-block;font-size:10px;margin-top:12px;color:#829c6c}.order-steps{margin:35px 0}.detail-alert{margin-bottom:20px}.order-section{border:1px solid #e2e7da;background:#fffefa;padding:26px 30px;margin-top:25px;border-radius:5px}.order-section h2{font-size:17px;font-weight:500;margin:0 0 22px}.order-item{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #e8ecdf;padding:18px 0;gap:20px}.order-item a{font-size:14px;color:#405434;text-decoration:none}.order-item p{font-size:11px;color:#95a186;margin:10px 0 0}.order-item strong{font-size:15px;font-weight:500;white-space:nowrap}.order-total{display:flex;align-items:center;justify-content:flex-end;gap:30px;margin-top:25px;font-size:12px}.order-total strong{font-size:25px;font-weight:500}.order-metadata{margin:0;display:grid;grid-template-columns:1fr 1fr;gap:20px 35px;font-size:12px}.order-metadata>div{display:flex;gap:20px}.order-metadata dt{flex-shrink:0;color:#9aa58b;width:60px}.order-metadata dd{margin:0;color:#6b7c5b;overflow-wrap:anywhere;line-height:1.6}.order-id{font-family:monospace;font-size:11px}.snapshot-pending{font-size:13px;color:#95a186;padding:20px 0}.payment-disclaimer{font-size:10px;color:#a0aa93;line-height:1.9;text-align:center;margin-top:25px}@media(max-width:650px){.status-panel{padding:23px;flex-direction:column;align-items:stretch}.status-actions{flex-direction:row;flex-wrap:wrap}.order-section{padding:23px 20px}.order-metadata{grid-template-columns:1fr}.order-steps :deep(.el-step__title){font-size:11px}.status-panel h2{font-size:22px}.detail-heading h1{font-size:25px}}
</style>
