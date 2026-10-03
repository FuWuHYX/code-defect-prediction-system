<template>
  <div class="profile-page">
    <!-- ============ Hero 横幅 ============ -->
    <section class="hero-card" v-loading="loading">
      <div class="hero-inner">
        <div class="hero-user">
          <el-upload :show-file-list="false" :before-upload="beforeAvatarUpload" :http-request="handleUploadAvatar"
            accept=".jpg,.jpeg,.png,.webp" class="hero-upload">
            <div class="hero-avatar-wrap">
              <el-avatar :size="92" :src="previewAvatar" :style="{ background: identityAvatarColor }"
                class="hero-avatar">
                {{ avatarInitial(displayName) }}
              </el-avatar>
              <span v-if="uploadingAvatar" class="avatar-badge avatar-badge--loading">
                <el-icon class="is-loading">
                  <Loading />
                </el-icon>
              </span>
              <span v-else class="avatar-badge">
                <el-icon :size="15">
                  <Camera />
                </el-icon>
              </span>
            </div>
          </el-upload>

          <div class="hero-meta">
            <h2 class="hero-name" :title="displayName">{{ displayName }}</h2>
            <div class="hero-badges">
              <span class="semi-pill is-primary semi-pill--mono">
                <el-icon :size="12">
                  <User />
                </el-icon>
                {{ profile.username || '--' }}
              </span>
              <span class="semi-pill" :class="profile.role === 'ADMIN' ? 'is-danger' : 'is-primary'">
                <el-icon :size="12">
                  <Medal />
                </el-icon>
                {{ profile.role === 'ADMIN' ? '管理员' : '普通用户' }}
              </span>
              <span class="semi-pill" :class="profile.status === 1 ? 'is-success' : 'is-muted'">
                <i class="breath-dot" :class="profile.status === 1 ? 'is-on' : 'is-off'" />
                {{ profile.status === 1 ? '启用中' : '已禁用' }}
              </span>
            </div>
            <div class="hero-contact">
              <span class="hero-contact__item" :class="{ 'is-empty': !profile.email }">
                <el-icon :size="13">
                  <Message />
                </el-icon>
                {{ profile.email || '未绑定邮箱' }}
              </span>
              <span class="hero-contact__item" :class="{ 'is-empty': !profile.phone }">
                <el-icon :size="13">
                  <Cellphone />
                </el-icon>
                {{ profile.phone || '未绑定手机号' }}
              </span>
            </div>
            <div class="hero-contact">
              <span class="hero-contact__item">
                <el-icon :size="13">
                  <Clock />
                </el-icon>
                最近登录：{{ formatTime(profile.lastLoginTime) }}
              </span>
              <span class="hero-contact__item">
                <el-icon :size="13">
                  <Location />
                </el-icon>
                登录 IP：<span class="hero-sub__mono">{{ profile.lastLoginIp || '暂无记录' }}</span>
              </span>
            </div>
          </div>
        </div>

        <div class="hero-actions">
          <el-button v-if="userStore.isAdmin" class="svc-manage-btn" @click="serviceDialogVisible = true">
            <el-icon :size="14">
              <Lightning />
            </el-icon>
            服务管理
          </el-button>
          <el-button :loading="loading" @click="loadProfile">
            <el-icon v-if="!loading" :size="14">
              <Refresh />
            </el-icon>
            刷新资料
          </el-button>
        </div>
      </div>
    </section>

    <!-- ============ 账号概览 ============ -->
    <section class="block-card">
      <h3 class="section-title">账号概览</h3>
      <div class="overview-grid">
        <div v-for="item in overviewItems" :key="item.label" class="overview-item">
          <span class="overview-icon" :style="{ color: item.color, background: item.bg }">
            <el-icon :size="20">
              <component :is="item.icon" />
            </el-icon>
          </span>
          <div class="overview-text">
            <span v-if="item.count" class="overview-value">
              {{ loginCountDisplay }}<i class="overview-unit">次</i>
            </span>
            <span v-else class="overview-value" :title="item.value">{{ item.value }}</span>
            <span class="overview-label">{{ item.label }}</span>
          </div>
        </div>
      </div>
    </section>

    <!-- ============ 资料 + 账号信息 ============ -->
    <div class="content-grid">
      <section class="block-card">
        <h3 class="section-title">基本资料</h3>
        <el-form ref="profileFormRef" :model="profileForm" :rules="profileRules" label-width="84px"
          class="profile-edit__form">
          <el-form-item label="头像地址">
            <el-input v-model="profileForm.avatar" placeholder="外链 URL，粘贴后自动生效" clearable @blur="onAvatarUrlBlur">
              <template #prefix>
                <el-icon>
                  <Link />
                </el-icon>
              </template>
            </el-input>
          </el-form-item>
          <el-form-item label="昵称" prop="nickname">
            <el-input v-model="profileForm.nickname" maxlength="32" show-word-limit placeholder="展示在顶栏与个人横幅" />
          </el-form-item>
          <el-form-item label="邮箱" prop="email">
            <el-input v-model="profileForm.email" placeholder="user@example.com" clearable />
          </el-form-item>
          <el-form-item label="手机号" prop="phone">
            <el-input v-model="profileForm.phone" maxlength="11" placeholder="11 位中国大陆手机号" clearable />
          </el-form-item>
          <el-form-item label="性别" prop="gender">
            <el-radio-group v-model="profileForm.gender">
              <el-radio :value="0">未知</el-radio>
              <el-radio :value="1">男</el-radio>
              <el-radio :value="2">女</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item class="form-actions">
            <el-button type="primary" class="btn-shiny" :loading="savingProfile" @click="handleSaveProfile">
              保存修改
            </el-button>
          </el-form-item>
        </el-form>
      </section>

      <section class="block-card">
        <h3 class="section-title">账号信息</h3>
        <dl class="kv-list">
          <div class="kv-row">
            <dt>用户 ID</dt>
            <dd class="is-mono">{{ profile.id != null ? `#${profile.id}` : '--' }}</dd>
          </div>
          <div class="kv-row">
            <dt>登录账号</dt>
            <dd class="is-mono">{{ profile.username || '--' }}</dd>
          </div>
          <div class="kv-row">
            <dt>角色权限</dt>
            <dd>
              <span class="semi-pill" :class="profile.role === 'ADMIN' ? 'is-danger' : 'is-primary'">
                {{ profile.role === 'ADMIN' ? '管理员' : '普通用户' }}
              </span>
            </dd>
          </div>
          <div class="kv-row">
            <dt>账号状态</dt>
            <dd>
              <span class="semi-pill" :class="profile.status === 1 ? 'is-success' : 'is-muted'">
                <i class="breath-dot" :class="profile.status === 1 ? 'is-on' : 'is-off'" />
                {{ profile.status === 1 ? '启用中' : '已禁用' }}
              </span>
            </dd>
          </div>
          <div class="kv-row">
            <dt>注册时间</dt>
            <dd>{{ formatDateTime(profile.createTime) }}</dd>
          </div>
          <div class="kv-row">
            <dt>更新时间</dt>
            <dd>{{ formatDateTime(profile.updateTime) }}</dd>
          </div>
        </dl>
      </section>

      <!-- ============ 账号安全 ============ -->
      <section class="block-card">
        <h3 class="section-title">账号安全</h3>
        <el-form ref="passwordFormRef" :model="passwordForm" :rules="passwordRules" label-width="84px"
          class="security-form">
          <el-form-item label="当前密码" prop="oldPassword">
            <el-input v-model="passwordForm.oldPassword" type="password" show-password placeholder="请输入当前密码" />
          </el-form-item>
          <el-form-item label="新密码" prop="newPassword">
            <el-input v-model="passwordForm.newPassword" type="password" show-password
              placeholder="8~64 位，至少含字母/数字/符号中两类" @input="syncConfirmValidate" />
          </el-form-item>
          <div v-if="passwordForm.newPassword" class="pwd-strength">
            <div class="pwd-strength__bars">
              <i v-for="i in 3" :key="i" class="pwd-strength__bar"
                :class="passwordStrengthMeta.level >= i ? `is-${passwordStrengthMeta.key}` : ''" />
            </div>
            <span class="pwd-strength__label" :class="`is-${passwordStrengthMeta.key}`">
              {{ passwordStrengthMeta.text }}
            </span>
          </div>
          <el-form-item label="确认密码" prop="confirmPassword">
            <el-input v-model="passwordForm.confirmPassword" type="password" show-password placeholder="请再次输入新密码"
              @keyup.enter="handleChangePassword" />
          </el-form-item>
          <el-form-item class="form-actions">
            <el-button type="primary" class="btn-shiny" :loading="savingPassword" @click="handleChangePassword">
              修改密码
            </el-button>
          </el-form-item>
        </el-form>
      </section>

      <!-- ============ 登录信息 ============ -->
      <section class="block-card">
        <h3 class="section-title section-title--clock">
          <el-icon :size="16">
            <Clock />
          </el-icon>
          登录信息
        </h3>
        <dl class="kv-list">
          <div class="kv-row">
            <dt>最近登录时间</dt>
            <dd>{{ formatDateTime(profile.lastLoginTime) }}</dd>
          </div>
          <div class="kv-row">
            <dt>最近登录 IP</dt>
            <dd class="is-mono">{{ profile.lastLoginIp || '暂无记录' }}</dd>
          </div>
          <div class="kv-row">
            <dt>累计登录次数</dt>
            <dd>{{ profile.loginCount ?? 0 }} 次</dd>
          </div>
          <div class="kv-row">
            <dt>账号状态</dt>
            <dd>
              <span class="semi-pill" :class="profile.status === 1 ? 'is-success' : 'is-muted'">
                <i class="breath-dot" :class="profile.status === 1 ? 'is-on' : 'is-off'" />
                {{ profile.status === 1 ? '启用中' : '已禁用' }}
              </span>
            </dd>
          </div>
          <div class="kv-row">
            <dt>上次修改时间</dt>
            <dd>{{ formatDateTime(profile.updateTime) }}</dd>
          </div>
        </dl>
      </section>
    </div>

    <!-- ============ 危险操作：注销账号（软删除） ============ -->
    <section class="block-card danger-card">
      <div class="danger-card__info">
        <h3 class="danger-card__title">
          <el-icon :size="17">
            <WarningFilled />
          </el-icon>
          注销账号
        </h3>
        <p class="danger-card__desc">
          注销后账号将被停用且无法再次登录，历史数据会在数据库中保留（逻辑删除）；操作不可自行恢复，请谨慎操作。
        </p>
      </div>
      <el-tooltip v-if="userStore.isAdmin" content="系统管理员账号不可注销" placement="top">
        <span>
          <el-button type="danger" plain disabled>注销账号</el-button>
        </span>
      </el-tooltip>
      <el-button v-else type="danger" plain :loading="deactivating" @click="handleDeactivate">
        注销账号
      </el-button>
    </section>

    <!-- 服务启动中心（仅管理员） -->
    <ServiceLauncherDialog v-model="serviceDialogVisible" />
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Aim,
  Calendar,
  Camera,
  Cellphone,
  Clock,
  Document,
  Histogram,
  Lightning,
  Link,
  Loading,
  Location,
  Medal,
  Message,
  Refresh,
  User,
  WarningFilled
} from '@element-plus/icons-vue'
import { changePassword, deactivateAccount, getProfile, updateProfile, uploadAvatar } from '@/api/auth'
import ServiceLauncherDialog from '@/components/ServiceLauncherDialog.vue'
import { avatarColor, avatarInitial, checkPassword, isMobilePhone, passwordStrength } from '@/utils/dict'
import { useCountUp } from '@/composables/useCountUp'
import { useUserStore } from '@/stores/user'

