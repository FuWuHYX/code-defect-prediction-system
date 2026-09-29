<template>
  <div class="page-container">
    <!-- 直访他人项目 Commit 列表（403）/ 项目不存在（404）的兜底结果页 -->
    <AccessResult v-if="accessError" :type="accessError" />
    <div v-else class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">Commit 分析列表</span>
        <el-button
          v-if="projectId"
          type="primary"
          :icon="RefreshRight"
          :loading="parsing"
          @click="handleParse"
        >重新解析</el-button>
      </div>

      <!-- 项目选择 + 搜索筛选区 -->
      <el-form :inline="true" class="filter-form" @submit.prevent>
        <el-form-item label="项目">
          <el-select
            v-model="projectId"
            placeholder="请选择项目"
            filterable
            class="filter-project"
            @change="handleProjectChange"
          >
            <el-option
              v-for="item in projectOptions"
              :key="item.id"
              :label="`${item.projectName}（${item.projectKey}）`"
              :value="item.id"
            />
          </el-select>
        </el-form-item>
        <template v-if="projectId">
          <el-form-item label="关键词">
            <el-input
              v-model="query.keyword"
              placeholder="Commit Hash / 提交信息"
              :prefix-icon="Search"
              clearable
              class="filter-input"
              @keyup.enter="handleSearch"
              @clear="handleSearch"
            />
          </el-form-item>
          <el-form-item label="作者">
            <el-input
              v-model="query.author"
              placeholder="作者名"
              clearable
              class="filter-author"
              @keyup.enter="handleSearch"
              @clear="handleSearch"
            />
          </el-form-item>
          <el-form-item label="风险等级">
            <el-select
              v-model="query.riskLevel"
              placeholder="全部"
              clearable
              class="filter-risk"
              @change="handleSearch"
            >
              <el-option
                v-for="item in RISK_LEVEL_OPTIONS"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :icon="Search" @click="handleSearch">查询</el-button>
            <el-button :icon="Refresh" @click="handleReset">重置</el-button>
          </el-form-item>
        </template>
      </el-form>

      <!-- 数据表格 -->
      <el-empty v-if="!projectId" description="请先选择一个已同步仓库的项目" />
      <template v-else>
        <el-table v-loading="loading" :data="tableData" border stripe class="commit-table">
          <el-table-column label="Commit Hash" prop="commitHash" width="130" sortable>
            <template #default="{ row }">
              <el-tooltip :content="row.commitHash" placement="top" :show-after="200">
                <span class="mono hash-text" @click="goDetail(row)">{{ row.shortHash }}</span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column prop="commitMessage" label="Commit Message" min-width="280" show-overflow-tooltip>
            <template #default="{ row }">{{ row.commitMessage || '--' }}</template>
          </el-table-column>
          <el-table-column label="作者" prop="authorName" width="150" sortable>
            <template #default="{ row }">{{ row.authorName || '--' }}</template>
          </el-table-column>
          <el-table-column prop="commitTime" label="提交时间" width="170" align="center" sortable />
          <el-table-column prop="addedLines" label="新增行数" width="105" align="center" sortable>
            <template #default="{ row }">{{ row.addedLines ?? 0 }}</template>
          </el-table-column>
          <el-table-column prop="deletedLines" label="删除行数" width="105" align="center" sortable>
            <template #default="{ row }">{{ row.deletedLines ?? 0 }}</template>
          </el-table-column>
          <el-table-column prop="changedFiles" label="修改文件数" width="105" align="center" sortable>
            <template #default="{ row }">{{ row.changedFiles ?? 0 }}</template>
          </el-table-column>
          <el-table-column label="风险等级" width="100" align="center">
            <template #default="{ row }">
              <el-tag v-if="row.riskLevel" :type="riskLevelMeta(row.riskLevel).type" size="small" effect="light">
                {{ riskLevelMeta(row.riskLevel).label }}
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="分析状态" width="100" align="center">
            <template #default="{ row }">
              <el-tag :type="row.analyzed === 1 ? 'success' : 'info'" size="small" effect="plain">
                {{ row.analyzed === 1 ? '已分析' : '未分析' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="110" align="center" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link size="small" @click="goDetail(row)">查看详情</el-button>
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
            @size-change="handleSizeChange"
            @current-change="loadList"
          />
        </div>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh, RefreshRight, Search } from '@element-plus/icons-vue'
import AccessResult from '@/components/AccessResult.vue'
import { getProjectList } from '@/api/project'
import { getProjectCommits, parseProjectCommits } from '@/api/commit'
import { RISK_LEVEL_OPTIONS, riskLevelMeta } from '@/utils/dict'

const route = useRoute()
const router = useRouter()

/** 路由中的项目标识：/projects/:projectId/commits 或 ?projectId= */
const routeProjectId = computed(() => {
  const raw = route.params.projectId ?? route.query.projectId
  return raw ? Number(raw) : ''
})

// 下拉可手动切换，故用内部 ref + computed 双向绑定；路由变化时由 watch 同步
const selectedProjectId = ref(routeProjectId.value)
const projectId = computed({
  get: () => selectedProjectId.value,
  set: (val) => { selectedProjectId.value = val }
})
const projectOptions = ref([])
const loading = ref(false)
const parsing = ref(false)
const tableData = ref([])
const total = ref(0)
// 按项目 ID 加载失败的兜底态：'' 正常 | 'forbidden' 403 无权限 | 'notFound' 404 不存在
const accessError = ref('')

const query = reactive({
  page: 1,
  size: 20,
  keyword: '',
  author: '',
  riskLevel: ''
})

async function loadProjects() {
  const res = await getProjectList({ page: 1, size: 200 })
  projectOptions.value = res.data.records || []
}

// 请求序号守卫：快速切换分页/筛选时，旧响应后到不得覆盖新数据或提前关闭 loading
let loadSeq = 0

function handleSizeChange() {
  // 改变 pageSize 后原页码可能越界（pageCount 收缩），回到第 1 页再加载
  query.page = 1
  loadList()
}

async function loadList() {
  if (!projectId.value) return
  const seq = ++loadSeq
  loading.value = true
  accessError.value = ''
  try {
    const res = await getProjectCommits(projectId.value, {
      page: query.page,
      size: query.size,
      keyword: query.keyword || undefined,
      author: query.author || undefined,
      riskLevel: query.riskLevel || undefined
    }, { silent: true })
    if (seq !== loadSeq) return
    tableData.value = res.data.records || []
    total.value = res.data.total || 0
  } catch (e) {
    if (seq !== loadSeq) return
    // 403/404 属于资源访问问题，渲染兜底结果页；其余错误弹全局提示并清空列表
    const status = e?.response?.status
    if (status === 403 || status === 404) {
      accessError.value = status === 403 ? 'forbidden' : 'notFound'
      tableData.value = []
      total.value = 0
    } else {
      ElMessage.error(e?.response?.data?.message || 'Commit 列表加载失败')
    }
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

function goDetail(row) {
  router.push(`/commits/${row.id}`)
}

function handleProjectChange(id) {
  // 仅同步 URL，分页重置与列表加载统一由 watch(routeProjectId) 驱动，避免重复请求
  router.replace({ path: `/projects/${id}/commits` })
}

// 同组件复用时（从别的项目入口导航过来）路由参数变化，需同步下拉与列表
watch(routeProjectId, (newId, oldId) => {
  if (newId === oldId) return
  selectedProjectId.value = newId
  query.page = 1
  query.keyword = ''
  query.author = ''
  query.riskLevel = ''
  accessError.value = ''
  loadList()
})

function handleSearch() {
  query.page = 1
  loadList()
}

function handleReset() {
  query.keyword = ''
  query.author = ''
  query.riskLevel = ''
  query.page = 1
  loadList()
}

async function handleParse() {
  if (parsing.value) return
  parsing.value = true
  try {
    const res = await parseProjectCommits(projectId.value)
    const { total: t, inserted, skipped } = res.data || {}
    ElMessage.success(`解析完成：共 ${t} 条，新增 ${inserted} 条，跳过 ${skipped} 条`)
    handleSearch()
  } finally {
    parsing.value = false
  }
}

onMounted(async () => {
  await loadProjects()
  if (projectId.value) {
    loadList()
  }
})
</script>

<style scoped>
.filter-form {
  margin-bottom: 4px;
}

.filter-project {
  width: 260px;
}

.filter-input {
  width: 220px;
}

.filter-author {
  width: 150px;
}

.filter-risk {
  width: 130px;
}

.commit-table {
  width: 100%;
}

.mono {
  font-family: 'Consolas', 'Monaco', monospace;
}

.hash-text {
  color: var(--el-color-primary);
  cursor: pointer;
}

.hash-text:hover {
  text-decoration: underline;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
