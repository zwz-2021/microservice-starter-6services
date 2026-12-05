<script setup lang="ts">
import { reactive, ref, onMounted } from 'vue'
import { User as UserIcon, Lock, Check } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { userApi } from '@/api'
import { ApiError, errorMessage } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import type { User } from '@/types'
import { outcomeUnknown, pendingCommand } from './pendingCommand'
import { normalizeUserIdentifier } from '@/validation/identity'

const auth = useAuthStore()
const form = reactive({ id: '', expectedVersion: undefined as number | undefined, status: 'ACTIVE' as User['status'] })
const busy = ref(false)
const unresolved = ref(false)
const recoveryBlocked = ref(false)
const error = ref('')
const result = ref<User | null>(null)
const key = ref('')
const pending = pendingCommand<typeof form>('users')

async function submit() {
  if (busy.value || recoveryBlocked.value) return
  error.value = ''
  const id = normalizeUserIdentifier(form.id)
  if (!id) { error.value = '请输入用户 UUID，或 3–32 位字母、数字、下划线组成的本地账户 ID。'; return }
  if (form.expectedVersion === undefined || !Number.isSafeInteger(form.expectedVersion) || form.expectedVersion < 0) { error.value = '请填写已核实的当前用户版本。'; return }
  if (id === auth.user?.id && form.status === 'DISABLED') { error.value = '不能停用当前登录的管理员账户。'; return }
  if (!unresolved.value && form.status === 'DISABLED') {
    try { await ElMessageBox.confirm('停用后，该用户将无法登录、创建订单或发起支付。确认停用此账户？', '停用账户', { confirmButtonText: '确认停用', cancelButtonText: '取消', type: 'warning' }) }
    catch { return }
  }
  busy.value = true
  try {
    key.value = pending.begin({ ...form, id }, key.value)
    result.value = await userApi.setStatus(id, { status: form.status, expectedVersion: form.expectedVersion }, key.value)
    form.id = result.value.id
    form.expectedVersion = result.value.version
    unresolved.value = false
    pending.clear()
    key.value = ''
    ElMessage.success('账户状态已更新')
  } catch (cause) {
    error.value = errorMessage(cause)
    unresolved.value = outcomeUnknown(cause, unresolved.value)
    if (!unresolved.value) { key.value = ''; pending.clear() }
    if (cause instanceof ApiError && cause.code === 'VERSION_CONFLICT') {
      form.expectedVersion = undefined
      error.value += ' 请核实最新用户版本后重新提交。'
    }
  } finally { busy.value = false }
}
onMounted(() => {
  try {
    const prior = pending.read()
    if (prior) {
      if (typeof prior.input.id !== 'string' || !['ACTIVE', 'DISABLED'].includes(prior.input.status)) throw new Error('未确认的账户请求记录损坏，请联系项目维护者核对原操作结果。')
      Object.assign(form, prior.input)
      key.value = prior.key
      unresolved.value = true
    }
  } catch (cause) {
    error.value = cause instanceof Error ? cause.message : '未确认请求读取失败，请联系项目维护者。'
    unresolved.value = true
    recoveryBlocked.value = true
  }
})
</script>