const router = useRouter()
const userStore = useUserStore()

const loading = ref(false)
const savingProfile = ref(false)
const savingPassword = ref(false)

/* 服务启动中心弹窗（仅管理员入口可见） */
const serviceDialogVisible = ref(false)

const profile = ref({})

/* ---------------- 资料表单 ---------------- */
const profileFormRef = ref()
const profileForm = reactive({ nickname: '', email: '', phone: '', avatar: '', gender: 0 })
const uploadingAvatar = ref(false)
const profileRules = {
  email: [{ type: 'email', message: '邮箱格式不正确', trigger: 'blur' }],
  phone: [
    {
      validator: (rule, value, callback) => {
        if (!value) return callback() // 允许清空
        if (!isMobilePhone(value)) return callback(new Error('请输入正确的 11 位手机号（1 开头）'))
        callback()
      },
      trigger: 'blur'
    }
  ]
}

/* ---------------- 密码表单 ---------------- */
const passwordFormRef = ref()
const passwordForm = reactive({ oldPassword: '', newPassword: '', confirmPassword: '' })
const passwordRules = {
  oldPassword: [{ required: true, message: '请输入当前密码', trigger: 'blur' }],
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    {
      validator: (rule, value, callback) => {
        if (!value) return callback()
        const msg = checkPassword(value) // 8~64 位 + 至少两类字符 + 弱密码黑名单（与后端一致）
        if (msg) return callback(new Error(msg))
        callback()
      },
      trigger: 'blur'
    }
  ],
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (rule, value, callback) => {
        if (value !== passwordForm.newPassword) {
          return callback(new Error('两次输入的新密码不一致'))
        }
        callback()
      },
      trigger: ['blur', 'change']
    }
  ]
}

