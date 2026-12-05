<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { Edit, Plus, Refresh, Search } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { productApi } from '@/api'
import { ApiError, errorMessage } from '@/api/client'
import type { Product } from '@/types'
import { outcomeUnknown, pendingCommand } from './pendingCommand'

const router = useRouter()
const products = ref<Product[]>([])
const selected = ref<Product | null>(null)
const loading = ref(false)
const searching = ref(false)
const error = ref('')
const query = ref('')
const productId = ref('')
const page = ref(1)
const size = 10
const total = ref(0)
const dialog = ref(false)
const editing = ref<Product | null>(null)
const saving = ref(false)
const saveError = ref('')
const unresolved = ref(false)
const recoveryBlocked = ref(false)
const commandKey = ref('')
const form = reactive({ name: '', description: '', unitPrice: '', status: 'DRAFT' as Product['status'] })
const pending = pendingCommand<{ editing: Product | null; form: typeof form }>('products')
const statusNames: Record<string, string> = { ON_SALE: '已上架', DRAFT: '草稿', OFF_SALE: '已下架' }
const rows = computed(() => selected.value ? [selected.value] : products.value)
const validId = (id: string) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(id)
const date = (value: string) => new Intl.DateTimeFormat('zh-CN', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value))

async function load() {
  loading.value = true
  error.value = ''
  selected.value = null
  try {
    const result = await productApi.list({ page: page.value - 1, size, q: query.value.trim() })
    products.value = result.items
    total.value = result.totalElements
  } catch (cause) { error.value = errorMessage(cause); products.value = []; total.value = 0 }
  finally { loading.value = false }
}
async function search() { page.value = 1; await load() }
async function locate() {
  error.value = ''
  const id = productId.value.trim().toLowerCase()
  if (!validId(id)) { error.value = '请输入完整的商品 UUID。'; return }
  searching.value = true
  try { selected.value = await productApi.get(id) }
  catch (cause) { error.value = errorMessage(cause) }
  finally { searching.value = false }
}
function openCreate() {
  if (unresolved.value || recoveryBlocked.value) { dialog.value = true; return }
  editing.value = null
  Object.assign(form, { name: '', description: '', unitPrice: '', status: 'DRAFT' })
  saveError.value = ''
  commandKey.value = ''
  unresolved.value = false
  dialog.value = true
}
function openEdit(product: Product) {
  if (unresolved.value || recoveryBlocked.value) { dialog.value = true; return }
  editing.value = product
  Object.assign(form, { name: product.name, description: product.description, unitPrice: product.unitPrice, status: product.status })
  saveError.value = ''
  commandKey.value = ''
  unresolved.value = false
  dialog.value = true
}
async function save() {
  if (saving.value || recoveryBlocked.value) return
  saveError.value = ''
  if (!form.name.trim()) { saveError.value = '请填写商品名称。'; return }
  if (!/^(?:0|[1-9]\d{0,5})\.\d{2}$/.test(form.unitPrice) || form.unitPrice === '0.00') {
    saveError.value = '价格须为 0.01 至 999999.99 的两位小数字符串，例如 39.90。'
    return
  }
  saving.value = true
  try {
    commandKey.value = pending.begin({ editing: editing.value, form: { ...form } }, commandKey.value)
    const common = { name: form.name.trim(), description: form.description, unitPrice: form.unitPrice, status: form.status }
    const saved = editing.value
      ? await productApi.update(editing.value.id, { ...common, expectedVersion: editing.value.version }, commandKey.value)
      : await productApi.create({ ...common, currency: 'CNY' }, commandKey.value)
    selected.value = saved
    productId.value = saved.id
    dialog.value = false
    unresolved.value = false
    commandKey.value = ''
    pending.clear()
    ElMessage.success(editing.value ? '商品已保存' : '商品已创建，请继续初始化库存')
  } catch (cause) {
    saveError.value = errorMessage(cause)
    unresolved.value = outcomeUnknown(cause, unresolved.value)
    if (!unresolved.value) { commandKey.value = ''; pending.clear() }
    if (cause instanceof ApiError && cause.code === 'VERSION_CONFLICT') {
      saveError.value += ' 请关闭编辑窗口，重新定位商品后再修改。'
    }
  } finally { saving.value = false }
}
onMounted(() => {
  void load()
  try {
    const prior = pending.read()
    if (prior) {
      if (!prior.input.form || typeof prior.input.form.name !== 'string' || typeof prior.input.form.unitPrice !== 'string') throw new Error('未确认的商品请求记录损坏，请联系项目维护者核对原操作结果。')
      editing.value = prior.input.editing
      Object.assign(form, prior.input.form)
      commandKey.value = prior.key
      unresolved.value = true
      dialog.value = true
    }
  } catch (cause) {
    unresolved.value = true
    recoveryBlocked.value = true
    saveError.value = cause instanceof Error ? cause.message : '未确认请求读取失败，请联系项目维护者。'
    dialog.value = true
  }
})
</script>

