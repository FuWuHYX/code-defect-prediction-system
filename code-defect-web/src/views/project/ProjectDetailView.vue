<template>
  <div class="page-container" v-loading="loading">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">项目基本信息</span>
        <div>
          <el-button
            v-if="userStore.isAdmin"
            type="success"
            :icon="Refresh"
            :loading="syncing"
            @click="handleSyncRepo"
          >同步仓库</el-button>
          <el-tooltip
            :content="detail.syncStatus === 'SUCCESS' ? '读取本地仓库 Commit 历史并入库' : '请先成功同步仓库后再解析 Commit'"
            placement="top"
          >
            <span>
              <el-button
                type="info"
                :icon="Tickets"
                :loading="parsing"
                :disabled="syncing || detail.syncStatus !== 'SUCCESS'"
                @click="handleParseCommits"
              >解析Commit</el-button>
            </span>
          </el-tooltip>
          <el-button
            type="warning"
            :icon="VideoPlay"
            :disabled="syncing || parsing"
            @click="handleStartAnalysis"
          >开始分析</el-button>
          <el-button v-if="userStore.isAdmin" type="primary" :icon="Edit" :disabled="syncing || parsing" @click="goEdit">编辑项目</el-button>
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
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { Back, Edit, Refresh, Tickets, VideoPlay } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { getProjectDetail, syncProjectRepository } from '@/api/project'
import { parseProjectCommits } from '@/api/commit'
import { useUserStore } from '@/stores/user'
import { projectStatusMeta, syncStatusMeta, providerLabel } from '@/utils/dict'

const route = useRoute()
const router = useRouter()
const userStore = useUserStore()

const loading = ref(false)
const syncing = ref(false)
const parsing = ref(false)
const detail = reactive({})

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

/** 预留：缺陷分析将在下一阶段实现 */
function handleStartAnalysis() {
  ElMessage.info('开始分析功能将在下一阶段实现')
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
  try {
    const res = await getProjectDetail(route.params.id)
    Object.assign(detail, res.data)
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
</script>