const displayName = computed(
  () => profile.value.nickname || profile.value.username || '未命名用户'
)

/** 无自定义头像时的文字头像底色：同一用户颜色固定 */
const identityAvatarColor = computed(() =>
  avatarColor(profile.value.id ?? profile.value.username ?? displayName.value)
)

/**
 * 头像即时预览：输入框/上传正在编辑的地址（trim 后非空）优先，尚未保存也能先看到效果；
 * 编辑框清空但未保存时仍回退显示已保存头像，不假装已删除。真正生效以「保存修改」为准。
 */
const previewAvatar = computed(() => {
  const editing = (profileForm.avatar || '').trim()
  return editing || profile.value.avatar || ''
})

/** 累计登录成功次数：CountUp 滚动（真实接口字段 loginCount） */
const { display: loginCountDisplay } = useCountUp(() => profile.value.loginCount ?? 0)

/** 账号概览：仅使用接口已返回字段，不伪造任何数据 */
const overviewItems = computed(() => {
  const p = profile.value
  return [
    {
      label: '账号 ID',
      value: p.id != null ? `#${p.id}` : '--',
      icon: Document,
      color: '#0E7AFA',
      bg: '#E8F3FF'
    },
    {
      label: '角色权限',
      value: p.role === 'ADMIN' ? '管理员' : '普通用户',
      icon: Medal,
      color: '#F53F3F',
      bg: '#FFECE8'
    },
    {
      label: '账号状态',
      value: p.status === 1 ? '启用中' : '已禁用',
      icon: Aim,
      color: '#00B42A',
      bg: '#E8FFEA'
    },
    {
      label: '注册时间',
      value: formatDateTime(p.createTime),
      icon: Calendar,
      color: '#7B3FF2',
      bg: '#F2EBFF'
    },
    {
      label: '累计登录',
      count: true,
      icon: Histogram,
      color: '#FF7D00',
      bg: '#FFF3E8'
    },
    {
      label: '最近登录',
      value: formatDateTime(p.lastLoginTime),
      icon: Clock,
      color: '#0064FA',
      bg: '#E8F3FF'
    }
  ]
})

