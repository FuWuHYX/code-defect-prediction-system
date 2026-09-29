<template>
  <div class="page-container">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">操作日志</span>
        <el-button type="success" size="small" :icon="Download" :loading="exporting" @click="handleExport">
          导出 CSV
        </el-button>
      </div>

      <!-- 筛选区 -->
      <el-form :inline="true" class="filter-form" @submit.prevent>
        <el-form-item v-if="isAdmin" label="用户名">
          <el-input
            v-model="query.username"
            placeholder="用户名"
            clearable
            class="filter-input"
            @keyup.enter="handleSearch"
            @clear="handleSearch"
          />
        </el-form-item>
        <el-form-item label="操作类型">
          <el-select v-model="query.operation" placeholder="全部操作" clearable filterable class="filter-select" @change="handleSearch">
            <el-option v-for="op in OPERATION_OPTIONS" :key="op.value" :label="op.label" :value="op.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="模块">
          <el-select v-model="query.module" placeholder="全部模块" clearable class="filter-small" @change="handleSearch">
            <el-option v-for="m in MODULE_OPTIONS" :key="m.value" :label="m.label" :value="m.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="结果">
          <el-select v-model="query.resultStatus" placeholder="全部结果" clearable class="filter-small" @change="handleSearch">
            <el-option label="成功" value="SUCCESS" />
            <el-option label="失败" value="FAIL" />
          </el-select>
        </el-form-item>
        <el-form-item label="时间区间">
          <el-date-picker
            v-model="dateRange"
            type="datetimerange"
            range-separator="至"
            start-placeholder="开始时间"
            end-placeholder="结束时间"
            value-format="YYYY-MM-DD HH:mm:ss"
            :shortcuts="dateShortcuts"
            class="filter-daterange"
            @change="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleSearch">查询</el-button>
          <el-button @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>

      <el-table :data="records" v-loading="loading" border stripe>
        <el-table-column label="操作时间" prop="operationTime" width="170" align="center" sortable />
        <el-table-column label="用户" min-width="110" show-overflow-tooltip>
          <template #default="{ row }">
            <template v-if="row.username">{{ row.username }}<span class="muted"> #{{ row.userId }}</span></template>
            <span v-else class="muted">匿名</span>
          </template>
        </el-table-column>
        <el-table-column label="模块" width="100" align="center">
          <template #default="{ row }">
            <el-tag size="small" effect="plain" type="info">{{ moduleLabel(row.module) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" min-width="120">
          <template #default="{ row }">
            <el-tag size="small" effect="light" :type="operationTagType(row.operation)">
              {{ operationLabel(row.operation) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="项目ID" prop="projectId" width="80" align="center">
          <template #default="{ row }">{{ row.projectId ?? '--' }}</template>
        </el-table-column>
        <el-table-column label="业务ID" prop="bizId" width="90" align="center">
          <template #default="{ row }">{{ row.bizId || '--' }}</template>
        </el-table-column>
        <el-table-column label="方法" prop="requestMethod" width="72" align="center" />
        <el-table-column label="请求路径" prop="requestUri" min-width="200" show-overflow-tooltip />
        <el-table-column label="结果" width="82" align="center" sortable :sort-by="'resultStatus'">
          <template #default="{ row }">
            <el-tag :type="row.resultStatus === 'SUCCESS' ? 'success' : 'danger'" size="small" effect="light">
              {{ row.resultStatus === 'SUCCESS' ? '成功' : '失败' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="耗时" width="100" align="right" sortable :sort-by="'costMs'">
          <template #default="{ row }">{{ row.costMs != null ? `${row.costMs} ms` : '--' }}</template>
        </el-table-column>
        <el-table-column label="IP" prop="ip" width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.ip || '--' }}</template>
        </el-table-column>
        <el-table-column label="操作" width="72" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="openDetail(row)">详情</el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- 分页 -->
      <div class="pagination-bar">
        <el-pagination
          v-model:current-page="query.page"
          v-model:page-size="query.size"
          :page-sizes="[10, 20, 50, 100]"
          :total="total"
          layout="total, sizes, prev, pager, next, jumper"
          background
          @size-change="loadList"
          @current-change="loadList"
        />
      </div>
    </div>

    <!-- 详情弹窗 -->
    <el-dialog v-model="detailVisible" title="操作日志详情" width="640px" destroy-on-close>
      <el-descriptions v-if="detail" :column="2" border size="small">
        <el-descriptions-item label="操作时间" :span="2">{{ detail.operationTime }}</el-descriptions-item>
        <el-descriptions-item label="用户">{{ detail.username || '匿名' }}<span v-if="detail.userId"> #{{ detail.userId }}</span></el-descriptions-item>
        <el-descriptions-item label="结果">
          <el-tag :type="detail.resultStatus === 'SUCCESS' ? 'success' : 'danger'" size="small">
            {{ detail.resultStatus === 'SUCCESS' ? '成功' : '失败' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="模块">{{ moduleLabel(detail.module) }}</el-descriptions-item>
        <el-descriptions-item label="操作">{{ operationLabel(detail.operation) }}</el-descriptions-item>
        <el-descriptions-item label="项目ID">{{ detail.projectId ?? '--' }}</el-descriptions-item>
        <el-descriptions-item label="业务ID">{{ detail.bizId || '--' }}</el-descriptions-item>
        <el-descriptions-item label="请求方法">{{ detail.requestMethod || '--' }}</el-descriptions-item>
        <el-descriptions-item label="耗时">{{ detail.costMs != null ? `${detail.costMs} ms` : '--' }}</el-descriptions-item>
        <el-descriptions-item label="IP">{{ detail.ip || '--' }}</el-descriptions-item>
        <el-descriptions-item label="User-Agent" :span="2">{{ detail.userAgent || '--' }}</el-descriptions-item>
        <el-descriptions-item label="请求路径" :span="2">{{ detail.requestUri || '--' }}</el-descriptions-item>
        <el-descriptions-item label="请求参数" :span="2">
          <pre v-if="detail.requestParams" class="log-pre">{{ prettyParams(detail.requestParams) }}</pre>
          <span v-else class="muted">无</span>
        </el-descriptions-item>
        <el-descriptions-item label="错误信息" :span="2">
          <pre v-if="detail.errorMsg" class="log-pre log-pre--error">{{ detail.errorMsg }}</pre>
          <span v-else class="muted">无</span>
        </el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <el-button @click="detailVisible = false">关 闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref } from 'vue'
import { Download } from '@element-plus/icons-vue'
import { ElMessage } from 'element-plus'
import { storeToRefs } from 'pinia'
import { useUserStore } from '@/stores/user'
import { getOperationLogPage, exportOperationLogs } from '@/api/operationLog'

const userStore = useUserStore()
const { userInfo } = storeToRefs(userStore)

/**
 * 普通用户只能查看自己的操作日志：
 * 「用户名」筛选仅 ADMIN 可见；USER 侧即便构造 username 参数，
 * 后端也会强制忽略并按当前登录人过滤（后端兜底）。
 */
const isAdmin = computed(() => userInfo.value?.role === 'ADMIN')

/** 操作类型字典（与后端注解 / DDL 注释保持一致） */
const OPERATION_OPTIONS = [
  { value: 'REGISTER', label: '注册' },
  { value: 'LOGIN', label: '登录' },
  { value: 'LOGOUT', label: '登出' },
  { value: 'PROJECT_SYNC', label: '仓库同步' },
  { value: 'COMMIT_PARSE', label: 'Commit解析' },
  { value: 'PREDICT', label: '缺陷预测' },
  { value: 'LLM_EXPLAIN', label: 'AI解释' },
  { value: 'MODEL_TRAIN', label: '模型训练' },
  { value: 'MODEL_COMPARE', label: '对比实验' },
  { value: 'SEMANTIC_TRAIN', label: '语义模型训练' },
  { value: 'MANUAL_SCAN', label: '手动扫描' },
  { value: 'AUTO_SCAN', label: '定时扫描' }
]

const MODULE_OPTIONS = [
  { value: 'AUTH', label: '认证' },
  { value: 'PROJECT', label: '项目' },
  { value: 'COMMIT', label: 'Commit' },
  { value: 'PREDICTION', label: '预测' },
  { value: 'MODEL', label: '模型' },
  { value: 'SCAN', label: '扫描' }
]

const operationMap = Object.fromEntries(OPERATION_OPTIONS.map((i) => [i.value, i.label]))
const moduleMap = Object.fromEntries(MODULE_OPTIONS.map((i) => [i.value, i.label]))

const operationLabel = (v) => operationMap[v] || v || '--'
const moduleLabel = (v) => moduleMap[v] || v || '--'

/** 训练/扫描类用主色，失败语义交给结果列；这里仅区分深浅 */
function operationTagType(operation) {
  if (['LOGIN', 'LOGOUT', 'REGISTER'].includes(operation)) return 'info'
  if (operation.includes('TRAIN') || operation.includes('SCAN')) return 'warning'
  if (operation === 'PROJECT_SYNC' || operation === 'COMMIT_PARSE') return 'success'
  return 'primary'
}

const dateShortcuts = [
  { text: '今天', value: () => {
      const d = new Date()
      return [new Date(d.setHours(0, 0, 0, 0)), new Date()]
    } },
  { text: '近 7 天', value: () => {
      const d = new Date()
      return [new Date(d.getTime() - 7 * 86400000), new Date()]
    } }
]

const loading = ref(false)
const exporting = ref(false)
const records = ref([])
const total = ref(0)
const dateRange = ref(null)

const query = reactive({
  page: 1,
  size: 10,
  username: '',
  operation: '',
  module: '',
  resultStatus: ''
})

function buildParams() {
  return {
    page: query.page,
    size: query.size,
    // 非 ADMIN 不传用户名（后端同样会强制按本人过滤，双保险）
    username: isAdmin.value ? (query.username || undefined) : undefined,
    operation: query.operation || undefined,
    module: query.module || undefined,
    resultStatus: query.resultStatus || undefined,
    startTime: dateRange.value?.[0] || undefined,
    endTime: dateRange.value?.[1] || undefined
  }
}

async function loadList() {
  loading.value = true
  try {
    const res = await getOperationLogPage(buildParams())
    records.value = res.data?.records || []
    total.value = res.data?.total || 0
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  query.page = 1
  loadList()
}

function handleReset() {
  query.page = 1
  query.username = ''
  query.operation = ''
  query.module = ''
  query.resultStatus = ''
  dateRange.value = null
  loadList()
}

async function handleExport() {
  exporting.value = true
  try {
    const blob = await exportOperationLogs(buildParams())
    const url = window.URL.createObjectURL(new Blob([blob]))
    const link = document.createElement('a')
    link.href = url
    const stamp = new Date().toISOString().slice(0, 19).replace(/[T:]/g, '')
    link.download = `操作日志_${stamp}.csv`
    document.body.appendChild(link)
    link.click()
    link.remove()
    window.URL.revokeObjectURL(url)
    ElMessage.success('导出成功')
  } finally {
    exporting.value = false
  }
}

const detailVisible = ref(false)
const detail = ref(null)
function openDetail(row) {
  detail.value = row
  detailVisible.value = true
}

/** 后端参数为 JSON 数组字符串，美化展示；无法解析时原样显示 */
function prettyParams(raw) {
  if (!raw) return ''
  try {
    return JSON.stringify(JSON.parse(raw), null, 2)
  } catch (e) {
    return raw
  }
}

onMounted(loadList)
</script>

<style scoped>
.filter-input {
  width: 150px;
}

.filter-select {
  width: 150px;
}

.filter-small {
  width: 110px;
}

.filter-daterange {
  width: 360px;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}

.muted {
  color: #9aa3b2;
}

.log-pre {
  margin: 0;
  max-height: 180px;
  overflow: auto;
  padding: 8px 10px;
  background: #f5f7fa;
  border-radius: 6px;
  font-family: 'Consolas', 'Monaco', monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}

.log-pre--error {
  background: #fff1f0;
  color: #cf1322;
}
</style>