<template>
  <div class="product-manager">
    <header class="page-heading"><div><p class="eyebrow">CATALOG</p><h1>商品管理</h1><p class="caption">照料每一件商品，从初次上架到日常更新。</p></div><el-button type="primary" :icon="Plus" @click="openCreate">新建商品</el-button></header>
    <section class="manager-card">
      <div class="list-heading"><div><h2>{{ selected ? '商品定位结果' : '在售商品' }} <span v-if="!selected">{{ total }}</span></h2><p>默认展示上架商品；草稿与下架商品可通过商品 ID 定位。</p></div><el-button :icon="Refresh" :loading="loading" @click="load">刷新列表</el-button></div>
      <div class="toolbar"><el-input v-model="query" placeholder="搜索在售商品名称" :prefix-icon="Search" maxlength="120" clearable aria-label="搜索商品名称" @keyup.enter="search" /><el-button :loading="loading" @click="search">搜索</el-button><span class="toolbar-divider"></span><el-input v-model="productId" placeholder="粘贴商品 ID，定位任意状态商品" clearable aria-label="定位商品 ID" @keyup.enter="locate" /><el-button :loading="searching" @click="locate">按 ID 定位</el-button></div>
      <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="feedback" role="alert" />
      <div v-if="selected" class="selection-note"><span>已定位商品 · {{ selected.id }}</span><el-button link type="primary" @click="selected = null">返回在售列表</el-button></div>
      <el-table v-loading="loading || searching" :data="rows" class="product-table" row-key="id" :empty-text="error ? '暂时无法读取商品，请重试' : '暂无商品，创建第一件好物吧'">
        <el-table-column label="商品" min-width="250"><template #default="{ row }"><div class="product-cell"><div class="product-initial">{{ row.name.slice(0, 1) }}</div><div><strong>{{ row.name }}</strong><p :title="row.id">{{ row.id }}</p></div></div></template></el-table-column>
        <el-table-column label="价格" width="120"><template #default="{ row }"><span class="price">¥ {{ row.unitPrice }}</span></template></el-table-column>
        <el-table-column label="状态" width="100"><template #default="{ row }"><el-tag :type="row.status === 'ON_SALE' ? 'success' : row.status === 'DRAFT' ? 'info' : 'warning'" effect="light" size="small">{{ statusNames[row.status] || row.status }}</el-tag></template></el-table-column>
        <el-table-column prop="version" label="版本" width="75" />
        <el-table-column label="最近更新" width="165"><template #default="{ row }"><span class="muted">{{ date(row.updatedAt) }}</span></template></el-table-column>
        <el-table-column label="操作" width="145" fixed="right"><template #default="{ row }"><el-button link type="primary" :icon="Edit" @click="openEdit(row)">编辑</el-button><el-button link type="primary" @click="router.push({ path: '/admin/inventory', query: { productId: row.id } })">库存</el-button></template></el-table-column>
      </el-table>
      <div v-if="!selected" class="pagination"><span>共 {{ total }} 件在售商品</span><el-pagination v-model:current-page="page" :page-size="size" :total="total" layout="prev, pager, next" @current-change="load" /></div>
    </section>
    <p class="footer-note">新商品不会自动建立库存。完成创建后，请前往库存管理进行初始化，再确认上架。</p>
    <el-dialog v-model="dialog" :title="editing ? '编辑商品' : '新建商品'" width="570px" class="product-dialog" :close-on-click-modal="!saving && !unresolved" :close-on-press-escape="!saving && !unresolved" :show-close="!saving && !unresolved">
      <el-alert v-if="saveError" :title="saveError" type="error" :closable="false" show-icon class="feedback" role="alert" />
      <el-alert v-if="unresolved" title="写入结果尚未确认。请保留当前页面，点击“重试原操作”，系统将复用原请求，避免重复创建。" type="warning" :closable="false" class="feedback" />
      <el-form label-position="top" :disabled="saving || unresolved" @submit.prevent="save">
        <el-form-item label="商品名称"><el-input v-model="form.name" maxlength="120" show-word-limit placeholder="给好物起一个清晰的名字" aria-label="商品名称" /></el-form-item>
        <el-form-item label="商品介绍"><el-input v-model="form.description" type="textarea" :rows="4" maxlength="2000" show-word-limit placeholder="介绍材质、特点或使用方式" aria-label="商品介绍" /></el-form-item>
        <div class="form-row"><el-form-item label="售价（人民币）"><el-input v-model="form.unitPrice" placeholder="39.90" inputmode="decimal" aria-label="商品售价"><template #prepend>¥</template></el-input></el-form-item><el-form-item label="商品状态"><el-select v-model="form.status" aria-label="商品状态"><el-option label="草稿" value="DRAFT" /><el-option label="已上架" value="ON_SALE" /><el-option label="已下架" value="OFF_SALE" /></el-select></el-form-item></div>
        <p class="form-hint">{{ editing ? `基于当前商品版本 ${editing.version} 保存；并发修改会提示重新读取。` : '建议先保存为草稿，初始化库存后再上架。' }}</p>
      </el-form>
      <template #footer><el-button :disabled="saving || unresolved" @click="dialog = false">取消</el-button><el-button type="primary" :loading="saving" :disabled="recoveryBlocked" @click="save">{{ unresolved ? '重试原操作' : editing ? '保存修改' : '创建商品' }}</el-button></template>
    </el-dialog>
  </div>