/** 密码强度：弱（不满足基础规则）/ 中（长度≥8 且字母+数字）/ 强（≥12 位且大小写或符号） */
const passwordStrengthMeta = computed(() => {
  const pwd = passwordForm.newPassword || ''
  if (!pwd) return { level: 0, key: '', text: '' }
  const level = passwordStrength(pwd)
  if (level <= 1) return { level: 1, key: 'weak', text: '弱' }
  if (level === 2) return { level: 2, key: 'medium', text: '中' }
  return { level: 3, key: 'strong', text: '强' }
})

/** Hero 最近登录：未登录时给短句 */
function formatTime(t) {
  if (!t) return '暂未登录'
  return String(t).replace('T', ' ').slice(0, 19)
}

/** 键值列表与概览：空时间显示 -- */
function formatDateTime(t) {
  if (!t) return '--'
  return String(t).replace('T', ' ').slice(0, 19)
}

function applyProfileToForm(data) {
  profileForm.nickname = data.nickname || ''
  profileForm.email = data.email || ''
  profileForm.phone = data.phone || ''
  profileForm.avatar = data.avatar || ''
  profileForm.gender = data.gender ?? 0
}

async function loadProfile() {
  loading.value = true
  try {
    const res = await getProfile()
    if (res.code === 200 && res.data) {
      profile.value = res.data
      applyProfileToForm(res.data)
    }
  } finally {
    loading.value = false
  }
}

