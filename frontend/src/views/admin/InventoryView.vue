<script setup lang="ts">
import { computed, onBeforeUnmount, watch } from 'vue'
import { onBeforeRouteUpdate, useRoute } from 'vue-router'
import { Box, Search, Refresh } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { inventoryApi, productApi } from '@/api'
import { pendingCommand } from './pendingCommand'
import { createInventoryEditor, type InventoryIntent } from './inventoryEditor'

const route = useRoute()
const editor = createInventoryEditor({
  getProduct: productApi.get,
  getStock: inventoryApi.getAdmin,
  initialize: inventoryApi.initialize,
  adjust: inventoryApi.adjust,
  pending: pendingCommand<InventoryIntent>('inventory'),
  onSuccess: () => ElMessage.success('库存操作已完成'),
})
const { productId, activeId, product, stock, missing, loading, error, productNotice, saveError, busy, unresolved, mode, form, canSubmit, load, submit } = editor
const formLocked = computed(() => busy.value || unresolved.value || loading.value)
const date = (value: string) => new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))
editor.restore()
watch(() => route.query.productId, (id) => {
  if (!unresolved.value && typeof id === 'string') void load(id)
}, { immediate: true })
onBeforeRouteUpdate((to, from) => {
  if (to.query.productId !== from.query.productId && (busy.value || unresolved.value)) {
    ElMessage.warning('请先确认当前库存操作的结果，再切换商品。')
    return false
  }
})
onBeforeUnmount(editor.dispose)
</script>

