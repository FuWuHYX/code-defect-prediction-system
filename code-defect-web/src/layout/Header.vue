<template>
  <div class="header">
    <div class="header-left">
      <el-button text class="collapse-btn" @click="appStore.toggleSidebar()">
        <el-icon :size="18">
          <Expand v-if="collapsed" />
          <Fold v-else />
        </el-icon>
      </el-button>
      <span class="page-title">{{ currentTitle }}</span>
    </div>

    <div class="header-right">
      <!-- 高风险预警通知（数据来自 dashboard 最近高风险 Commit，静默轮询） -->
      <el-popover placement="bottom-end" :width="360" trigger="click" popper-class="notice-popper"
        @show="handlePanelShow">
        <template #reference>
          <el-tooltip content="高风险预警" placement="bottom">
            <el-badge :value="unreadCount" :max="99" :hidden="unreadCount === 0" class="notice-badge">
              <el-button text circle class="header-icon-btn">
                <el-icon :size="18">
                  <Bell />
                </el-icon>
              </el-button>
            </el-badge>
          </el-tooltip>
        </template>

        <div class="notice-panel">
          <div class="notice-panel__header">
            <div class="notice-panel__title">
              <span>风险预警</span>
              <el-tag v-if="unreadCount" size="small" type="danger" effect="light" round>{{ unreadCount }} 条未读</el-tag>
            </div>
            <el-button link type="primary" size="small" :disabled="unreadCount === 0"
              @click="markAllRead">全部已读</el-button>
          </div>

          <div v-loading="loadingNotices" class="notice-panel__body">
            <template v-if="notices.length">
              <div v-for="row in notices" :key="row.commitId" class="notice-item"
                :class="{ 'is-unread': !readIdSet.has(row.commitId) }" @click="openNotice(row)">
                <span class="notice-item__dot" />
                <div class="notice-item__main">
                  <p class="notice-item__title">
                    {{ firstLine(row.commitMessage) || row.shortHash || `Commit #${row.commitId}` }}
                  </p>
                  <p class="notice-item__meta">
                    <span class="notice-item__project">{{ row.projectName || '未知项目' }}</span>
                    <span class="notice-item__sep">·</span>
                    <span>{{ row.shortHash || '--' }}</span>
                    <span class="notice-item__sep">·</span>
                    <span>{{ fromNow(row.commitTime) }}</span>
                  </p>
                </div>
                <div class="notice-item__side">
                  <span class="notice-item__prob">{{ formatPercent(row.defectProbability) }}</span>
                  <el-icon class="notice-item__arrow">
                    <ArrowRight />
                  </el-icon>
                </div>
              </div>
            </template>
            <el-empty v-else-if="!loadingNotices" :image-size="64" description="暂无高风险预警" />
          </div>

          <div class="notice-panel__footer" @click="goDashboard">
            查看全部高风险 Commit
            <el-icon>
              <ArrowRight />
            </el-icon>
          </div>
        </div>
      </el-popover>

      <span class="header-divider" />

      <el-dropdown trigger="click">
        <div class="user-info">
          <el-avatar :size="32" :src="currentUserAvatar" :style="{ background: currentUserAvatarColor }"
            class="user-avatar">{{ avatarInitial(userStore.displayName) }}</el-avatar>
          <span class="user-name">{{ userStore.displayName }}</span>
          <el-icon class="user-arrow">
            <ArrowDown />
          </el-icon>
        </div>
        <template #dropdown>
          <el-dropdown-menu>
            <el-dropdown-item :icon="HomeFilled" @click="router.push('/dashboard')">
              系统首页
            </el-dropdown-item>
            <el-dropdown-item v-if="userStore.isAdmin" :icon="Tools" @click="launcherVisible = true">
              服务管理
            </el-dropdown-item>
            <el-dropdown-item :icon="UserFilled" @click="router.push('/profile')">
              个人中心
            </el-dropdown-item>
            <el-dropdown-item divided :icon="SwitchButton" @click="handleLogout">
              退出登录
            </el-dropdown-item>
          </el-dropdown-menu>
        </template>
      </el-dropdown>
    </div>

    <!-- 服务启动中心（仅管理员从下拉菜单进入） -->
    <ServiceLauncherDialog v-model="launcherVisible" />
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { storeToRefs } from 'pinia'
import { ElMessageBox } from 'element-plus'
import {
  ArrowDown,
  ArrowRight,
  Bell,
  Expand,
  Fold,
  HomeFilled,
  Lightning,
  SwitchButton, Tools,
  UserFilled
} from '@element-plus/icons-vue'
import { useAppStore } from '@/stores/app'
import { useUserStore } from '@/stores/user'
import { getHighRiskCommits } from '@/api/dashboard'
import ServiceLauncherDialog from '@/components/ServiceLauncherDialog.vue'
import { avatarColor, avatarInitial } from '@/utils/dict'