/* ---------------- 头像 URL ---------------- */

/** 外链地址失焦校验：仅提示不阻断；图片加载失败时头像自动回退为首字母 */
function onAvatarUrlBlur() {
  const url = (profileForm.avatar || '').trim()
  if (url && !/^https?:\/\//i.test(url)) {
    ElMessage.warning('头像地址需以 http:// 或 https:// 开头')
  }
}

/* ---------------- 头像上传 ---------------- */

/** 上传前置校验：格式 JPG/PNG/WebP、大小 ≤ 5MB；返回 false 中止上传 */
function beforeAvatarUpload(file) {
  const allowedTypes = ['image/jpeg', 'image/png', 'image/webp']
  if (!allowedTypes.includes(file.type)) {
    ElMessage.error('仅支持 JPG / PNG / WebP 格式的图片')
    return false
  }
  if (file.size > 5 * 1024 * 1024) {
    ElMessage.error('头像大小不能超过 5MB')
    return false
  }
  return true
}

/** 调 /api/users/avatar，成功后回填 URL（保存资料后生效） */
async function handleUploadAvatar({ file }) {
  uploadingAvatar.value = true
  try {
    const fd = new FormData()
    fd.append('file', file)
    const res = await uploadAvatar(fd)
    if (res.code === 200 && res.data?.url) {
      profileForm.avatar = res.data.url
      ElMessage.success('头像已上传，点击「保存修改」后生效')
    } else {
      ElMessage.error('头像上传失败，请重试')
    }
  } catch (e) {
    // 响应拦截器已统一提示错误原因，这里无需重复弹窗
  } finally {
    uploadingAvatar.value = false
  }
}

/* ---------------- 资料保存 ---------------- */
async function handleSaveProfile() {
  await profileFormRef.value.validate()
  savingProfile.value = true
  try {
    // 空串表示清空该字段（后端按「显式传入即更新」处理）；不能用 undefined（JSON 序列化会丢键，导致无法清空）
    const res = await updateProfile({
      nickname: profileForm.nickname,
      email: profileForm.email,
      phone: profileForm.phone,
      avatar: profileForm.avatar,
      gender: profileForm.gender
    })
    if (res.code === 200) {
      ElMessage.success('资料已更新')
      profile.value = res.data || profile.value
      // 同步顶栏显示昵称与头像
      userStore.setUserInfo({
        nickname: res.data?.nickname || '',
        avatar: res.data?.avatar || '',
        gender: res.data?.gender ?? 0
      })
    }
  } finally {
    savingProfile.value = false
  }
}

/* ---------------- 修改密码 ---------------- */

/** 新密码变化时，若已填写确认密码则联动重新校验一致性 */
function syncConfirmValidate() {
  if (passwordForm.confirmPassword) {
    passwordFormRef.value?.validateField('confirmPassword')
  }
}

