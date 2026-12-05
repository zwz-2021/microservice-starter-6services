<script setup lang="ts">
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, Lock, User } from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/api/client'
import { credentialInputError } from '@/validation/identity'

const auth = useAuthStore()
const router = useRouter()
const form = reactive({ username: '', password: '' })
const busy = ref(false)
const error = ref('')

async function submit() {
  if (busy.value) return
  const input = { username: form.username.trim(), password: form.password }
  error.value = credentialInputError(input, 'login')
  if (error.value) return
  busy.value = true
  try {
    await auth.login(input, 'admin')
    form.password = ''
    await router.replace('/admin')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <main class="admin-login">
    <section class="login-story" aria-label="拾物管理中心">
      <RouterLink to="/" class="brand"><span class="brand-mark">拾</span> 拾物 <span>SIX / ADMIN</span></RouterLink>
      <div class="story-body">
        <p class="eyebrow">GOOD THINGS. WELL MANAGED.</p>
        <h1>让好物，<br>有条不紊。</h1>
        <p class="story-caption">从一件商品的上架，到每一份库存的流转。<br>在这里，照料生意的每一个细节。</p>
        <div class="story-grid" aria-hidden="true"><span>01<br><b>商品</b></span><span>02<br><b>库存</b></span><span>03<br><b>账户</b></span></div>
      </div>
      <p class="story-footer">拾物 SIX <span>运营管理工作台</span></p>
    </section>
    <section class="login-panel">
      <RouterLink to="/login" class="shop-link">前往用户登录 <el-icon><ArrowRight /></el-icon></RouterLink>
      <div class="login-card">
        <div class="lock-mark"><el-icon :size="25"><Lock /></el-icon></div>
        <p class="eyebrow">WORKSPACE ACCESS</p>
        <h2>管理员登录</h2>
        <p class="subtitle">欢迎回来，请登录你的管理账户。</p>
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="feedback" role="alert" />
        <el-form label-position="top" @submit.prevent="submit">
          <el-form-item label="管理员账号">
            <el-input v-model="form.username" size="large" placeholder="输入管理员账号" autocomplete="username" :prefix-icon="User" :disabled="busy" maxlength="32" aria-label="管理员账号" />
          </el-form-item>
          <el-form-item label="密码">
            <el-input v-model="form.password" size="large" type="password" placeholder="输入登录密码" autocomplete="current-password" show-password :prefix-icon="Lock" :disabled="busy" aria-label="管理员密码" />
          </el-form-item>
          <el-button type="primary" size="large" native-type="submit" :loading="busy" class="login-button">登录管理中心 <el-icon class="button-arrow"><ArrowRight /></el-icon></el-button>
        </el-form>
        <div class="access-note"><el-icon><Lock /></el-icon><p>仅向已授权的管理员开放。<br>管理员账户由项目维护者初始化，不提供公开注册。</p></div>
      </div>
      <p class="panel-footer">SIX BUSINESS SERVICES · ONE WORKSPACE</p>
    </section>
  </main>
</template>

<style scoped>
.admin-login{min-height:100vh;display:grid;grid-template-columns:1fr 1fr;background:#f7f8f4;color:#23352e}.login-story{min-height:100vh;background:#183c30;color:#eef2df;padding:44px 10%;display:flex;flex-direction:column;position:relative;overflow:hidden}.login-story:after{content:'';position:absolute;width:520px;height:520px;border:1px solid #a8bb9c25;border-radius:50%;right:-240px;bottom:-130px;box-shadow:0 0 0 70px #a8bb9c08,0 0 0 140px #a8bb9c04;pointer-events:none}.brand{display:flex;align-items:center;gap:12px;color:inherit;text-decoration:none;font-weight:700;font-size:21px}.brand span:last-child{font-size:10px;letter-spacing:2px;opacity:.65;margin-left:9px}.brand-mark{width:34px;height:38px;border:1px solid #c8d6bc80;border-radius:4px;display:grid;place-items:center;font-size:19px}.story-body{margin:auto 0;padding:80px 0;position:relative;z-index:1}.eyebrow{font-size:10px;font-weight:600;letter-spacing:2.6px;color:#83966c;margin-bottom:20px}.login-story .eyebrow{color:#c7d5b4}h1{font-size:clamp(42px,4.2vw,66px);font-weight:500;letter-spacing:4px;line-height:1.5;margin:0 0 25px}.story-caption{font-size:14px;line-height:2.1;color:#b8c8bb}.story-grid{display:flex;gap:0;margin-top:52px}.story-grid span{width:100px;border-left:1px solid #668774;padding-left:17px;font-size:11px;line-height:2;color:#9fb69d}.story-grid b{font-size:14px;font-weight:400;color:#e3e9d5}.story-footer{display:flex;justify-content:space-between;font-size:11px;letter-spacing:2px;position:relative;z-index:1}.story-footer span{color:#9caf9f;letter-spacing:1px}.login-panel{position:relative;display:flex;align-items:center;justify-content:center;padding:90px 12%}.shop-link{position:absolute;right:42px;top:40px;display:flex;align-items:center;gap:10px;font-size:13px;color:#66776c;text-decoration:none}.login-card{width:100%;max-width:370px}.lock-mark{width:56px;height:56px;display:grid;place-items:center;background:#e8eee2;border-radius:15px;color:#466247;margin-bottom:30px}.login-card .eyebrow{margin-bottom:12px}h2{font-size:30px;font-weight:600;margin:0 0 12px;letter-spacing:1px}.subtitle{font-size:14px;color:#7b857d;margin:0 0 35px}.feedback{margin-bottom:20px}.login-card :deep(.el-form-item){margin-bottom:23px}.login-card :deep(.el-form-item__label){font-size:13px;font-weight:500;color:#425449}.login-card :deep(.el-input__wrapper){min-height:46px;border-radius:7px}.login-button{width:100%;height:48px;margin-top:6px}.button-arrow{margin-left:12px}.access-note{display:flex;gap:10px;margin-top:26px;color:#929a90;font-size:11px;line-height:1.8}.access-note .el-icon{flex-shrink:0;margin-top:4px}.access-note p{margin:0}.panel-footer{position:absolute;bottom:29px;font-size:9px;color:#a3aa9e;letter-spacing:1.8px}@media(max-width:760px){.admin-login{grid-template-columns:1fr}.login-story{min-height:auto;padding:27px 28px}.story-body{padding:35px 0 8px}.story-body h1{font-size:35px;line-height:1.35}.story-caption,.story-grid,.story-footer,.story-body .eyebrow{display:none}.login-panel{padding:72px 28px 85px;min-height:540px}.shop-link{right:28px;top:23px}.login-card{max-width:430px}.lock-mark{display:none}}
</style>
