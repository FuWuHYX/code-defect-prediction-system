<template>
  <div class="login-page">
    <div class="login-card">
      <div class="login-brand">
        <div class="brand-mark">CD</div>
        <h1 class="brand-title">代码缺陷预测与可解释分析系统</h1>
        <p class="brand-desc">基于代码特征与大语言模型融合</p>
      </div>

      <!-- ============ 登录 ============ -->
      <transition name="form-fade" mode="out-in">
        <el-form v-if="mode === 'login'" key="login" ref="loginFormRef" :model="loginForm" :rules="loginRules"
          size="large" @keyup.enter="handleLogin">
          <el-form-item prop="account">
            <el-input v-model="loginForm.account" placeholder="用户名 / 手机号 / 邮箱" :prefix-icon="User" clearable />
          </el-form-item>
          <el-form-item prop="password">
            <el-input v-model="loginForm.password" type="password" placeholder="请输入密码" :prefix-icon="Lock" show-password
              clearable />
          </el-form-item>
          <el-form-item>
            <el-button type="primary" class="submit-btn" :loading="loading" @click="handleLogin">
              登 录
            </el-button>
          </el-form-item>

          <p class="switch-mode">
            还没有账号？
            <a href="javascript:void(0)" @click="switchMode('register')">立即注册</a>
          </p>
        </el-form>

        <!-- ============ 注册 ============ -->
        <el-form v-else key="register" ref="registerFormRef" :model="registerForm" :rules="registerRules" size="large"
          class="register-form" @keyup.enter="handleRegister">
          <el-form-item prop="username">
            <el-input v-model="registerForm.username" placeholder="用户名（5 位以上纯字母，不含数字与符号）" :prefix-icon="User"
              maxlength="50" clearable @input="usernameOk = false" />
          </el-form-item>
          <p v-if="usernameOk" class="field-hint is-ok">
            <el-icon>
              <CircleCheckFilled />
            </el-icon>
            用户名可用
          </p>

          <el-form-item prop="account">
            <el-input v-model="registerForm.account" :placeholder="accountDetectText || '邮箱 / 手机号（自动识别）'"
              :prefix-icon="Iphone" clearable />
          </el-form-item>
          <p v-if="accountDetectText" class="field-hint is-info">
            <el-icon>
              <InfoFilled />
            </el-icon>
            已识别为{{ accountDetectText }}
          </p>

          <el-form-item prop="password">
            <el-input v-model="registerForm.password" type="password" placeholder="密码：8~64 位，至少含字母/数字/符号中两类"
              :prefix-icon="Lock" show-password clearable />
          </el-form-item>
          <div v-if="registerForm.password" class="pwd-strength">
            <div class="pwd-strength__bars">
              <i v-for="i in 3" :key="i" class="pwd-strength__bar"
                :class="strength.level >= i ? `is-${strength.key}` : ''" />
            </div>
            <span class="pwd-strength__label" :class="strength.key ? `is-${strength.key}` : ''">
              {{ strength.text }}
            </span>
          </div>

          <el-form-item prop="confirmPassword">
            <el-input v-model="registerForm.confirmPassword" type="password" placeholder="请再次输入密码" :prefix-icon="Lock"
              show-password clearable />
          </el-form-item>

          <el-checkbox v-model="agreed" class="agreement-check" :disabled="!agreementRead">
            我已阅读并同意
            <a href="javascript:void(0)" @click.stop="openAgreement">《用户注册协议》</a>
          </el-checkbox>
          <p v-if="!agreementRead" class="agreement-tip">
            <el-icon>
              <InfoFilled />
            </el-icon>
            请先阅读协议并滑至底部确认
          </p>

          <el-form-item>
            <el-button type="primary" class="submit-btn" :disabled="!agreed" :loading="loading" @click="handleRegister">
              注 册
            </el-button>
          </el-form-item>

          <p class="switch-mode">
            已有账号？
            <a href="javascript:void(0)" @click="switchMode('login')">返回登录</a>
          </p>
        </el-form>
      </transition>

      <p class="login-tip">基于代码特征与大语言模型融合的缺陷预测平台</p>
    </div>

    <!-- ============ 注册协议（阅读至底部自动解锁勾选） ============ -->
    <el-dialog v-model="agreementVisible" title="用户注册协议" width="560px" class="agreement-dialog"
      :close-on-click-modal="false" append-to-body>
      <div ref="agreementBodyRef" class="agreement-body" @scroll="handleAgreementScroll">
        <h4>一、服务说明</h4>
        <p>本系统为代码缺陷预测与可解释分析平台，注册账号用于登录平台、创建分析项目、查看模型预测与解释结果。账号仅限本人使用，请勿将账号借予他人。</p>
        <h4>二、账号注册规范</h4>
        <p>1. 用户名需为 5 位以上纯字母（大小写均可），不得包含数字、特殊符号或冒充他人身份的内容；</p>
        <p>2. 请使用本人真实邮箱或中国大陆手机号注册，用于账号核验与必要通知；</p>
        <p>3. 密码长度为 8~64 位，且至少包含字母、数字、特殊符号中的两类，请勿使用与其他平台相同的弱密码。</p>
        <h4>三、用户行为规范</h4>
        <p>用户不得利用本平台从事任何违法违规活动，不得上传含恶意代码、病毒或侵犯第三方知识产权的内容，不得对平台进行逆向、攻击或干扰其他用户使用。</p>
        <h4>四、数据与隐私</h4>
        <p>平台会记录登录时间、登录 IP、浏览器与设备类型等日志信息，用于安全审计与异常登录排查。代码仓库接入信息及分析数据仅用于本平台内的分析展示，未经授权不向第三方披露。</p>
        <h4>五、账号管理</h4>
        <p>如发现账号存在异常登录或安全风险，平台有权暂时限制账号功能。用户可在个人中心修改资料与密码；账号被管理员禁用后，可联系管理员核实处理。</p>
        <h4>六、协议变更</h4>
        <p>平台可能根据业务发展修订本协议，修订后的协议自页面公布之日起生效。继续使用平台服务即视为接受修订后的协议。</p>
        <p class="agreement-end">—— 请向下滑动阅读至底部 ——</p>
      </div>
      <template #footer>
        <el-button @click="agreementVisible = false">暂不同意</el-button>
        <el-button type="primary" :disabled="!agreementRead" @click="confirmAgreement">
          {{ agreementRead ? '我已阅读并同意' : '请阅读至底部' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, nextTick } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import {
  User,
  Lock,
  Iphone,
  CircleCheckFilled,
  InfoFilled
} from '@element-plus/icons-vue'
import { useUserStore } from '@/stores/user'
import { register as registerApi, checkUsernameAvailable } from '@/api/auth'
import {
  checkPassword,
  isEmail,
  isMobilePhone,
  isRegisterUsername,
  passwordStrength
} from '@/utils/dict'

const router = useRouter()
const userStore = useUserStore()

const mode = ref('login') // login | register
const loading = ref(false)

/* ---------------- 登录 ---------------- */
const loginFormRef = ref()
const loginForm = reactive({ account: '', password: '' })
const loginRules = {
  account: [{ required: true, message: '请输入用户名、手机号或邮箱', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }]
}

async function handleLogin() {
  if (loading.value) return
  await loginFormRef.value.validate()
  loading.value = true
  try {
    // 后端按内容自动识别：用户名 / 手机号 / 邮箱
    const res = await userStore.login({
      account: loginForm.account.trim(),
      password: loginForm.password
    })
    if (res.code === 200 && res.data?.token) {
      ElMessage.success('登录成功')
      redirectAfterAuth()
    } else {
      ElMessage.error(res.message || '登录失败')
    }
  } catch (e) {
    // 业务错误已由响应拦截器统一提示
  } finally {
    loading.value = false
  }
}

/* ---------------- 注册 ---------------- */
const registerFormRef = ref()
const registerForm = reactive({
  username: '',
  account: '',
  password: '',
  confirmPassword: ''
})
const usernameOk = ref(false)

// 用户名：格式校验 + 调后端实时唯一性检测（网络异常时不阻塞用户）
const validateUsername = async (_rule, value, callback) => {
  const v = String(value || '').trim()
  usernameOk.value = false
  if (!v) return callback(new Error('请输入用户名'))
  if (!isRegisterUsername(v)) {
    return callback(new Error('用户名需为 5 位以上纯字母（大小写，不含数字与符号）'))
  }
  try {
    const res = await checkUsernameAvailable(v)
    if (res.code === 200) {
      if (res.data?.available) {
        usernameOk.value = true
        return callback()
      }
      return callback(new Error('用户名已被使用，请更换'))
    }
    return callback(new Error(res.message || '用户名检测失败，请稍后重试'))
  } catch (e) {
    // 拦截器已弹错；为避免网络抖动卡死注册，格式合法时放行（提交时后端仍会强校验）
    usernameOk.value = true
    return callback()
  }
}

// 邮箱 / 手机号同一输入框自动识别
const validateAccount = (_rule, value, callback) => {
  const v = String(value || '').trim()
  if (!v) return callback(new Error('请输入邮箱或手机号'))
  if (v.includes('@')) {
    return isEmail(v) ? callback() : callback(new Error('邮箱格式不正确'))
  }
  return isMobilePhone(v)
    ? callback()
    : callback(new Error('请输入正确的 11 位手机号（1 开头）'))
}

const validatePassword = (_rule, value, callback) => {
  const err = checkPassword(value)
  return err ? callback(new Error(err)) : callback()
}

const validateConfirm = (_rule, value, callback) => {
  if (!value) return callback(new Error('请再次输入密码'))
  return value === registerForm.password
    ? callback()
    : callback(new Error('两次输入的密码不一致'))
}

const registerRules = {
  username: [{ validator: validateUsername, trigger: 'blur' }],
  account: [{ validator: validateAccount, trigger: 'blur' }],
  password: [{ validator: validatePassword, trigger: 'blur' }],
  confirmPassword: [{ validator: validateConfirm, trigger: 'blur' }]
}

// 输入框右侧的识别提示：合法邮箱 / 手机号时展示
const accountDetectText = computed(() => {
  const v = registerForm.account?.trim()
  if (!v) return ''
  if (v.includes('@')) return isEmail(v) ? '邮箱' : ''
  return isMobilePhone(v) ? '手机号' : ''
})

// 强度条：{ level: 0~3, key, text }
const strength = computed(() => {
  const level = passwordStrength(registerForm.password)
  const map = {
    0: { level: 0, key: '', text: '' },
    1: { level: 1, key: 'weak', text: '弱' },
    2: { level: 2, key: 'medium', text: '中等' },
    3: { level: 3, key: 'strong', text: '强' }
  }
  return map[level]
})

/* ---------------- 注册协议：阅读至底部自动解锁勾选 ---------------- */
const agreed = ref(false)
const agreementRead = ref(false)
const agreementVisible = ref(false)
const agreementBodyRef = ref()

function openAgreement() {
  agreementVisible.value = true
  agreementRead.value = false
  nextTick(() => {
    const el = agreementBodyRef.value
    if (el) el.scrollTop = 0
  })
}

function handleAgreementScroll(e) {
  const el = e.target
  if (el.scrollTop + el.clientHeight >= el.scrollHeight - 6) {
    agreementRead.value = true
  }
}

function confirmAgreement() {
  if (!agreementRead.value) return
  agreed.value = true // 阅读确认后自动打对勾
  agreementVisible.value = false
}

async function handleRegister() {
  if (loading.value) return
  if (!agreed.value) {
    ElMessage.warning('请先阅读并同意《用户注册协议》')
    return
  }
  await registerFormRef.value.validate()
  loading.value = true
  try {
    // 注册成功直接返回 JWT，完成“注册即登录”
    const res = await registerApi({
      username: registerForm.username.trim(),
      account: registerForm.account.trim(),
      password: registerForm.password
    })
    if (res.code === 200 && res.data?.token) {
      userStore.setToken(res.data.token)
      await userStore.loadCurrentUser()
      ElMessage.success('注册成功，已自动登录')
      redirectAfterAuth()
    } else {
      ElMessage.error(res.message || '注册失败')
    }
  } catch (e) {
    // 业务错误已由响应拦截器统一提示
  } finally {
    loading.value = false
  }
}

/* ---------------- 公共 ---------------- */
function switchMode(target) {
  mode.value = target
  // 切换后清除上一模式残留的校验红框
  nextTick(() => {
    loginFormRef.value?.clearValidate()
    registerFormRef.value?.clearValidate()
  })
}

// 登录/注册成功后统一进入首页（不回跳 redirect，保证每次登录落点一致）
function redirectAfterAuth() {
  router.push('/dashboard')
}
</script>

<style scoped>
.login-page {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 100%;
  padding: 24px 0;
  background: linear-gradient(135deg, #0f1e3d 0%, #123a8f 45%, #0064fa 100%);
}

.login-card {
  width: 420px;
  max-width: calc(100vw - 32px);
  max-height: calc(100vh - 48px);
  padding: 36px 36px 28px;
  overflow-y: auto;
  background: #ffffff;
  border-radius: 14px;
  box-shadow: 0 20px 60px rgba(10, 25, 60, 0.3);
}

.login-brand {
  text-align: center;
  margin-bottom: 26px;
}

.brand-mark {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 52px;
  height: 52px;
  border-radius: 12px;
  background: linear-gradient(135deg, #0064fa, #4d93fc);
  color: #ffffff;
  font-size: 20px;
  font-weight: 700;
  margin-bottom: 14px;
}

.brand-title {
  margin: 0;
  font-size: 19px;
  font-weight: 700;
  color: var(--cd-text);
}

.brand-desc {
  margin: 8px 0 0;
  font-size: 13px;
  color: var(--cd-text-secondary);
}

.submit-btn {
  width: 100%;
}

.switch-mode {
  margin: 4px 0 0;
  text-align: center;
  font-size: 13px;
  color: #86909c;
}

.switch-mode a {
  color: #0064fa;
  text-decoration: none;
  font-weight: 500;
}

.switch-mode a:hover {
  text-decoration: underline;
}

.login-tip {
  margin: 18px 0 0;
  text-align: center;
  font-size: 12px;
  color: #9aa7ba;
}

/* 注册表单：字段提示 */
.register-form :deep(.el-form-item) {
  margin-bottom: 22px;
}

.field-hint {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: -12px 0 18px 2px;
  font-size: 12px;
}

.field-hint.is-ok {
  color: #00b42a;
}

.field-hint.is-info {
  color: #0064fa;
}

/* 密码强度条（与个人中心同口径） */
.pwd-strength {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: -10px 0 18px 2px;
}

.pwd-strength__bars {
  display: flex;
  gap: 5px;
}

.pwd-strength__bar {
  display: block;
  width: 52px;
  height: 4px;
  border-radius: 2px;
  background: #e5e6eb;
  transition: background-color 0.2s ease;
}

.pwd-strength__bar.is-weak {
  background: #f53f3f;
}

.pwd-strength__bar.is-medium {
  background: #ff7d00;
}

.pwd-strength__bar.is-strong {
  background: #00b42a;
}

.pwd-strength__label {
  font-size: 12px;
  color: #86909c;
}

.pwd-strength__label.is-weak {
  color: #f53f3f;
}

.pwd-strength__label.is-medium {
  color: #ff7d00;
}

.pwd-strength__label.is-strong {
  color: #00b42a;
}

/* 协议勾选 */
.agreement-check {
  margin: -2px 0 6px;
  font-size: 13px;
  color: #4e5969;
}

.agreement-check a {
  color: #0064fa;
  text-decoration: none;
}

.agreement-check a:hover {
  text-decoration: underline;
}

.agreement-tip {
  display: flex;
  align-items: center;
  gap: 4px;
  margin: 0 0 14px 2px;
  font-size: 12px;
  color: #ff7d00;
}

/* 协议弹窗正文 */
.agreement-body {
  max-height: 46vh;
  padding: 4px 12px 4px 2px;
  overflow-y: auto;
  font-size: 13px;
  line-height: 1.8;
  color: #4e5969;
}

.agreement-body h4 {
  margin: 14px 0 6px;
  font-size: 13.5px;
  color: #1d2129;
}

.agreement-body h4:first-child {
  margin-top: 0;
}

.agreement-body p {
  margin: 0 0 6px;
}

.agreement-end {
  text-align: center;
  color: #a9aeb8;
  font-size: 12px;
  padding: 8px 0;
}

/* 登录/注册切换淡入淡出 */
.form-fade-enter-active,
.form-fade-leave-active {
  transition: opacity 0.18s ease, transform 0.18s ease;
}

.form-fade-enter-from {
  opacity: 0;
  transform: translateY(8px);
}

.form-fade-leave-to {
  opacity: 0;
  transform: translateY(-8px);
}

@media (max-width: 480px) {
  .login-card {
    padding: 28px 20px 22px;
  }

  .pwd-strength__bar {
    width: 40px;
  }
}
</style>