async function handleChangePassword() {
  await passwordFormRef.value.validate()
  await ElMessageBox.confirm('修改密码后将退出登录，需要重新登录，是否继续？', '提示', {
    type: 'warning',
    confirmButtonText: '继续修改',
    cancelButtonText: '取消'
  })
  savingPassword.value = true
  try {
    const res = await changePassword({
      oldPassword: passwordForm.oldPassword,
      newPassword: passwordForm.newPassword
    })
    if (res.code === 200) {
      ElMessage.success('密码修改成功，请重新登录')
      userStore.logout()
      router.push('/login')
    }
  } finally {
    savingPassword.value = false
  }
}

onMounted(loadProfile)

/* ---------------- 注销账号（软删除） ---------------- */
const deactivating = ref(false)

async function handleDeactivate() {
  const { value } = await ElMessageBox.prompt(
    '注销后账号将被停用且无法再次登录，历史数据会保留但不可自行恢复。请输入「注销」二字以确认操作：',
    '注销账号',
    {
      type: 'error',
      confirmButtonText: '确认注销',
      cancelButtonText: '再想想',
      confirmButtonClass: 'el-button--danger',
      inputPlaceholder: '请输入：注销',
      inputValidator: (input) => (input || '').trim() === '注销' || '请准确输入「注销」二字'
    }
  )
  if (value.trim() !== '注销') return
  deactivating.value = true
  try {
    const res = await deactivateAccount()
    if (res.code === 200) {
      ElMessage.success('账号已注销')
      userStore.logout()
      router.push('/login')
    }
  } finally {
    deactivating.value = false
  }
}
</script>

<style scoped>
.profile-page {
  --semi-primary: #0064fa;
  --semi-border: #f2f3f5;
  --semi-text: #1d2129;
  --semi-text-secondary: #4e5969;

  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* ================= Hero 横幅 ================= */
.hero-card {
  background: #ffffff;
  border: 1px solid var(--semi-border);
  border-radius: 8px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.05);
}

.hero-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 20px 24px;
}

.hero-user {
  display: flex;
  align-items: center;
  gap: 20px;
  min-width: 0;
}

.hero-upload {
  flex-shrink: 0;
}

.hero-avatar-wrap {
  position: relative;
  width: 92px;
  height: 92px;
  border-radius: 50%;
  cursor: pointer;
}

.hero-avatar {
  border: 3px solid #ffffff;
  box-shadow: 0 2px 10px rgba(29, 33, 41, 0.12);
  color: #ffffff;
  font-size: 36px;
  font-weight: 500;
}

/* 头像右下相机角标 */
.avatar-badge {
  position: absolute;
  right: -2px;
  bottom: -2px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: #4e5969;
  color: #ffffff;
  border: 2px solid #ffffff;
  box-shadow: 0 2px 6px rgba(29, 33, 41, 0.2);
  pointer-events: none;
}

.avatar-badge--loading {
  background: var(--semi-primary);
}

.hero-meta {
  min-width: 0;
}

.hero-name {
  margin: 0 0 10px;
  font-size: 24px;
  font-weight: 600;
  color: var(--semi-text);
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hero-badges {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 10px;
}

/* Semi 胶囊标签 */
.semi-pill {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 24px;
  padding: 0 11px;
  font-size: 13px;
  border-radius: 999px;
  white-space: nowrap;
}

.semi-pill.is-primary {
  color: #0064fa;
  background: #e8f3ff;
}

.semi-pill.is-danger {
  color: #f53f3f;
  background: #ffece8;
}

.semi-pill.is-success {
  color: #00b42a;
  background: #e8ffea;
}

.semi-pill.is-muted {
  color: #4e5969;
  background: #f2f3f5;
}

.semi-pill--mono {
  font-family: 'JetBrains Mono', Consolas, 'Courier New', monospace;
  font-size: 11px;
}

/* 呼吸状态灯 */
.breath-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}

