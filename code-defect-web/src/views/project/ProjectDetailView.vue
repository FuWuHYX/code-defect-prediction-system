<template>
  <div class="page-container" v-loading="loading">
    <!-- 越权访问他人项目（403）/ 项目不存在（404）的兜底结果页 -->
    <AccessResult v-if="accessError" :type="accessError" />
    <template v-else>
      <div class="page-card">
        <div class="page-card-header">
          <span class="page-card-title">项目基本信息</span>
          <div>
            <el-button type="success" :icon="Refresh" :loading="syncing" @click="handleSyncRepo">同步仓库</el-button>
            <el-tooltip :content="detail.syncStatus === 'SUCCESS' ? '读取本地仓库 Commit 历史并入库' : '请先成功同步仓库后再解析 Commit'"
              placement="top">
              <span>
                <el-button type="info" :icon="Tickets" :loading="parsing"
                  :disabled="syncing || detail.syncStatus !== 'SUCCESS'"
                  @click="handleParseCommits">解析Commit</el-button>
              </span>
            </el-tooltip>
            <el-tooltip :content="detail.syncStatus === 'SUCCESS' ? '同步仓库 → 增量解析新 Commit → 自动补预测' : '请先成功同步仓库后再执行自动扫描'"
              placement="top">
              <span>
                <el-button type="danger" :icon="Aim" :loading="scanning"
                  :disabled="syncing || parsing || detail.syncStatus !== 'SUCCESS'"
                  @click="handleAutoScan">增量扫描</el-button>
              </span>
            </el-tooltip>
            <el-button type="primary" :icon="Edit" :disabled="syncing || parsing" @click="goEdit">编辑项目</el-button>
            <el-button :icon="Back" :disabled="syncing || parsing" @click="goBack">返回列表</el-button>
          </div>
        </div>

        <el-descriptions :column="3" border>
          <el-descriptions-item label="项目ID">{{ detail.id ?? '--' }}</el-descriptions-item>
          <el-descriptions-item label="项目名称">{{ detail.projectName || '--' }}</el-descriptions-item>
          <el-descriptions-item label="项目标识">{{ detail.projectKey || '--' }}</el-descriptions-item>
          <el-descriptions-item label="开发语言">{{ detail.language || '--' }}</el-descriptions-item>
          <el-descriptions-item label="仓库平台">{{ providerLabel(detail.repositoryProvider) }}</el-descriptions-item>
          <el-descriptions-item label="默认分支">{{ detail.defaultBranch || '--' }}</el-descriptions-item>
          <el-descriptions-item label="仓库地址" :span="3">
            <el-link :href="detail.repositoryUrl" target="_blank" type="primary">
              {{ detail.repositoryUrl || '--' }}
            </el-link>
          </el-descriptions-item>
          <el-descriptions-item label="本地仓库路径" :span="3">{{ detail.localPath || '--' }}</el-descriptions-item>
          <el-descriptions-item label="同步状态">
            <el-tag :type="syncStatusMeta(detail.syncStatus).type" size="small" effect="light">
              {{ syncStatusMeta(detail.syncStatus).label }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="项目状态">
            <el-tag :type="projectStatusMeta(detail.status).type" size="small" effect="dark">
              {{ projectStatusMeta(detail.status).label }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="最近同步时间">{{ detail.lastSyncTime || '--' }}</el-descriptions-item>
          <el-descriptions-item label="项目描述" :span="3">{{ detail.description || '--' }}</el-descriptions-item>
          <el-descriptions-item label="最近Commit">{{ detail.lastSyncHash || '--' }}</el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ detail.createTime || '--' }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ detail.updateTime || '--' }}</el-descriptions-item>
        </el-descriptions>
      </div>

      <!-- SZZ 缺陷标注四步流程（运行 → 审核 → 写入 → 总览）：仅 ADMIN 可见，接口同样仅 ADMIN -->
      <SzzLabelPanel v-if="userStore.isAdmin && detail.id" :project-id="Number(detail.id)" />

      <!-- 自动扫描进度弹窗：SSE 实时推送，断开自动降级 3s 轮询 -->
      <el-dialog v-model="scanDialogVisible" title="增量自动扫描" width="560px" :close-on-click-modal="false"
        @closed="handleScanDialogClosed">
        <div class="scan-body">
          <div class="scan-head">
            <el-tag :type="scanStatusType" size="small" effect="dark">{{ scanStatusLabel }}</el-tag>
            <el-tag v-if="scanState.polling" type="warning" size="small" effect="plain">实时连接断开，已切换轮询</el-tag>
            <span class="scan-stage">当前阶段：{{ stageLabel(scanState.stage) }}</span>
          </div>

          <el-progress :percentage="scanState.progress || 0" :status="scanProgressStatus" :stroke-width="18"
            text-inside />

          <div class="scan-counts">
            <span class="scan-count-item">待预测：<b>{{ scanState.total ?? 0 }}</b></span>
            <span class="scan-count-item">已处理：<b>{{ scanState.processed ?? 0 }}</b></span>
            <span class="scan-count-item success">成功：<b>{{ scanState.success ?? 0 }}</b></span>
            <span class="scan-count-item danger">失败：<b>{{ scanState.failed ?? 0 }}</b></span>
          </div>

          <el-alert v-if="scanState.status === 'FAILED' && scanState.errorMessage" type="error" :closable="false"
            show-icon title="扫描失败" :description="scanState.errorMessage" class="scan-alert" />
          <el-alert v-if="scanState.status === 'SUCCESS'" type="success" :closable="false" show-icon
            :title="`扫描完成：成功预测 ${scanState.success ?? 0} 条，失败 ${scanState.failed ?? 0} 条`" class="scan-alert" />
        </div>
        <template #footer>
          <el-button @click="scanDialogVisible = false">
            {{ scanRunning ? '后台运行' : '关闭' }}
          </el-button>
        </template>
      </el-dialog>
    </template>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Aim, Back, Edit, Refresh, Tickets } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import AccessResult from '@/components/AccessResult.vue'