<template>
  <div class="users-manager">
    <header class="page-heading"><p class="eyebrow">ACCOUNTS</p><h1>账户状态管理</h1><p class="caption">审慎管理账户访问，维护有序的使用环境。</p></header>
    <div class="users-grid">
      <section class="form-card"><div class="card-heading"><span class="card-icon"><el-icon><UserIcon /></el-icon></span><div><h2>更新用户状态</h2><p>通过用户 ID 操作指定账户。</p></div></div>
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="feedback" role="alert" />
        <el-alert v-if="unresolved" title="上一次状态更新尚未确认，已恢复原请求。请重试原操作以确认结果。" type="warning" :closable="false" show-icon class="feedback" />
        <el-form label-position="top" :disabled="busy || unresolved" @submit.prevent="submit">
          <el-form-item label="用户 ID"><el-input v-model="form.id" placeholder="输入用户 UUID 或本地账户的用户名 ID" aria-label="用户 ID" /></el-form-item>
          <el-form-item label="当前用户版本"><el-input-number v-model="form.expectedVersion" :min="0" :max="Number.MAX_SAFE_INTEGER" :precision="0" controls-position="right" placeholder="填写已核实的版本" aria-label="当前用户版本" /></el-form-item>
          <el-form-item label="更新为"><el-radio-group v-model="form.status"><el-radio value="ACTIVE">启用账户</el-radio><el-radio value="DISABLED">停用账户</el-radio></el-radio-group></el-form-item>
        </el-form>
        <el-button type="primary" :loading="busy" :disabled="recoveryBlocked" class="submit-button" @click="submit">{{ unresolved ? '重试原操作' : '确认更新' }}</el-button>
      </section>
      <aside class="side-column"><section class="guide-card"><span class="guide-eyebrow">BEFORE YOU START</span><h2>操作前，请先核实</h2><div class="guide-item"><span>01</span><div><h3>账户标识与版本</h3><p>普通注册用户使用 UUID，本地初始化账户可使用用户名（手机号或管理员账号）作为 ID。当前未提供管理员用户列表，请先核实用户 ID 和版本后操作。</p></div></div><div class="guide-item"><span>02</span><div><h3>停用的影响</h3><p>停用会阻止后续登录、创建订单和发起支付；已签发的登录凭证在到期前可能仍可访问部分接口。</p></div></div><div class="guide-item"><span>03</span><div><h3>权限保持清晰</h3><p>这里只更新启用状态，不修改用户角色。当前管理员不能停用自己的账户。</p></div></div></section>
        <section v-if="result" class="result-card"><div class="result-title"><el-icon><Check /></el-icon> 最近一次操作结果</div><dl><div><dt>用户名</dt><dd>{{ result.username }}</dd></div><div><dt>状态</dt><dd><el-tag :type="result.status === 'ACTIVE' ? 'success' : 'warning'" size="small">{{ result.status === 'ACTIVE' ? '已启用' : '已停用' }}</el-tag></dd></div><div><dt>版本</dt><dd>{{ result.version }}</dd></div><div class="id-row"><dt>用户 ID</dt><dd>{{ result.id }}</dd></div></dl><p>显示本次操作返回的信息，后续更新请核实最新版本。</p></section>
        <p class="security-note"><el-icon><Lock /></el-icon> 状态变更由后端校验管理员权限与数据版本。</p>
      </aside>
    </div>
  </div>
</template>

<style scoped>
.page-heading{margin-bottom:28px}.eyebrow{font-size:10px;letter-spacing:2px;color:#85917f;margin:0 0 10px}h1{font-size:27px;font-weight:600;letter-spacing:1px;margin:0 0 10px}.caption{font-size:13px;color:#8a918b;margin:0}.users-grid{display:grid;grid-template-columns:1.1fr 1fr;gap:26px;align-items:start}.form-card{background:white;border:1px solid #e7ebe0;border-radius:11px;padding:30px}.card-heading{display:flex;gap:15px;align-items:center;margin-bottom:30px}.card-icon{display:grid;place-items:center;width:45px;height:49px;background:#edf2e4;border-radius:10px;font-size:23px;color:#81926e}.card-heading h2{font-size:16px;font-weight:600;margin:0 0 9px}.card-heading p{font-size:11px;color:#9aa48c;margin:0}.feedback{margin-bottom:20px}.form-card :deep(.el-form-item){margin-bottom:26px}.form-card :deep(.el-form-item__label){font-size:12px;color:#6d7c5d}.form-card :deep(.el-input-number){width:100%}.form-card :deep(.el-input__wrapper){min-height:38px}.form-card :deep(.el-radio__label){font-size:12px}.submit-button{width:100%;height:42px;margin-top:5px}.guide-card{background:#eff2e8;border:1px solid #e4e9da;border-radius:11px;padding:29px}.guide-eyebrow{font-size:9px;letter-spacing:1.6px;color:#93a17e}.guide-card h2{font-size:19px;font-weight:500;color:#536c41;margin:15px 0 26px}.guide-item{display:flex;gap:16px;margin-top:24px}.guide-item>span{font-family:Georgia,serif;font-size:21px;color:#a3b28e}.guide-item h3{font-size:12px;font-weight:500;color:#6e8159;margin:0 0 10px}.guide-item p{font-size:11px;color:#939f83;line-height:1.9;margin:0}.result-card{margin-top:23px;border:1px solid #e4eade;background:white;border-radius:11px;padding:25px}.result-title{display:flex;gap:9px;align-items:center;font-size:13px;color:#65834c}.result-card dl{margin:22px 0 0}.result-card dl>div{display:flex;align-items:center;justify-content:space-between;gap:14px;margin-top:17px;font-size:12px}.result-card dt{color:#98a38a;flex-shrink:0}.result-card dd{margin:0;color:#657853}.result-card .id-row dd{font-size:10px;overflow-wrap:anywhere}.result-card>p{font-size:10px;line-height:1.8;color:#a1aa96;margin:20px 0 0}.security-note{display:flex;gap:8px;font-size:10px;color:#a0a991;line-height:1.9;margin:18px 5px}.security-note .el-icon{flex-shrink:0;margin-top:3px}@media(max-width:850px){.users-grid{grid-template-columns:1fr}.form-card,.guide-card{padding:25px}}@media(max-width:600px){h1{font-size:23px}.caption{font-size:12px;line-height:1.8}.form-card,.guide-card{padding:22px}}
</style>