.breath-dot.is-on {
  background: #00b42a;
  animation: breath-pulse 2s ease-out infinite;
}

.breath-dot.is-off {
  background: #c9cdd4;
}

@keyframes breath-pulse {
  0% {
    box-shadow: 0 0 0 0 rgba(0, 180, 42, 0.45);
  }

  70% {
    box-shadow: 0 0 0 5px rgba(0, 180, 42, 0);
  }

  100% {
    box-shadow: 0 0 0 0 rgba(0, 180, 42, 0);
  }
}

.hero-contact {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 22px;
}

.hero-contact+.hero-contact {
  margin-top: 8px;
}

.hero-contact__item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 14px;
  color: #4e5969;
  white-space: nowrap;
}

.hero-contact__item .el-icon {
  color: #86909c;
}

.hero-contact__item.is-empty {
  color: #a9b0bd;
}

.hero-sub__mono {
  font-family: 'JetBrains Mono', Consolas, 'Courier New', monospace;
  font-size: 12.5px;
  color: #4e5969;
}

.hero-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

/* 服务管理按钮：品牌蓝描边主按钮（仅管理员可见） */
.svc-manage-btn {
  border-color: #94c2ff;
  border-radius: 8px;
  color: #0e6afa;
  background: #f0f6ff;
  font-weight: 500;
}

.svc-manage-btn:hover {
  border-color: #0e6afa;
  color: #0e6afa;
  background: #e4f0ff;
}

/* ================= 通用卡片 / 竖条标题 ================= */
.block-card {
  background: #ffffff;
  border: 1px solid var(--semi-border);
  border-radius: 8px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.05);
  padding: 24px 28px 26px;
  scroll-margin-top: 16px;
}

.section-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0 0 22px;
  font-size: 16px;
  font-weight: 600;
  color: var(--semi-text);
}

.section-title::before {
  content: '';
  width: 4px;
  height: 17px;
  border-radius: 2px;
  background: var(--semi-primary);
}

.section-title--clock {
  color: var(--semi-text);
}

.section-title--clock::before {
  display: none;
}

.section-title--clock .el-icon {
  color: var(--semi-primary);
}

/* ================= 危险操作：注销账号 ================= */
.danger-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 20px;
  border-color: #fdcdc5;
  background: #fff8f7;
}

.danger-card__info {
  min-width: 0;
}

.danger-card__title {
  display: flex;
  align-items: center;
  gap: 7px;
  margin: 0 0 8px;
  font-size: 16px;
  font-weight: 600;
  color: #f53f3f;
}

.danger-card__desc {
  margin: 0;
  font-size: 13.5px;
  line-height: 1.7;
  color: #86909c;
}

/* ================= 账号概览 ================= */
.overview-grid {
  display: flex;
  align-items: stretch;
}

.overview-item {
  flex: 1 1 0;
  min-width: 150px;
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 22px;
}

.overview-item:first-child {
  padding-left: 0;
}

.overview-item+.overview-item {
  border-left: 1px solid var(--semi-border);
}

.overview-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 44px;
  height: 44px;
  border-radius: 8px;
  flex-shrink: 0;
}

.overview-text {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.overview-value {
  font-size: 16px;
  font-weight: 600;
  color: var(--semi-text);
  line-height: 1.3;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.overview-unit {
  margin-left: 3px;
  font-style: normal;
  font-size: 13px;
  font-weight: 500;
  color: #86909c;
}

.overview-label {
  font-size: 13px;
  color: #86909c;
}

/* ================= 双列网格（同行卡片等高拉伸） ================= */
.content-grid {
  display: grid;
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr);
  gap: 16px;
  align-items: stretch;
}

.content-grid>.block-card {
  height: 100%;
  box-sizing: border-box;
}

/* ================= 基本资料 ================= */
.profile-edit__form {
  max-width: 620px;
  margin-left: auto;
  margin-right: auto;
}

.profile-edit__form :deep(.el-form-item) {
  margin-bottom: 22px;
}

.profile-edit__form :deep(.el-input__wrapper) {
  padding: 5px 14px;
}

.profile-edit__form :deep(.el-input__inner) {
  font-size: 14px;
  height: 34px;
}

.form-actions {
  margin-bottom: 0 !important;
  margin-top: 6px;
}

.form-actions :deep(.el-form-item__content) {
  justify-content: center;
}

/* ================= 键值列表 ================= */
.kv-list {
  margin: 0;
}

.kv-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  padding: 15px 0;
}

