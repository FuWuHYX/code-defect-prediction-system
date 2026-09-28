<template>
  <div class="page-container">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">项目列表</span>
        <el-button type="primary" :icon="Plus" @click="goCreate">新增项目</el-button>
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

      <!-- 数据表格 -->
      <el-table v-loading="loading" :data="tableData" border stripe class="project-table">
        <el-table-column prop="id" label="ID" width="70" align="center" sortable />
        <el-table-column prop="projectName" label="项目名称" min-width="170" show-overflow-tooltip sortable />
        <el-table-column prop="projectKey" label="项目标识" min-width="150" show-overflow-tooltip sortable />
        <el-table-column prop="language" label="开发语言" width="100" align="center" sortable>
          <template #default="{ row }">{{ row.language || '--' }}</template>
        </el-table-column>
        <el-table-column label="仓库平台" width="100" align="center">
          <template #default="{ row }">{{ providerLabel(row.repositoryProvider) }}</template>
        </el-table-column>
        <el-table-column prop="repositoryUrl" label="Git仓库" min-width="220" show-overflow-tooltip />
        <el-table-column prop="defaultBranch" label="默认分支" width="100" align="center" />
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
        <el-table-column prop="createTime" label="创建时间" width="170" align="center" sortable />
        <el-table-column label="操作" width="190" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="goDetail(row.id)">查看</el-button>
            <!-- 编辑/删除为 ADMIN-only 接口（后端 403），普通用户不展示 -->
            <template v-if="userStore.isAdmin">
              <el-button type="primary" link size="small" @click="goEdit(row.id)">编辑</el-button>
              <el-button type="danger" link size="small" @click="handleDelete(row)">删除</el-button>
            </template>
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
  </div>
</template>

<script setup>
import { onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Search, Refresh } from '@element-plus/icons-vue'
import { getProjectList, deleteProject } from '@/api/project'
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

const loading = ref(false)
const tableData = ref([])
const total = ref(0)

const query = reactive({
  page: 1,
  size: 10,
  keyword: '',
  status: '',
  language: ''
})

async function loadList() {
  loading.value = true
  try {
    const res = await getProjectList({
      page: query.page,
      size: query.size,
      keyword: query.keyword || undefined,
      status: query.status || undefined,
      language: query.language || undefined
    })
    tableData.value = res.data.records || []
    total.value = res.data.total || 0
  } finally {
    loading.value = false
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

onMounted(loadList)
</script>

<style scoped>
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

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 16px;
}
</style>
