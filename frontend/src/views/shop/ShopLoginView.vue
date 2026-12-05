<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/api/client'
import { credentialInputError } from '@/validation/identity'

const auth = useAuthStore()
const router = useRouter()
const route = useRoute()
const registerMode = ref(false)
const busy = ref(false)
const error = ref('')
const notice = ref('')
const credentials = reactive({ username: '', password: '' })
const confirmPassword = ref('')
const heading = computed(() => registerMode.value ? '从这里，开始拾物。' : '欢迎回来。')

function changeMode() { registerMode.value = !registerMode.value; error.value = ''; notice.value = '' }
function nextPath() {
  const next = typeof route.query.next === 'string' ? route.query.next : ''
  return next.startsWith('/') && !next.startsWith('//') && !next.startsWith('/admin') && !next.startsWith('/login') ? next : '/products'
}
async function submit() {
  if (busy.value) return
  error.value = ''; notice.value = ''
  const input = { username: credentials.username.trim(), password: credentials.password }
  error.value = credentialInputError(input, registerMode.value ? 'register' : 'login')
  if (error.value) return
  if (registerMode.value && credentials.password !== confirmPassword.value) { error.value = '两次输入的密码不一致。'; return }
  busy.value = true
  try {
    if (registerMode.value) {
      await auth.register(input)
      await router.replace(nextPath())
    } else {
      await auth.login(input, 'user')
      await router.replace(nextPath())
    }
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <main class="shop-login">
    <section class="login-story">
      <RouterLink class="login-wordmark" to="/products">拾物 <span>SIX</span></RouterLink>
      <div class="story-copy"><p class="eyebrow">LESS, BUT BETTER.</p><h1>把喜欢的日常，<br>一件件拾起。</h1><p>认真选择，简单生活。<br>为每一个平常日，找到一点恰到好处。</p></div>
      <div class="still-life" aria-hidden="true"><div class="arch arch-one"></div><div class="arch arch-two"></div><div class="sun"></div><span>S / 06</span></div>
      <p class="story-footer">为日常而选 · THOUGHTFULLY SELECTED</p>
    </section>
    <section class="login-form-panel">
      <RouterLink to="/products" class="back-link">← 先逛一逛</RouterLink>
      <div class="login-form-inner">
        <p class="eyebrow">{{ registerMode ? 'CREATE YOUR ACCOUNT' : 'YOUR EVERYDAY COLLECTION' }}</p>
        <h2>{{ heading }}</h2><p class="form-intro">{{ registerMode ? '创建账号，收藏属于你的日常好物。' : '登录你的账号，继续发现日常好物。' }}</p>
        <el-alert v-if="error" :title="error" type="error" :closable="false" show-icon class="form-message" />
        <el-alert v-if="notice" :title="notice" type="success" :closable="false" show-icon class="form-message" />
        <el-alert v-if="route.query.expired" title="登录已过期，请重新登录后继续。" type="warning" :closable="false" show-icon class="form-message" />
        <el-form label-position="top" @submit.prevent="submit">
          <el-form-item label="用户名"><el-input v-model="credentials.username" name="username" autocomplete="username" placeholder="请输入用户名或手机号" size="large" maxlength="32" :disabled="busy" /></el-form-item>
          <el-form-item label="密码"><el-input v-model="credentials.password" name="password" :autocomplete="registerMode ? 'new-password' : 'current-password'" type="password" show-password :placeholder="registerMode ? '请输入密码（10–72 个 UTF-8 字节）' : '请输入登录密码'" size="large" :disabled="busy" /></el-form-item>
          <el-form-item v-if="registerMode" label="确认密码"><el-input v-model="confirmPassword" name="confirmPassword" autocomplete="new-password" type="password" show-password placeholder="请再次输入密码" size="large" :disabled="busy" /></el-form-item>
          <el-button type="primary" native-type="submit" size="large" :loading="busy" class="submit-button">{{ registerMode ? '创建账号' : '登录拾物' }} <span>→</span></el-button>
        </el-form>
        <p class="switch-mode">{{ registerMode ? '已经有账号了？' : '还没有账号？' }} <button type="button" :disabled="busy" @click="changeMode">{{ registerMode ? '去登录' : '创建新账号' }}</button></p>
        <div class="portal-divider"><span>管理你的商店</span><RouterLink to="/admin/login">管理员入口 ↗</RouterLink></div>
      </div>
      <p class="login-footer">拾物 SIX · 让日常，多一点喜欢</p>
    </section>
  </main>
</template>

<style scoped>
.shop-login{min-height:100vh;display:grid;grid-template-columns:1fr 1fr;background:#faf9f6;color:#23382f}.login-story{position:relative;overflow:hidden;min-height:760px;padding:48px 10%;background:#e6eadf}.login-wordmark{font-size:28px;font-weight:700;text-decoration:none;color:inherit;letter-spacing:4px}.login-wordmark span{font-size:15px;letter-spacing:3px;margin-left:10px}.story-copy{position:relative;z-index:1;margin-top:95px}.eyebrow{font-size:10px;letter-spacing:2.5px;font-weight:600}.story-copy h1{font-size:clamp(36px,3.4vw,55px);font-weight:500;line-height:1.5;letter-spacing:2px}.story-copy>p:last-child{font-size:14px;line-height:2;color:#5d7062}.still-life{height:285px;position:relative;margin-top:30px}.arch{position:absolute;bottom:0;border-radius:100px 100px 0 0}.arch-one{width:155px;height:220px;left:28%;background:#8a9b7b;transform:rotate(-9deg)}.arch-two{width:105px;height:160px;left:58%;background:#b9a58b;transform:rotate(9deg);border-radius:65px 65px 20px 20px}.sun{position:absolute;top:12px;right:6%;width:60px;height:60px;background:#c9b16e;border-radius:50%}.still-life span{position:absolute;left:4px;bottom:40px;font-size:12px;writing-mode:vertical-rl;letter-spacing:5px}.story-footer{font-size:10px;letter-spacing:2px;margin-top:25px;color:#667560}.login-form-panel{padding:48px 10%;display:flex;flex-direction:column}.back-link{font-size:13px;color:#647267;text-decoration:none}.login-form-inner{width:100%;max-width:380px;margin:auto}.login-form-inner h2{font-size:32px;font-weight:500;letter-spacing:1px;margin:18px 0 12px}.form-intro{font-size:13px;color:#858981;margin-bottom:36px}.form-message{margin-bottom:20px}.submit-button{width:100%;margin-top:12px;height:48px;justify-content:space-between}.switch-mode{font-size:13px;text-align:center;color:#7c837b;margin-top:25px}.switch-mode button{border:0;background:none;color:#284d3d;cursor:pointer;font:inherit;padding:5px}.portal-divider{margin-top:50px;padding-top:22px;border-top:1px solid #e4e6df;display:flex;justify-content:space-between;font-size:12px;color:#92968c}.portal-divider a{color:#5c7060;text-decoration:none}.login-footer{font-size:11px;letter-spacing:1px;color:#92968c;text-align:center;margin-top:40px}@media(max-width:800px){.shop-login{grid-template-columns:1fr}.login-story{display:none}.login-form-panel{padding:30px 7%;min-height:100vh;box-sizing:border-box}.login-form-inner{padding:50px 0}.login-form-inner h2{font-size:28px}}
</style>