const route = useRoute()
const router = useRouter()
const appStore = useAppStore()
const userStore = useUserStore()
const { sidebarCollapsed: collapsed } = storeToRefs(appStore)

const currentTitle = computed(() => route.meta.title || '代码缺陷预测平台')

/* 服务启动中心弹窗（仅管理员下拉菜单入口） */
const launcherVisible = ref(false)

/* ---------------- 当前登录用户头像 ----------------
 * 已上传头像：直接显示图片；未设置 / 图片失效：el-avatar 自动回退到昵称首字，
 * 底色按用户稳定取色，保证顶栏头像始终代表当前登录用户本人。 */
const currentUserAvatar = computed(() => userStore.userInfo.avatar || '')
const currentUserAvatarColor = computed(() =>
  avatarColor(userStore.userInfo.id ?? userStore.userInfo.username ?? userStore.displayName)
)

/* ---------------- 高风险预警通知 ---------------- */

const NOTICE_LIMIT = 10
const POLL_INTERVAL = 90 * 1000
const MAX_STORED_IDS = 50

const notices = ref([])
const loadingNotices = ref(false)
const readIdSet = ref(new Set())
let pollTimer = null

// 已读状态按账号隔离存储；key 首次出现视为"老用户首登"，当前预警静默已读，只提醒后续新增
const readStorageKey = computed(
  () => `code_defect_notice_read_${userStore.userInfo.id || userStore.userInfo.username || 'anon'}`
)

const unreadCount = computed(
  () => notices.value.filter((n) => !readIdSet.value.has(n.commitId)).length
)

function loadReadIds() {
  try {
    const raw = JSON.parse(localStorage.getItem(readStorageKey.value) || '[]')
    return new Set(Array.isArray(raw) ? raw : [])
  } catch (e) {
    return new Set()
  }
}

function persistReadIds() {
  // 仅保留最近 MAX_STORED_IDS 个，避免 localStorage 无限增长
  const ids = [...readIdSet.value].slice(-MAX_STORED_IDS)
  localStorage.setItem(readStorageKey.value, JSON.stringify(ids))
}

async function loadNotices() {
  loadingNotices.value = true
  try {
    const res = await getHighRiskCommits(NOTICE_LIMIT, { silent: true })
    if (res.code === 200 && Array.isArray(res.data)) {
      notices.value = res.data
      // 首次进入：把现有预警视为已读，避免一登录就满屏未读红点
      const firstVisit = localStorage.getItem(readStorageKey.value) === null
      if (firstVisit) {
        res.data.forEach((n) => readIdSet.value.add(n.commitId))
        persistReadIds()
      }
    }
  } catch (e) {
    // 静默轮询失败不打扰用户，保留上次数据
  } finally {
    loadingNotices.value = false
  }
}

function handlePanelShow() {
  // 打开面板即清空未读红点
  if (unreadCount.value === 0) return
  notices.value.forEach((n) => readIdSet.value.add(n.commitId))
  persistReadIds()
}

function markAllRead() {
  notices.value.forEach((n) => readIdSet.value.add(n.commitId))
  persistReadIds()
}

function openNotice(row) {
  readIdSet.value.add(row.commitId)
  persistReadIds()
  router.push({ name: 'CommitDetail', params: { id: row.commitId } })
}

function goDashboard() {
  router.push('/dashboard')
}

function handleVisibilityChange() {
  if (document.visibilityState === 'visible') {
    loadNotices()
  }
}

function firstLine(msg) {
  if (!msg) return ''
  return String(msg).split('\n')[0]
}

function formatPercent(v) {
  if (v == null) return '--'
  return `${(Number(v) * 100).toFixed(1)}%`
}

function fromNow(t) {
  if (!t) return ''
  const date = new Date(String(t).replace(' ', 'T'))
  const diff = Date.now() - date.getTime()
  if (Number.isNaN(diff)) return String(t)
  const minute = Math.floor(diff / 60000)
  if (minute < 1) return '刚刚'
  if (minute < 60) return `${minute} 分钟前`
  const hour = Math.floor(minute / 60)
  if (hour < 24) return `${hour} 小时前`
  const day = Math.floor(hour / 24)
  if (day < 30) return `${day} 天前`
  return String(t).replace('T', ' ').slice(0, 10)
}