</template>

<style scoped>
.page-heading{display:flex;justify-content:space-between;align-items:center;gap:20px;margin-bottom:28px}.eyebrow{font-size:10px;letter-spacing:2px;color:#85917f;margin:0 0 10px}h1{font-size:27px;font-weight:600;letter-spacing:1px;margin:0 0 10px}.caption{font-size:13px;color:#8a918b;margin:0}.manager-card{background:white;border:1px solid #e6ebe0;border-radius:11px;overflow:hidden}.list-heading{display:flex;align-items:center;justify-content:space-between;gap:15px;padding:26px 26px 22px}.list-heading h2{font-size:16px;font-weight:600;margin:0}.list-heading h2 span{font-size:10px;margin-left:8px;padding:3px 8px;border-radius:5px;background:#edf2e6;color:#6a8057}.list-heading p{font-size:11px;color:#929a8c;margin:11px 0 0}.toolbar{display:flex;gap:10px;padding:0 26px 22px;align-items:center}.toolbar>.el-input:first-child{max-width:260px}.toolbar>.el-input{min-width:180px}.toolbar-divider{height:25px;border-left:1px solid #e7eadf;margin:0 7px}.feedback{margin:0 26px 20px;width:auto}.selection-note{padding:12px 26px;background:#f4f6ed;border-top:1px solid #edf0e5;display:flex;justify-content:space-between;gap:10px;align-items:center;font-size:11px;color:#7b886e;overflow-wrap:anywhere}.product-table{--el-table-header-bg-color:#f8f9f5;--el-table-header-text-color:#8a9482;--el-table-text-color:#485944;font-size:12px}.product-table :deep(th.el-table__cell){font-weight:500;height:46px}.product-table :deep(td.el-table__cell){padding:21px 0}.product-table :deep(.el-table__cell:first-child .cell){padding-left:26px}.product-cell{display:flex;align-items:center;gap:13px}.product-initial{width:41px;height:47px;flex-shrink:0;background:#e9eedf;border-radius:6px;display:grid;place-items:center;color:#839172;font-size:19px;font-family:serif}.product-cell strong{font-size:13px;font-weight:500;color:#354a32}.product-cell p{font-size:9px;color:#a0a794;margin:6px 0 0;overflow-wrap:anywhere}.price{font-variant-numeric:tabular-nums;color:#365032}.muted{color:#949c8a;font-size:11px}.pagination{padding:16px 26px;display:flex;justify-content:space-between;align-items:center}.pagination>span{font-size:11px;color:#9aa28f}.footer-note{font-size:11px;color:#a0a894;line-height:1.8;margin:18px 3px}.form-row{display:grid;grid-template-columns:1fr 1fr;gap:18px}.form-row .el-select{width:100%}.form-hint{font-size:11px;color:#8e9981;line-height:1.7}.product-dialog .feedback{margin:0 0 18px}@media(max-width:850px){.toolbar{flex-wrap:wrap}.toolbar>.el-input{flex:1;max-width:none!important;min-width:60%}.toolbar-divider{display:none}.list-heading{align-items:flex-start}.list-heading p{line-height:1.8}.page-heading h1{font-size:23px}.caption{line-height:1.7}}@media(max-width:600px){.toolbar,.list-heading{padding-left:18px;padding-right:18px}.pagination{padding:15px}.pagination>span{display:none}.form-row{grid-template-columns:1fr;gap:0}.selection-note{padding:12px 18px}.page-heading{align-items:flex-start}.page-heading>.el-button{margin-top:23px}}
</style>