<template>
  <div class="inventory-manager">
    <header class="page-heading"><div><p class="eyebrow">INVENTORY</p><h1>库存管理</h1><p class="caption">记录每一次入库与调整，让库存有据可循。</p></div><div class="heading-icon"><el-icon><Box /></el-icon></div></header>
    <section class="lookup-card"><label for="inventory-product-id">定位商品</label><div class="lookup-row"><el-input id="inventory-product-id" v-model="productId" placeholder="输入完整商品 ID" :prefix-icon="Search" :disabled="busy || unresolved" clearable @keyup.enter="load()" /><el-button type="primary" :loading="loading" :disabled="busy || unresolved" @click="load()">查询库存</el-button></div><p>也可以从商品管理的“库存”操作进入，自动带入商品 ID。</p></section>
    <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="feedback" role="alert" />
    <el-alert v-if="productNotice" :title="productNotice" type="info" :closable="false" show-icon class="feedback" />
    <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" show-icon class="feedback" role="alert" />
    <el-alert v-if="unresolved" title="上一次库存操作的结果尚未确认，已恢复原请求。请点击“重试原操作”，同一请求不会重复调整库存。" type="warning" :closable="false" show-icon class="feedback" />
    <div v-if="activeId" class="inventory-grid" v-loading="loading">
      <section class="stock-card"><div class="card-heading"><h2>{{ product?.name || '库存查询' }}</h2><el-button link :icon="Refresh" :disabled="busy || unresolved || loading" @click="load(activeId)">刷新</el-button></div><p class="resource-id">{{ activeId }}</p>
        <div v-if="stock" class="available-block"><span>当前可售库存</span><strong>{{ stock.availableQty.toLocaleString('zh-CN') }} <small>件</small></strong><p>更新于 {{ date(stock.updatedAt) }}</p></div>
        <div v-else class="stock-empty"><el-icon :size="36"><Box /></el-icon><h3>{{ missing ? '库存尚未初始化' : '暂无已确认的库存数据' }}</h3><p>{{ missing ? '为这件商品建立第一笔库存记录。' : '查询成功或操作完成后，将在这里显示。' }}</p></div>
        <div v-if="stock" class="stock-breakdown"><div><span>已预留</span><b data-testid="reserved-qty">{{ stock.reservedQty }}</b></div><div><span>已售出</span><b data-testid="sold-qty">{{ stock.soldQty }}</b></div><div><span>库存版本</span><b data-testid="stock-version">{{ stock.version }}</b></div></div>
        <p v-if="stock" class="snapshot-note">以上为最近读取或操作返回的库存快照；可点击刷新获取最新数量与版本。</p>
        <div class="stock-note"><h3>库存操作规则</h3><p>初始化只执行一次。后续补货或盘点，请使用增减调整，并记录原因。</p><p>预留与售出数量由订单流程维护，不能直接覆盖。</p></div>
      </section>
      <section class="operation-card"><div class="card-heading"><h2>库存操作</h2></div><el-radio-group v-model="mode" :disabled="busy || unresolved || loading" class="mode-switch"><el-radio-button value="initialize" :disabled="!missing">首次初始化</el-radio-button><el-radio-button value="adjust" :disabled="!stock">增减调整</el-radio-button></el-radio-group>
        <!-- Element Plus InputNumber initializes aria-disabled only on mount. Recreate the
             form on lock transitions so its native and accessibility states stay aligned. -->
        <el-form :key="formLocked ? 'locked' : 'editable'" label-position="top" :disabled="formLocked" @submit.prevent="submit">
          <template v-if="mode === 'initialize'"><p class="operation-description">为尚未建立库存的商品设置初始可售数量。</p><el-form-item label="初始库存数量"><el-input-number v-model="form.initialQty" :min="0" :max="1000000000" :precision="0" controls-position="right" aria-label="初始库存数量" /></el-form-item><p class="form-note">已初始化的商品不能再次初始化；不会覆盖已有数量。</p></template>
          <template v-else><p class="operation-description">通过增量调整可售库存，正数代表补货，负数代表减少。</p><el-form-item label="调整数量"><el-input-number v-model="form.delta" :min="-1000000000000" :max="1000000000000" :precision="0" controls-position="right" aria-label="调整数量" /></el-form-item><el-form-item label="当前库存版本"><el-input :model-value="form.expectedVersion === undefined ? '' : String(form.expectedVersion)" readonly placeholder="查询库存后自动获取" aria-label="当前库存版本" data-testid="expected-version" /></el-form-item><p class="version-note">版本由库存服务自动读取。若库存被其他操作更新，系统将刷新最新数量与版本，请核对后再次确认调整。</p><el-form-item label="调整原因"><el-input v-model="form.reason" type="textarea" :rows="3" maxlength="200" show-word-limit placeholder="例如：新品补货、盘点修正" aria-label="库存调整原因" /></el-form-item></template>
        </el-form>
        <el-button type="primary" :loading="busy" :disabled="!canSubmit" class="submit-button" @click="submit">{{ unresolved ? '重试原操作' : mode === 'initialize' ? '初始化库存' : '确认调整' }}</el-button>
      </section>
    </div>
    <section v-else class="initial-state"><span class="initial-icon"><el-icon :size="33"><Box /></el-icon></span><h2>先选择一件商品</h2><p>输入商品 ID，即可查询库存并进行管理。</p><RouterLink to="/admin/products">前往商品管理 →</RouterLink></section>
  </div>
</template>