import SzzLabelPanel from './SzzLabelPanel.vue'
import { getProjectDetail, syncProjectRepository } from '@/api/project'
import { parseProjectCommits } from '@/api/commit'
import { triggerProjectScan } from '@/api/scan'
import { subscribeTaskProgress } from '@/utils/sse'
import { projectStatusMeta, syncStatusMeta, providerLabel } from '@/utils/dict'
import { useUserStore } from '@/stores/user'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()

const loading = ref(false)
const syncing = ref(false)
const parsing = ref(false)
const scanning = ref(false)
const detail = reactive({})
// 按 ID 加载失败的兜底态：'' 正常 | 'forbidden' 403 无权限 | 'notFound' 404 不存在
const accessError = ref('')

const scanDialogVisible = ref(false)
const scanState = reactive({
  taskId: null,
  status: 'RUNNING',
  stage: '',
  progress: 0,
  total: 0,
  processed: 0,
  success: 0,
  failed: 0,
  errorMessage: '',
  polling: false
})
let scanSubscription = null

const scanRunning = computed(() => scanState.status === 'RUNNING' || scanState.status === 'PENDING')

const scanStatusType = computed(() => {
  if (scanState.status === 'SUCCESS') return 'success'
  if (scanState.status === 'FAILED') return 'danger'
  return 'warning'
})

const scanStatusLabel = computed(() => {
  const map = { PENDING: '等待中', RUNNING: '执行中', SUCCESS: '已完成', FAILED: '失败', CANCELED: '已取消' }
  return map[scanState.status] || scanState.status || '执行中'
})

const scanProgressStatus = computed(() => {
  if (scanState.status === 'SUCCESS') return 'success'
  if (scanState.status === 'FAILED') return 'exception'
  return undefined
})

function stageLabel(stage) {
  const map = {
    GIT_SYNC: '同步 Git 仓库',
    COMMIT_PARSE: '增量解析 Commit',
    FEATURE_EXTRACT: '提取代码特征',
    COMMIT_PREDICT: '逐条缺陷预测',
    DONE: '扫描完成'
  }
  return map[stage] || stage || '准备中'
}

function applyScanSnapshot(snapshot) {
  scanState.status = snapshot.taskStatus
  scanState.stage = snapshot.currentStage
  scanState.progress = snapshot.progress
  scanState.total = snapshot.totalCommits
  scanState.processed = snapshot.processedCommits
  scanState.success = snapshot.successCommits
  scanState.failed = snapshot.failedCommits
  scanState.errorMessage = snapshot.errorMessage || ''
}

/**
 * 增量自动扫描：触发后立即返回 AUTO_SCAN 任务，弹窗内通过 SSE 跟踪进度。
 */
