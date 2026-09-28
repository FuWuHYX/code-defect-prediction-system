<template>
  <div class="page-container">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">模型管理</span>
        <div class="header-tools">
          <el-input
            v-model="modelKeyword"
            placeholder="搜索模型名称 / 类型 / 版本"
            :prefix-icon="Search"
            clearable
            class="model-search"
          />
          <el-tooltip
            v-if="userStore.isAdmin"
            content="基于已标注 Commit 的 feature_data(v1) 训练 XGBoost 二分类基线模型，重复训练自动生成新版本"
            placement="top"
          >
            <el-button
              type="primary"
              :icon="Cpu"
              :loading="training"
              @click="handleTrain"
            >训练 XGBoost</el-button>
          </el-tooltip>
          <el-tag v-else type="info" effect="plain">仅管理员可训练模型</el-tag>
        </div>
      </div>

      <el-table v-loading="loading" :data="filteredModels" border stripe>
        <el-table-column prop="id" label="ID" width="70" sortable />
        <el-table-column prop="modelName" label="模型名称" min-width="150" show-overflow-tooltip sortable />
        <el-table-column prop="modelType" label="类型" width="100" sortable />
        <el-table-column prop="modelVersion" label="版本" width="80" sortable />
        <el-table-column prop="framework" label="框架" width="100" sortable />
        <el-table-column prop="trainSamples" label="训练样本" width="90" align="right" sortable />
        <el-table-column label="Precision" prop="precisionScore" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.precisionScore) }}</template>
        </el-table-column>
        <el-table-column label="Recall" prop="recallScore" width="90" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.recallScore) }}</template>
        </el-table-column>
        <el-table-column label="F1" prop="f1Score" width="90" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.f1Score) }}</template>
        </el-table-column>
        <el-table-column label="ROC-AUC" prop="rocAuc" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.rocAuc) }}</template>
        </el-table-column>
        <el-table-column label="PR-AUC" prop="prAuc" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.prAuc) }}</template>
        </el-table-column>
        <el-table-column prop="trainTime" label="训练时间" width="165" sortable />
        <el-table-column label="状态" prop="status" width="90" sortable>
          <template #default="{ row }">
            <el-tag :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="说明" min-width="220" show-overflow-tooltip />
        <template #empty>
          <el-empty description="暂无模型，点击右上角「训练 XGBoost」生成基线模型" :image-size="70" />
        </template>
      </el-table>

      <div class="model-tip">
        <el-text type="info" size="small">
          指标在已标注样本的留出测试集上计算；样本量较小时指标波动较大，仅作为 Baseline 参考依据
        </el-text>
      </div>
    </div>

    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">模型对比</span>
        <el-tooltip
          v-if="userStore.isAdmin"
          content="CODE / HISTORY / FUSION 三组特征在完全相同的数据、划分方式（默认 TIME_BASED）与随机种子下各训练一个 XGBoost 模型"
          placement="top"
        >
          <el-button
            type="primary"
            plain
            :icon="DataAnalysis"
            :loading="comparing"
            @click="handleCompare"
          >三组对比实验</el-button>
        </el-tooltip>
      </div>

      <el-table :data="compareModels" border stripe>
        <el-table-column prop="modelName" label="模型" min-width="140" show-overflow-tooltip sortable />
        <el-table-column label="特征组" prop="modelCode" width="100" sortable>
          <template #default="{ row }">
            <el-tag size="small">{{ groupLabel(row.modelCode) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="trainSamples" label="训练样本" width="90" align="right" sortable />
        <el-table-column label="Precision" prop="precisionScore" width="100" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.precisionScore) }}</template>
        </el-table-column>
        <el-table-column label="Recall" prop="recallScore" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.recallScore) }}</template>
        </el-table-column>
        <el-table-column label="F1" prop="f1Score" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.f1Score) }}</template>
        </el-table-column>
        <el-table-column label="ROC-AUC" prop="rocAuc" width="100" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.rocAuc) }}</template>
        </el-table-column>
        <el-table-column label="PR-AUC" prop="prAuc" width="100" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.prAuc) }}</template>
        </el-table-column>
        <el-table-column prop="modelVersion" label="版本" width="80" sortable />
        <el-table-column prop="trainTime" label="训练时间" width="165" sortable />
        <template #empty>
          <el-empty description="暂无对比实验结果，点击右上角「三组对比实验」运行 CODE / HISTORY / FUSION 实验" :image-size="70" />
        </template>
      </el-table>

      <div class="model-tip">
        <el-text type="info" size="small">
          CODE=代码特征(5维)；HISTORY=变更行为特征(10维)；FUSION=全部15维；同一行各模型使用相同训练样本与时间划分
        </el-text>
      </div>
    </div>

    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">CodeBERT 语义模型</span>
        <el-tooltip
          v-if="userStore.isAdmin"
          content="使用 microsoft/codebert-base 提取 Commit Message + 文件路径 + Diff 代码的 CLS 768 维语义向量，训练 LogisticRegression；与 XGBoost 使用完全相同的样本、标签与时间划分；首次运行需下载模型并批量编码，请耐心等待"
          placement="top"
        >
          <el-button
            type="success"
            plain
            :icon="Connection"
            :loading="semanticTraining"
            @click="handleSemanticTrain"
          >训练 CodeBERT Baseline</el-button>
        </el-tooltip>
      </div>

      <el-table :data="semanticModels" border stripe>
        <el-table-column prop="modelName" label="模型" min-width="180" show-overflow-tooltip sortable />
        <el-table-column label="类型" prop="modelType" width="100" sortable>
          <template #default="{ row }">
            <el-tag type="success" size="small">{{ row.modelType }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="modelVersion" label="版本" width="80" sortable />
        <el-table-column prop="framework" label="框架" min-width="200" show-overflow-tooltip sortable />
        <el-table-column prop="trainSamples" label="训练样本" width="90" align="right" sortable />
        <el-table-column label="Precision" prop="precisionScore" width="100" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.precisionScore) }}</template>
        </el-table-column>
        <el-table-column label="Recall" prop="recallScore" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.recallScore) }}</template>
        </el-table-column>
        <el-table-column label="F1" prop="f1Score" width="95" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.f1Score) }}</template>
        </el-table-column>
        <el-table-column label="ROC-AUC" prop="rocAuc" width="100" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.rocAuc) }}</template>
        </el-table-column>
        <el-table-column label="PR-AUC" prop="prAuc" width="100" align="right" sortable>
          <template #default="{ row }">{{ fmtScore(row.prAuc) }}</template>
        </el-table-column>
        <el-table-column prop="trainTime" label="训练时间" width="165" sortable />
        <el-table-column prop="description" label="说明" min-width="260" show-overflow-tooltip />
        <template #empty>
          <el-empty description="暂无语义模型，点击右上角「训练 CodeBERT Baseline」生成（Embedding 会缓存，重复训练无需重新编码）" :image-size="70" />
        </template>
      </el-table>

      <div class="model-tip">
        <el-text type="info" size="small">
          输入 = Commit Message + 修改文件路径 + Git Diff 有效代码行（剥离 diff/index/@@ 等元信息，二进制文件不入模，超长自动截断）；向量策略固定 CLS 768 维；模型文件与缓存不入库
        </el-text>
      </div>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Connection, Cpu, DataAnalysis, Search } from '@element-plus/icons-vue'