<style scoped>
.page-heading{display:flex;justify-content:space-between;align-items:center;margin-bottom:27px}.eyebrow{font-size:10px;letter-spacing:2px;color:#85917f;margin:0 0 10px}h1{font-size:27px;letter-spacing:1px;font-weight:600;margin:0 0 10px}.caption{font-size:13px;color:#8a918b;margin:0}.heading-icon{display:grid;place-items:center;width:48px;height:48px;border-radius:12px;background:#e7eddf;color:#7b8f66;font-size:24px}.lookup-card{background:white;border:1px solid #e7ebe1;border-radius:11px;padding:23px 26px;margin-bottom:22px}.lookup-card label{font-size:13px;font-weight:500;display:block;margin-bottom:14px}.lookup-row{display:flex;gap:12px;max-width:750px}.lookup-card p{font-size:11px;color:#939d88;margin:13px 0 0}.feedback{margin-bottom:20px}.inventory-grid{display:grid;grid-template-columns:1fr 1fr;gap:23px;align-items:start}.stock-card,.operation-card{background:white;border:1px solid #e7ebe1;border-radius:11px;padding:27px}.card-heading{display:flex;justify-content:space-between;align-items:center;gap:10px}.card-heading h2{font-size:16px;font-weight:600;margin:0;overflow-wrap:anywhere}.resource-id{font-size:10px;color:#a2aa96;margin:10px 0 30px;overflow-wrap:anywhere}.available-block{background:#f1f4e9;border-radius:8px;padding:25px}.available-block>span{font-size:12px;color:#8b987c}.available-block strong{display:block;font-size:43px;font-weight:500;color:#48633b;font-variant-numeric:tabular-nums;margin:12px 0}.available-block small{font-size:12px;color:#8a9879;margin-left:4px}.available-block p{font-size:10px;color:#9aa78a;margin:0}.stock-breakdown{display:flex;border:1px solid #edf0e6;border-radius:8px;margin-top:20px;padding:19px 10px;gap:12px}.stock-breakdown>div{display:flex;flex:1;flex-direction:column;gap:12px;text-align:center;border-right:1px solid #e8eddf}.stock-breakdown>div:last-child{border:0}.stock-breakdown span{font-size:11px;color:#9aa58b}.stock-breakdown b{font-size:19px;font-weight:500;color:#5c724e}.snapshot-note{font-size:10px;color:#a1aa96;line-height:1.8}.stock-note{border-top:1px solid #edf0e6;margin-top:28px;padding-top:16px}.stock-note h3{font-size:12px;font-weight:500;color:#6f805f}.stock-note p{font-size:11px;line-height:1.9;color:#9ca68f}.mode-switch{margin:25px 0 6px;display:flex}.mode-switch :deep(.el-radio-button){flex:1}.mode-switch :deep(.el-radio-button__inner){width:100%;font-size:12px}.operation-description{font-size:12px;line-height:1.9;color:#909e81;margin:17px 0 23px}.operation-card :deep(.el-form-item__label){font-size:12px;color:#60744f}.operation-card :deep(.el-input-number){width:100%}.form-note,.version-note{font-size:11px;line-height:1.9;color:#98a28a}.version-note{background:#f7f7ef;padding:12px;border-radius:5px;margin-top:-5px;margin-bottom:20px}.submit-button{width:100%;margin-top:10px;height:41px}.stock-empty{display:flex;align-items:center;flex-direction:column;justify-content:center;min-height:190px;background:#f6f8f0;border-radius:8px;color:#a0ae91}.stock-empty h3{font-size:14px;font-weight:400;margin:20px 0 10px}.stock-empty p{font-size:11px;margin:0;padding:0 10px;text-align:center;line-height:1.8}.initial-state{text-align:center;background:white;border:1px solid #e7ebe1;border-radius:11px;padding:70px 20px}.initial-icon{display:grid;place-items:center;width:76px;height:76px;margin:0 auto 25px;background:#f0f4e8;border-radius:50%;color:#9aa98b}.initial-state h2{font-size:18px;font-weight:500}.initial-state p{font-size:12px;color:#9aa38d;margin-bottom:25px}.initial-state a{font-size:12px;color:#6b8156;text-decoration:none}@media(max-width:850px){.inventory-grid{grid-template-columns:1fr}.stock-card,.operation-card,.lookup-card{padding:23px}}@media(max-width:600px){.page-heading h1{font-size:23px}.caption{font-size:12px;line-height:1.8}.heading-icon{display:none}.lookup-row{flex-direction:column}.lookup-row>.el-button{margin:0}.lookup-card p{line-height:1.8}.stock-breakdown{padding:16px 6px}.stock-card,.operation-card,.lookup-card{padding:19px}}
</style>
