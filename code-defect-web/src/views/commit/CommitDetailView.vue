<template>
  <div class="page-container" v-loading="loading">
    <!-- 越权访问他人 Commit（403）/ Commit 不存在（404）的兜底结果页 -->
    <AccessResult v-if="accessError" :type="accessError" />
    <template v-else>
    <!-- 1. Commit 基本信息 -->
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">Commit 基本信息</span>
        <el-button :icon="Back" @click="goBack">返回列表</el-button>
      </div>
      <el-descriptions :column="3" border>
        <el-descriptions-item label="Commit Hash">
          <span class="mono">{{ detail.commitHash || '--' }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="短 Hash">
          <span class="mono">{{ detail.shortHash || '--' }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="风险等级">
          <RiskTag v-if="detail.riskLevel" :level="detail.riskLevel" />
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item label="父提交">
          <span class="mono">{{ detail.parentHash ? detail.parentHash.substring(0, 12) : '空树（首次提交）' }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="作者">{{ detail.authorName || '--' }}</el-descriptions-item>
        <el-descriptions-item label="提交时间">{{ detail.commitTime || '--' }}</el-descriptions-item>
        <el-descriptions-item label="是否已分析">
          <el-tag :type="detail.analyzed === 1 ? 'success' : 'info'" size="small" effect="plain">
            {{ detail.analyzed === 1 ? '已分析' : '未分析' }}
          </el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="作者邮箱" :span="2">{{ detail.authorEmail || '--' }}</el-descriptions-item>
        <el-descriptions-item label="提交信息" :span="3">{{ detail.commitMessage || '--' }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <!-- 2. 代码变更统计 -->
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">代码变更统计</span>
        <el-button
          type="primary"
          :icon="MagicStick"
          :loading="parsing"
          @click="handleParse"
        >{{ parsed ? '重新解析代码变更' : '解析代码变更' }}</el-button>
      </div>
      <el-row :gutter="16">
        <el-col :xs="24" :sm="8">
          <div class="stat-box stat-added">
            <div class="stat-value">+{{ detail.addedLines ?? 0 }}</div>
            <div class="stat-label">新增行数</div>
          </div>
        </el-col>
        <el-col :xs="24" :sm="8">
          <div class="stat-box stat-deleted">
            <div class="stat-value">-{{ detail.deletedLines ?? 0 }}</div>
            <div class="stat-label">删除行数</div>
          </div>
        </el-col>
        <el-col :xs="24" :sm="8">
          <div class="stat-box">
            <div class="stat-value">{{ detail.changedFiles ?? 0 }} <span class="stat-unit">Files</span></div>
            <div class="stat-label">修改文件数</div>
          </div>
        </el-col>
      </el-row>
    </div>

    <!-- 3. 特征分析：代码特征 -->
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">
          代码特征 CODE（5 维）
          <el-tooltip placement="top">
            <template #content>JIT 缺陷特征（15 维 = 5 维代码特征 CODE + 10 维变更行为特征 HISTORY）</template>
            <el-icon class="tip-icon"><InfoFilled /></el-icon>
          </el-tooltip>
          <el-tag v-if="featureData" size="small" type="info" effect="plain" class="version-tag">
            {{ featureData.featureVersion }}
          </el-tag>
        </span>
        <el-button
          type="primary"
          :icon="DataAnalysis"
          :loading="featureLoading"
          @click="handleExtractFeatures"
        >{{ featureData ? '重新提取' : '提取特征' }}</el-button>
      </div>
      <el-skeleton v-if="featureLoading" :rows="2" animated />
      <el-empty
        v-else-if="!featureData"
        description="尚未提取特征，点击「提取特征」生成代码特征（LA / LD / LT / 复杂度 / 方法数）"
        :image-size="70"
      />
      <el-descriptions v-else :column="5" border size="small">
        <el-descriptions-item label="LA 新增行数">{{ fmtInt(featureData.codeFeatures.la) }}</el-descriptions-item>
        <el-descriptions-item label="LD 删除行数">{{ fmtInt(featureData.codeFeatures.ld) }}</el-descriptions-item>
        <el-descriptions-item label="LT 修改前规模">{{ fmtInt(featureData.codeFeatures.lt) }}</el-descriptions-item>
        <el-descriptions-item>
          <template #label>
            Complexity
            <el-tooltip content="圈复杂度近似值总和：1 加 if/for/while/case/catch/逻辑与或等决策节点数量（仅 Java/Python/JS/TS 等源码）" placement="top">
              <el-icon class="tip-icon"><InfoFilled /></el-icon>
            </el-tooltip>
          </template>
          {{ fmtInt(featureData.codeFeatures.complexity) }}
        </el-descriptions-item>
        <el-descriptions-item label="Method Count">{{ featureData.codeFeatures.methodCount ?? 0 }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <!-- 4. 特征分析：变更行为特征 -->
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">变更行为特征 HISTORY（10 维）</span>
        <span class="header-tip">仅基于当前 Commit 之前的历史计算，不包含未来提交</span>
      </div>
      <el-skeleton v-if="featureLoading" :rows="3" animated />
      <el-empty
        v-else-if="!featureData"
        description="提取特征后展示修改范围、历史变更与开发者经验指标"
        :image-size="70"
      />
      <el-descriptions v-else :column="5" border size="small">
        <el-descriptions-item label="NF 修改文件数">{{ behavior.nf ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="ND 修改目录数">{{ behavior.nd ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="NS 子系统数">{{ behavior.ns ?? 0 }}</el-descriptions-item>
        <el-descriptions-item>
          <template #label>
            Entropy
            <el-tooltip content="修改分布熵，越高通常表示本次修改分散在更多文件中（仅描述分散程度，不代表缺陷结论）" placement="top">
              <el-icon class="tip-icon"><InfoFilled /></el-icon>
            </el-tooltip>
          </template>
          {{ fmtFloat(behavior.entropy, 3) }}
        </el-descriptions-item>
        <el-descriptions-item>
          <template #label>
            NUC
            <el-tooltip content="当前修改文件在本次提交之前累计被修改的次数总和" placement="top">
              <el-icon class="tip-icon"><InfoFilled /></el-icon>
            </el-tooltip>
          </template>
          {{ behavior.nuc ?? 0 }}
        </el-descriptions-item>
        <el-descriptions-item>
          <template #label>
            AGE
            <el-tooltip content="当前修改文件距离上一次被修改的平均天数（天）" placement="top">
              <el-icon class="tip-icon"><InfoFilled /></el-icon>
            </el-tooltip>
          </template>
          {{ fmtFloat(behavior.age, 2) }}
        </el-descriptions-item>
        <el-descriptions-item label="NDEV 历史开发者数">{{ behavior.ndev ?? 0 }}</el-descriptions-item>
        <el-descriptions-item label="EXP 开发者经验">{{ fmtInt(behavior.exp) }}</el-descriptions-item>
        <el-descriptions-item label="REXP 近90天经验">{{ fmtInt(behavior.rexp) }}</el-descriptions-item>
        <el-descriptions-item label="SEXP 子系统经验">{{ fmtInt(behavior.sexp) }}</el-descriptions-item>
      </el-descriptions>
    </div>

    <!-- 5. 修改文件列表 -->
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">修改文件列表（{{ fileList.length }}）</span>
        <span v-if="!parsed" class="header-tip">尚未解析，点击「解析代码变更」加载真实 Git Diff</span>
      </div>
      <el-table
        :data="fileList"
        border
        stripe
        class="file-table"
        :empty-text="parsed ? '该 Commit 没有修改文件' : '尚未解析代码变更'"
        @row-click="openFileDiff"
      >
        <el-table-column label="文件名称" prop="fileName" min-width="220" sortable>
          <template #default="{ row }">
            <el-link type="primary" :underline="false" class="file-link">
              <el-icon class="file-icon"><Document /></el-icon>
              {{ row.fileName || '--' }}
            </el-link>
          </template>
        </el-table-column>
        <el-table-column label="文件路径" prop="newFilePath" min-width="260" show-overflow-tooltip sortable>
          <template #default="{ row }">
            <span class="mono path-text">{{ displayPath(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="修改类型" prop="changeType" width="110" align="center" sortable>
          <template #default="{ row }">
            <el-tag :type="changeTypeMeta(row.changeType).type" size="small" effect="light">
              {{ changeTypeMeta(row.changeType).label }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="新增行" prop="addedLines" width="90" align="center" sortable>
          <template #default="{ row }">
            <span :class="{ 'line-added': row.addedLines > 0 }">+{{ row.addedLines ?? 0 }}</span>
          </template>
        </el-table-column>
        <el-table-column label="删除行" prop="deletedLines" width="90" align="center" sortable>
          <template #default="{ row }">
            <span :class="{ 'line-deleted': row.deletedLines > 0 }">-{{ row.deletedLines ?? 0 }}</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="110" align="center">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click.stop="openFileDiff(row)">查看 Diff</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 6. 单文件 Diff 弹窗 -->
    <el-dialog
      v-model="diffDialogVisible"
      :title="diffDetail.fileName || '文件 Diff'"
      width="80%"
      top="6vh"
      destroy-on-close
    >
      <div v-loading="diffLoading" class="diff-dialog-body">
        <template v-if="!diffLoading">
          <div class="diff-meta">
            <el-tag :type="changeTypeMeta(diffDetail.changeType).type" size="small" effect="light">
              {{ changeTypeMeta(diffDetail.changeType).label }}
            </el-tag>
            <span class="mono diff-path">{{ displayPath(diffDetail) }}</span>
            <span class="line-added">+{{ diffDetail.addedLines ?? 0 }}</span>
            <span class="line-deleted">-{{ diffDetail.deletedLines ?? 0 }}</span>
          </div>
          <div v-if="diffDetail.oldFilePath && diffDetail.oldFilePath !== diffDetail.newFilePath" class="diff-rename">
            <span class="mono">{{ diffDetail.oldFilePath }}</span>
            <el-icon><Right /></el-icon>
            <span class="mono">{{ diffDetail.newFilePath }}</span>
          </div>
          <template v-if="diffDetail.diffText">
            <el-alert
              v-if="diffTruncated"
              type="warning"
              :closable="false"
              show-icon
              class="diff-truncate-tip"
              :title="`差异过大，仅展示前 ${DIFF_MAX_LINES} 行；完整内容请查看 Git 仓库`"
            />
            <pre class="diff-viewer"><code><span
              v-for="(line, idx) in diffLines"
              :key="idx"
              :class="diffLineClass(line)"
            >{{ line }}&#10;</span></code></pre>
          </template>
          <el-empty v-else description="二进制文件无文本差异" :image-size="80" />
        </template>
      </div>
    </el-dialog>
    </template>
  </div>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Back, DataAnalysis, Document, InfoFilled, MagicStick, Right } from '@element-plus/icons-vue'
import RiskTag from '@/components/RiskTag.vue'
import AccessResult from '@/components/AccessResult.vue'
import {
  extractCommitFeatures,
  getCommitDetail,
  getCommitFeatures,
  getCommitFileDetail,
  parseCommitDiff
} from '@/api/commit'

const route = useRoute()
const router = useRouter()
// computed 保证路由参数变化（组件复用）时 commitId 始终为当前值
const commitId = computed(() => route.params.id)

// 路由参数变化时重置并重新加载（如从 /commits/5 跳转到 /commits/7）
watch(commitId, (id) => {
  if (!id) return
  detail.value = {}
  fileList.value = []
  featureData.value = null
  accessError.value = ''
  loadDetail()
  loadFeatures()
})

const loading = ref(false)
const parsing = ref(false)
const detail = ref({})
const fileList = ref([])
// 按 ID 加载失败的兜底态：'' 正常 | 'forbidden' 403 无权限 | 'notFound' 404 不存在
const accessError = ref('')

const featureLoading = ref(false)
const featureData = ref(null)

const diffDialogVisible = ref(false)
const diffLoading = ref(false)
const diffDetail = ref({})

const parsed = computed(() => Number(detail.value.changedFiles ?? 0) > 0 || fileList.value.length > 0)
const behavior = computed(() => featureData.value?.changeBehaviorFeatures || {})

function fmtInt(value) {
  return Number(value ?? 0).toLocaleString('en-US', { maximumFractionDigits: 0 })
}

function fmtFloat(value, digits = 2) {
  return Number(value ?? 0).toFixed(digits)
}

const CHANGE_TYPE_META = {
  ADD: { label: 'ADD', type: 'success' },
  DELETE: { label: 'DELETE', type: 'danger' },
  RENAME: { label: 'RENAME', type: 'primary' },
  MODIFY: { label: 'MODIFY', type: 'info' }
}

function changeTypeMeta(type) {
  return CHANGE_TYPE_META[type] || { label: type || 'MODIFY', type: 'info' }
}

function displayPath(row) {
  return row.newFilePath || row.oldFilePath || '--'
}

// 单文件 diff 渲染行数上限：超过后截断展示，避免数千行 diff 把弹窗 DOM 打爆
const DIFF_MAX_LINES = 5000

const diffLines = computed(() => {
  const text = diffDetail.value.diffText
  if (!text) return []
  return text.replace(/\n$/, '').split('\n').slice(0, DIFF_MAX_LINES)
})

const diffTruncated = computed(() => {
  const text = diffDetail.value.diffText
  return Boolean(text) && text.replace(/\n$/, '').split('\n').length > DIFF_MAX_LINES
})

function diffLineClass(line) {
  if (line.startsWith('+++') || line.startsWith('---')) return 'diff-header-line'
  if (line.startsWith('+')) return 'diff-add-line'
  if (line.startsWith('-')) return 'diff-del-line'
  if (line.startsWith('@@')) return 'diff-hunk-line'
  if (line.startsWith('diff --git') || line.startsWith('index ')
      || line.startsWith('new file mode') || line.startsWith('deleted file mode')
      || line.startsWith('rename from') || line.startsWith('rename to')
      || line.startsWith('similarity index')) {
    return 'diff-meta-line'
  }
  return ''
}

async function loadDetail() {
  loading.value = true
  accessError.value = ''
  try {
    // silent：403/404 由本页渲染结果页，不弹全局 toast；其余错误自行提示
    const res = await getCommitDetail(commitId.value, { silent: true })
    detail.value = res.data || {}
    fileList.value = res.data?.files || []
  } catch (e) {
    const status = e?.response?.status
    if (status === 403) {
      accessError.value = 'forbidden'
    } else if (status === 404) {
      accessError.value = 'notFound'
    } else {
      ElMessage.error(e?.response?.data?.message || 'Commit 详情加载失败')
    }
  } finally {
    loading.value = false
  }
}

async function loadFeatures() {
  try {
    const res = await getCommitFeatures(commitId.value)
    featureData.value = res.data || null
  } catch (e) {
    // 静默接口：404 表示尚未提取，不弹错误
    featureData.value = null
  }
}

async function handleExtractFeatures() {
  if (featureLoading.value) return
  featureLoading.value = true
  try {
    const res = await extractCommitFeatures(commitId.value)
    featureData.value = res.data || null
    ElMessage.success('特征提取完成')
  } finally {
    featureLoading.value = false
  }
}

async function handleParse() {
  if (parsing.value) return
  parsing.value = true
  try {
    const res = await parseCommitDiff(commitId.value)
    detail.value = res.data || {}
    fileList.value = res.data?.files || []
    ElMessage.success(
      `解析完成：+${detail.value.addedLines ?? 0} -${detail.value.deletedLines ?? 0}，${detail.value.changedFiles ?? 0} 个文件`
    )
  } finally {
    parsing.value = false
  }
}

async function openFileDiff(row) {
  if (!row?.id) return
  diffDialogVisible.value = true
  diffLoading.value = true
  diffDetail.value = {}
  try {
    const res = await getCommitFileDetail(row.id)
    diffDetail.value = res.data || {}
  } finally {
    diffLoading.value = false
  }
}

function goBack() {
  if (window.history.length > 1) {
    router.back()
  } else {
    router.push('/commits')
  }
}

loadDetail()
loadFeatures()
</script>

<style scoped>
.mono {
  font-family: 'Consolas', 'Monaco', monospace;
}

.stat-box {
  padding: 24px;
  border: 1px solid var(--cd-border);
  border-radius: 8px;
  text-align: center;
  background: #fafbfd;
  margin-bottom: 8px;
}

.stat-value {
  font-size: 28px;
  font-weight: 700;
  color: var(--cd-text);
}

.stat-unit {
  font-size: 15px;
  font-weight: 500;
  color: var(--cd-text-secondary);
}

.stat-label {
  margin-top: 6px;
  font-size: 13px;
  color: var(--cd-text-secondary);
}

.stat-added .stat-value {
  color: #10b981;
}

.stat-deleted .stat-value {
  color: #f56c6c;
}

.header-tip {
  font-size: 13px;
  color: var(--el-color-warning);
}

.version-tag {
  margin-left: 8px;
}

.tip-icon {
  margin-left: 4px;
  font-size: 14px;
  color: var(--el-text-color-secondary);
  cursor: help;
  vertical-align: -2px;
}

.file-table {
  width: 100%;
}

.file-table :deep(.el-table__row) {
  cursor: pointer;
}

.file-link {
  font-size: 13px;
}

.file-icon {
  margin-right: 4px;
  vertical-align: -1px;
}

.path-text {
  font-size: 12px;
  color: var(--cd-text-secondary);
}

.line-added {
  color: #10b981;
  font-weight: 600;
}

.line-deleted {
  color: #f56c6c;
  font-weight: 600;
}

.diff-dialog-body {
  min-height: 120px;
}

.diff-meta {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 10px;
}

.diff-path {
  font-size: 13px;
  color: var(--cd-text-secondary);
}

.diff-rename {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  font-size: 12px;
  color: var(--el-color-primary);
}

.diff-truncate-tip {
  margin-bottom: 8px;
}

.diff-viewer {
  max-height: 60vh;
  overflow: auto;
  margin: 0;
  padding: 12px;
  background: #0d1117;
  border-radius: 6px;
  font-family: 'Consolas', 'Monaco', monospace;
  font-size: 12.5px;
  line-height: 1.7;
  color: #c9d1d9;
  tab-size: 4;
}

.diff-viewer :deep(.diff-add-line) {
  display: block;
  background: rgba(46, 160, 67, 0.18);
  color: #7ee787;
}

.diff-viewer :deep(.diff-del-line) {
  display: block;
  background: rgba(248, 81, 73, 0.18);
  color: #ffa198;
}

.diff-viewer :deep(.diff-hunk-line) {
  display: block;
  color: #79c0ff;
}

.diff-viewer :deep(.diff-header-line) {
  display: block;
  color: #ffa657;
}

.diff-viewer :deep(.diff-meta-line) {
  display: block;
  color: #8b949e;
}
</style>