import { getModels, trainComparison, trainModel, trainSemanticModel } from '@/api/model'
import { useUserStore } from '@/stores/user'

const userStore = useUserStore()

const SEMANTIC_CODES = ['codebert-semantic', 'CODEBERT_SEMANTIC_LR']
const COMPARE_CODES = ['xgboost-code', 'xgboost-history', 'xgboost-fusion']
const GROUP_LABELS = {
  'xgboost-code': 'CODE',
  'xgboost-history': 'HISTORY',
  'xgboost-fusion': 'FUSION'
}

const loading = ref(false)
const training = ref(false)
const comparing = ref(false)
const semanticTraining = ref(false)
const models = ref([])

/** 模型搜索关键字：按名称 / 类型 / 版本 / 框架 / 说明模糊过滤 */
const modelKeyword = ref('')

/** 主表格数据：关键字过滤后的模型列表 */
const filteredModels = computed(() => {
  const kw = modelKeyword.value.trim().toLowerCase()
  if (!kw) return models.value
  return models.value.filter(
    (m) =>
      [m.modelName, m.modelType, m.modelVersion, m.framework, m.description]
        .filter(Boolean)
        .some((v) => String(v).toLowerCase().includes(kw))
  )
})

/** CodeBERT 语义模型全部版本（列表本身按创建时间倒序） */
const semanticModels = computed(() =>
  models.value.filter((m) => SEMANTIC_CODES.includes(m.modelCode))
)

/** 对比区域：三种特征组模型各自取最新版本 */
const compareModels = computed(() =>
  COMPARE_CODES
    .map((code) => models.value.find((m) => m.modelCode === code))
    .filter(Boolean)
)

function groupLabel(code) {
  return GROUP_LABELS[code] || code
}

function fmtScore(value) {
  return value === null || value === undefined ? '-' : Number(value).toFixed(4)
}

async function loadModels() {
  loading.value = true
  try {
    const res = await getModels()
    models.value = res.data || []
  } finally {
    loading.value = false
  }
}

async function handleTrain() {
  if (training.value) return
  training.value = true
  try {
    const res = await trainModel()
    ElMessage.success(`训练完成：${res.data?.modelName} ${res.data?.modelVersion}（样本 ${res.data?.trainSamples ?? 0} 条）`)
    await loadModels()
  } finally {
    training.value = false
  }
}

async function handleCompare() {
  if (comparing.value) return
  comparing.value = true
  try {
    const res = await trainComparison()
    ElMessage.success(`对比实验完成：共 ${res.data?.length ?? 0} 个模型（CODE/HISTORY/FUSION）`)
    await loadModels()
  } finally {
    comparing.value = false
  }
}

async function handleSemanticTrain() {
  if (semanticTraining.value) return
  semanticTraining.value = true
  try {
    const res = await trainSemanticModel()
    ElMessage.success(
      `CodeBERT 语义模型训练完成：${res.data?.modelName} ${res.data?.modelVersion}（样本 ${res.data?.trainSamples ?? 0} 条）`
    )
    await loadModels()
  } finally {
    semanticTraining.value = false
  }
}

onMounted(loadModels)
</script>

<style scoped>
.header-tools {
  display: flex;
  align-items: center;
  gap: 10px;
}

.model-search {
  width: 240px;
}

.model-tip {
  margin-top: 12px;
}
</style>