async function handleAutoScan() {
  if (scanning.value) return
  scanning.value = true
  try {
    const res = await triggerProjectScan(route.params.id)
    const taskId = res.data?.taskId
    if (!taskId) {
      ElMessage.error('扫描任务创建失败')
      return
    }
    openScanDialog(taskId)
  } catch (e) {
    // 409 重复触发 / 400 未同步等错误由请求拦截器统一提示
  } finally {
    scanning.value = false
  }
}

function openScanDialog(taskId) {
  scanState.taskId = taskId
  scanState.status = 'RUNNING'
  scanState.stage = 'GIT_SYNC'
  scanState.progress = 0
  scanState.total = 0
  scanState.processed = 0
  scanState.success = 0
  scanState.failed = 0
  scanState.errorMessage = ''
  scanState.polling = false
  scanDialogVisible.value = true

  if (scanSubscription) {
    scanSubscription.close()
  }
  scanSubscription = subscribeTaskProgress(taskId, {
    onSnapshot: applyScanSnapshot,
    onProgress: applyScanSnapshot,
    onTerminal: (snapshot) => {
      applyScanSnapshot(snapshot)
      if (snapshot.taskStatus === 'SUCCESS') {
        ElMessage.success('增量扫描已完成')
      }
    },
    onPollingFallback: () => {
      scanState.polling = true
    }
  })
}

/** 弹窗关闭（含后台运行）：仅取消订阅，后台任务继续执行 */
function handleScanDialogClosed() {
  if (scanSubscription) {
    scanSubscription.close()
    scanSubscription = null
  }
}

/**
 * 同步 Git 仓库：后端联动 FastAPI Engine 执行 Clone / Pull。
 * - 同步中按钮 Loading，其余操作按钮禁用，防止重复点击
 * - 成功：提示操作类型并刷新详情（本地路径 / HEAD / 同步时间 / 状态）
 * - 失败：响应拦截器统一弹出后端错误信息，这里仍刷新详情展示 FAILED 标签
 */
async function handleSyncRepo() {
  if (syncing.value) return
  syncing.value = true
  try {
    const res = await syncProjectRepository(route.params.id)
    const operation = res.data?.operation
    ElMessage.success(`仓库同步成功（${operation === 'PULL' ? 'Pull 更新' : 'Clone 克隆'}）`)
    await loadDetail()
  } catch (e) {
    // 错误提示由 request 拦截器统一展示；刷新详情以呈现 FAILED 同步状态
    await loadDetail()
  } finally {
    syncing.value = false
  }
}

/**
 * 解析 Commit：后端调 Engine 读取历史并写入 commit_info（幂等）。
 * 解析中按钮 Loading、其他按钮禁用；完成后跳转该项目的 Commit 列表。
 */
async function handleParseCommits() {
  if (parsing.value) return
  parsing.value = true
  try {
    const res = await parseProjectCommits(route.params.id)
    const { total, inserted, skipped } = res.data || {}
    ElMessage.success(`Commit 解析完成：共 ${total} 条，新增 ${inserted} 条，跳过 ${skipped} 条`)
    router.push(`/projects/${route.params.id}/commits`)
  } catch (e) {
    // 错误提示由 request 拦截器统一展示（如未同步仓库的业务错误）
  } finally {
    parsing.value = false
  }
}

async function loadDetail() {
  loading.value = true
  accessError.value = ''
  try {
    // silent：403/404 由本页渲染结果页，不弹全局 toast；其余错误自行提示
    const res = await getProjectDetail(route.params.id, { silent: true })
    Object.assign(detail, res.data)
  } catch (e) {
    const status = e?.response?.status
    if (status === 403) {
      accessError.value = 'forbidden'
    } else if (status === 404) {
      accessError.value = 'notFound'
    } else {
      ElMessage.error(e?.response?.data?.message || '项目详情加载失败')
    }
  } finally {
    loading.value = false
  }
}

function goEdit() {
  router.push(`/projects/${route.params.id}/edit`)
}

function goBack() {
  router.push('/projects')
}

onMounted(loadDetail)

onUnmounted(() => {
  if (scanSubscription) {
    scanSubscription.close()
    scanSubscription = null
  }
})
</script>

<style scoped>
.scan-body {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.scan-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.scan-stage {
  margin-left: auto;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.scan-counts {
  display: flex;
  gap: 18px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.scan-count-item b {
  margin-left: 4px;
  font-size: 15px;
  color: var(--el-text-color-primary);
}

.scan-count-item.success b {
  color: var(--el-color-success);
}

.scan-count-item.danger b {
  color: var(--el-color-danger);
}

.scan-alert {
  margin-top: 2px;
}
</style>