.kv-row:first-child {
  padding-top: 4px;
}

.kv-row+.kv-row {
  border-top: 1px solid #f5f6f8;
}

.kv-row dt {
  flex-shrink: 0;
  font-size: 13.5px;
  color: #86909c;
}

.kv-row dd {
  margin: 0;
  min-width: 0;
  font-size: 14.5px;
  color: var(--semi-text);
  text-align: right;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.kv-row dd.is-mono {
  font-family: 'JetBrains Mono', Consolas, 'Courier New', monospace;
  font-size: 14px;
}

/* ================= 账号安全 ================= */
.security-form {
  max-width: 560px;
  margin: 0 auto;
}

.security-form :deep(.el-form-item) {
  margin-bottom: 22px;
}

.security-form :deep(.el-input__wrapper) {
  padding: 5px 14px;
}

.security-form :deep(.el-input__inner) {
  font-size: 14px;
  height: 34px;
}

.pwd-strength {
  display: flex;
  align-items: center;
  gap: 10px;
  margin: -8px 0 18px 84px;
}

.pwd-strength__bars {
  display: flex;
  gap: 5px;
}

.pwd-strength__bar {
  display: block;
  width: 46px;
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

/* Shiny 扫光（仅核心按钮，极轻） */
.btn-shiny {
  position: relative;
  overflow: hidden;
  box-shadow: 0 4px 12px rgba(0, 100, 250, 0.2);
}

.btn-shiny:not(.is-disabled):not(.is-loading)::after {
  content: '';
  position: absolute;
  top: 0;
  left: -70%;
  width: 45%;
  height: 100%;
  background: linear-gradient(100deg, transparent, rgba(255, 255, 255, 0.45), transparent);
  transform: skewX(-20deg);
  animation: btn-shine 3.6s ease-in-out infinite;
  pointer-events: none;
}

@keyframes btn-shine {

  0%,
  55% {
    left: -70%;
  }

  100% {
    left: 135%;
  }
}

/* ================= 响应式 ================= */
@media (max-width: 1199px) {
  .content-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 767px) {
  .hero-inner {
    flex-direction: column;
    align-items: stretch;
    padding: 18px 16px;
  }

  .hero-user {
    flex-direction: column;
    align-items: center;
    text-align: center;
    gap: 12px;
  }

  .hero-meta {
    display: flex;
    flex-direction: column;
    align-items: center;
  }

  .hero-badges,
  .hero-contact {
    justify-content: center;
  }

  .hero-name {
    font-size: 19px;
  }

  .hero-actions {
    justify-content: center;
  }

  .danger-card {
    flex-direction: column;
    align-items: flex-start;
    gap: 14px;
  }

  .block-card {
    padding: 16px 14px 18px;
  }

  .overview-grid {
    flex-wrap: wrap;
    gap: 12px 0;
  }

  .overview-item {
    flex: 0 0 50%;
    min-width: 0;
    box-sizing: border-box;
  }

  .overview-item:nth-child(odd) {
    padding-left: 0;
  }

  .overview-item:nth-child(even) {
    border-left: 1px solid var(--semi-border);
  }

  .profile-edit__form {
    width: 100%;
    max-width: none;
  }

  .pwd-strength {
    margin-left: 0;
  }
}

@media (prefers-reduced-motion: reduce) {

  .breath-dot.is-on,
  .btn-shiny:not(.is-disabled):not(.is-loading)::after {
    animation: none;
    transition: none;
  }
}
</style>
