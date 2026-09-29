<template>
  <div class="page-container">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">项目列表</span>
        <div>
          <el-button
            v-if="userStore.isAdmin"
            type="danger"
            plain
            :icon="RefreshRight"
            :loading="batchScanning"
            class="batch-scan-btn"
            @click="handleRunScanAll"
          >扫描全部项目</el-button>
          <el-button type="primary" :icon="Plus" @click="goCreate">新增项目</el-button>
        </div>
      </div>

      <!-- 搜索筛选区 -->
      <el-form :inline="true" class="filter-form" @submit.prevent>
        <el-form-item label="项目名称">
          <el-input
            v-model="query.keyword"
            placeholder="项目名称 / 标识"
            :prefix-icon="Search"
            clearable
            class="filter-input"
            @keyup.enter="handleSearch"
            @clear="handleSearch"
          />
        </el-form-item>
        <el-form-item label="项目状态">
          <el-select
            v-model="query.status"
            placeholder="全部状态"
            clearable
            class="filter-select"
            @change="handleSearch"
          >
            <el-option
              v-for="item in PROJECT_STATUS_OPTIONS"
              :key="item.value"
              :label="item.label"
              :value="item.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="开发语言">
          <el-select
            v-model="query.language"
            placeholder="全部语言"
            clearable
            class="filter-select"
            @change="handleSearch"
          >
            <el-option v-for="lang in LANGUAGE_OPTIONS" :key="lang" :label="lang" :value="lang" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
          <el-button :icon="Refresh" @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>

      <!-- 窄屏滑动提示：操作列固定在右侧，其余列可横向滑动 -->
      <div v-if="isNarrow" class="table-scroll-hint">
        <el-icon><DArrowRight /></el-icon>
        表格列较多，可左右滑动查看完整信息
      </div>

      <!-- 数据表格：≤1200px 隐藏 Git 仓库/创建时间，≤900px 再隐藏标识/平台/分支 -->
      <el-table v-loading="loading" :data="tableData" border stripe class="project-table">
        <el-table-column prop="id" label="ID" :width="isNarrow ? 56 : 70" align="center" sortable />
        <el-table-column prop="projectName" label="项目名称" min-width="170" show-overflow-tooltip sortable />
        <el-table-column v-if="!isNarrow" prop="projectKey" label="项目标识" min-width="150" show-overflow-tooltip sortable />
        <el-table-column prop="language" label="开发语言" :width="isNarrow ? 80 : 100" align="center" sortable>
          <template #default="{ row }">{{ row.language || '--' }}</template>
        </el-table-column>
        <el-table-column v-if="!isNarrow" label="仓库平台" width="100" align="center">
          <template #default="{ row }">{{ providerLabel(row.repositoryProvider) }}</template>
        </el-table-column>
        <el-table-column v-if="!isCompact" prop="repositoryUrl" label="Git仓库" min-width="220" show-overflow-tooltip />
        <el-table-column v-if="!isNarrow" prop="defaultBranch" label="默认分支" width="100" align="center" />
        <el-table-column label="同步状态" width="105" align="center">
          <template #default="{ row }">
            <el-tag :type="syncStatusMeta(row.syncStatus).type" size="small" effect="light">
              {{ syncStatusMeta(row.syncStatus).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="项目状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="projectStatusMeta(row.status).type" size="small" effect="dark">
              {{ projectStatusMeta(row.status).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column v-if="!isCompact" prop="createTime" label="创建时间" width="170" align="center" sortable />
        <el-table-column label="操作" :width="isNarrow ? 168 : 190" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="goDetail(row.id)">查看</el-button>
            <!-- 编辑/删除：列表数据已按归属过滤（USER 仅自己的项目），后端再做归属校验兜底 -->
            <el-button type="primary" link size="small" @click="goEdit(row.id)">编辑</el-button>
            <el-button type="danger" link size="small" @click="handleDelete(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- 分页：窄屏收敛为精简翻页，避免页码/跳页挤压溢出 -->
      <div class="pagination-bar">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          :layout="paginationLayout"
          background
          @size-change="handleSizeChange"
          @current-change="loadList"
        />
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { DArrowRight, Plus, Refresh, RefreshRight, Search } from '@element-plus/icons-vue'
import { getProjectList, deleteProject } from '@/api/project'
import { runScanAll } from '@/api/scan'
import { useUserStore } from '@/stores/user'
import {
  PROJECT_STATUS_OPTIONS,
  LANGUAGE_OPTIONS,
  projectStatusMeta,
  syncStatusMeta,
  providerLabel
} from '@/utils/dict'

const router = useRouter()
const userStore = useUserStore()

/* ---------------- 窄屏响应式：收敛次要列，减轻横向滚动 ---------------- */
const isCompact = ref(false) // ≤1200px：隐藏 Git 仓库、创建时间
const isNarrow = ref(false)  // ≤900px：再隐藏标识/平台/分支，提示可滑动
let mqCompact = null
let mqNarrow = null

const paginationLayout = computed(() => {
  if (isNarrow.value) return 'prev, pager, next'
  if (isCompact.value) return 'total, prev, pager, next'
  return 'total, sizes, prev, pager, next, jumper'
})

function bindMedia() {
  mqCompact = window.matchMedia('(max-width: 1200px)')
  mqNarrow = window.matchMedia('(max-width: 900px)')
  isCompact.value = mqCompact.matches
  isNarrow.value = mqNarrow.matches
  mqCompact.addEventListener('change', onCompactChange)
  mqNarrow.addEventListener('change', onNarrowChange)
}

function onCompactChange(e) {
  isCompact.value = e.matches
}

function onNarrowChange(e) {
  isNarrow.value = e.matches
}

const loading = ref(false)
const batchScanning = ref(false)
const tableData = ref([])
const total = ref(0)

const query = reactive({
  page: 1,
  size: 10,
  keyword: '',
  status: '',
  language: ''
})

// 请求序号守卫：快速切换分页/筛选时，旧响应后到不得覆盖新数据或提前关闭 loading
let loadSeq = 0

function handleSizeChange() {
  // 改变 pageSize 后原页码可能越界（pageCount 收缩），回到第 1 页再加载
  query.page = 1
  loadList()
}

async function loadList() {
  const seq = ++loadSeq
  loading.value = true
  try {
    const res = await getProjectList({
      page: query.page,
      size: query.size,
      keyword: query.keyword || undefined,
      status: query.status || undefined,
      language: query.language || undefined
    })
    if (seq !== loadSeq) return
    tableData.value = res.data.records || []
    total.value = res.data.total || 0
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function handleSearch() {
  query.page = 1
  loadList()
}

function handleReset() {
  query.keyword = ''
  query.status = ''
  query.language = ''
  query.page = 1
  loadList()
}

function goCreate() {
  router.push('/projects/create')
}

/**
 * 全量自动扫描（ADMIN）：对全部已同步项目异步执行
 * 同步→增量解析→提特征→补预测；提交后由后端逐项目执行，进度可在项目详情查看。
 */
async function handleRunScanAll() {
  await ElMessageBox.confirm(
    '将对全部已同步仓库的项目在后台执行「同步仓库 → 增量解析 Commit → 提取特征 → 补预测」，是否继续？',
    '全量自动扫描',
    {
      confirmButtonText: '开始扫描',
      cancelButtonText: '取消',
      type: 'warning'
    }
  )
  batchScanning.value = true
  try {
    const res = await runScanAll()
    ElMessage.success(res.data?.message || '全量扫描已提交后台执行')
  } catch (e) {
    // 409 已有批次运行 / 400 无可扫描项目等提示由请求拦截器统一展示
  } finally {
    batchScanning.value = false
  }
}

function goDetail(id) {
  router.push(`/projects/${id}`)
}

function goEdit(id) {
  router.push(`/projects/${id}/edit`)
}

async function handleDelete(row) {
  await ElMessageBox.confirm(
    `确定删除项目「${row.projectName}」吗？删除后列表将不再展示（逻辑删除）。`,
    '删除确认',
    {
      confirmButtonText: '确定删除',
      cancelButtonText: '取消',
      type: 'warning'
    }
  )
  await deleteProject(row.id)
  ElMessage.success('删除成功')
  // 删除当前页最后一条时回退一页
  if (tableData.value.length === 1 && query.page > 1) {
    query.page -= 1
  }
  loadList()
}

onMounted(() => {
  bindMedia()
  loadList()
})

onBeforeUnmount(() => {
  mqCompact?.removeEventListener('change', onCompactChange)
  mqNarrow?.removeEventListener('change', onNarrowChange)
})
</script>

<style scoped>
.batch-scan-btn {
  margin-right: 8px;
}

.filter-form {
  margin-bottom: 4px;
}

.filter-input {
  width: 200px;
}

.filter-select {
  width: 150px;
}

.project-table {
  width: 100%;
}

.table-scroll-hint {
  display: flex;
  align-items: center;
  gap: 6px;
  margin: 0 0 8px 2px;
  font-size: 12px;
  color: #86909c;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

/* 窄屏：头部按钮换行、筛选项整行铺开、表格单元格收紧 */
@media (max-width: 1200px) {
  .pagination-bar {
    justify-content: center;
  }
}

@media (max-width: 900px) {
  .page-card-header {
    gap: 8px;
    flex-wrap: wrap;
  }

  .filter-form :deep(.el-form-item) {
    display: flex;
    width: 100%;
    margin-right: 0;
  }

  .filter-form :deep(.el-form-item__content) {
    flex: 1;
  }

  .filter-input,
  .filter-select {
    width: 100% !important;
  }

  .project-table :deep(.cell) {
    padding-left: 6px;
    padding-right: 6px;
  }
}
</style>