async function handleLogout() {
  await ElMessageBox.confirm('确定要退出登录吗？', '提示', {
    confirmButtonText: '确定',
    cancelButtonText: '取消',
    type: 'warning'
  })
  await userStore.logoutRemote()
  router.push('/login')
}

onMounted(() => {
  readIdSet.value = loadReadIds()
  loadNotices()
  pollTimer = window.setInterval(loadNotices, POLL_INTERVAL)
  document.addEventListener('visibilitychange', handleVisibilityChange)
})

onBeforeUnmount(() => {
  if (pollTimer) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
  document.removeEventListener('visibilitychange', handleVisibilityChange)
})
</script>

<style scoped>
.header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  width: 100%;
  height: 56px;
  padding: 0 20px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 8px;
}

.collapse-btn {
  padding: 6px;
}

.page-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--cd-text);
}

.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.header-icon-btn {
  width: 34px;
  height: 34px;
  color: var(--cd-text-secondary);
}

.header-icon-btn:hover {
  background: #f3f5f9;
  color: var(--cd-primary);
}

.header-divider {
  width: 1px;
  height: 18px;
  background: var(--cd-border);
}

.notice-badge {
  display: inline-flex;
}

.user-info {
  display: flex;
  align-items: center;
  gap: 8px;
  cursor: pointer;
  padding: 4px 8px 4px 4px;
  border-radius: 8px;
  outline: none;
}

.user-info:hover {
  background: #f3f5f9;
}

.user-avatar {
  border: 1px solid var(--cd-border);
  flex-shrink: 0;
  color: #ffffff;
  font-size: 15px;
  font-weight: 500;
}

.user-name {
  font-size: 14px;
  font-weight: 500;
  color: var(--cd-text);
  max-width: 140px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.user-arrow {
  font-size: 12px;
  color: var(--cd-text-secondary);
}
</style>

<!-- el-popover 内容传送至 body，scoped 不生效，使用独立全局样式块并以 popper-class 限定范围 -->
<style>
.notice-popper.el-popover.el-popper {
  padding: 0;
  border-radius: 10px;
  overflow: hidden;
  border-color: #e8ecf2;
  box-shadow: 0 8px 24px rgba(31, 45, 61, 0.12);
}

.notice-panel {
  width: 100%;
}

.notice-panel__header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 12px 14px;
  border-bottom: 1px solid #eef1f6;
}

.notice-panel__title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  color: #1f2d3d;
}

.notice-panel__body {
  max-height: 340px;
  overflow-y: auto;
  min-height: 120px;
}

.notice-item {
  position: relative;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 11px 14px 11px 22px;
  cursor: pointer;
  border-bottom: 1px solid #f3f5f9;
  transition: background-color 0.15s ease;
}

.notice-item:last-child {
  border-bottom: none;
}

.notice-item:hover {
  background: #f7f9fc;
}

.notice-item__dot {
  position: absolute;
  left: 11px;
  top: 50%;
  width: 6px;
  height: 6px;
  margin-top: -3px;
  border-radius: 50%;
  background: #c3ccda;
}

.notice-item.is-unread .notice-item__dot {
  background: #f56c6c;
}

.notice-item__main {
  flex: 1;
  min-width: 0;
}

.notice-item__title {
  margin: 0 0 4px;
  font-size: 13px;
  line-height: 1.4;
  color: #1f2d3d;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.notice-item__meta {
  margin: 0;
  display: flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: #8a97aa;
}

.notice-item__project {
  max-width: 110px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: #6b7a90;
}

.notice-item__sep {
  color: #c3ccda;
}

.notice-item__side {
  display: flex;
  flex-direction: column;
  align-items: flex-end;
  gap: 2px;
  flex-shrink: 0;
}

.notice-item__prob {
  font-size: 13px;
  font-weight: 600;
  color: #f56c6c;
  font-variant-numeric: tabular-nums;
}

.notice-item__arrow {
  font-size: 12px;
  color: #c3ccda;
}

.notice-item:hover .notice-item__arrow {
  color: #0064fa;
}

.notice-panel__footer {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 10px;
  font-size: 13px;
  color: #0064fa;
  cursor: pointer;
  border-top: 1px solid #eef1f6;
  background: #fafbfd;
}

.notice-panel__footer:hover {
  background: #f3f6fc;
}
</style>
