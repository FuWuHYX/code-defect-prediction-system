<template>
  <div class="page-container">
    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">模型管理</span>
        <div class="header-tools">
          <el-input v-model="modelKeyword" placeholder="搜索模型名称 / 类型 / 版本" :prefix-icon="Search" clearable
            class="model-search" />
          <el-tooltip v-if="userStore.isAdmin"
            content="训练线上融合模型：15 维 JIT 特征 + 768 维 CodeBERT CLS = 783 维，一次产出 LR / XGBoost 两个候选；训练≠上线，完成后需手动设为激活"
            placement="top">
            <el-button type="warning" :icon="MagicStick" @click="openFusionDialog">训练 Final Fusion</el-button>
          </el-tooltip>
          <el-tooltip v-if="userStore.isAdmin" content="基于已标注 Commit 的 feature_data(v1) 训练 XGBoost 二分类基线模型，重复训练自动生成新版本"
            placement="top">
            <el-button type="primary" :icon="Cpu" :loading="training" @click="handleTrain">训练 XGBoost</el-button>
          </el-tooltip>
          <el-tag v-else type="info" effect="plain">仅管理员可训练模型</el-tag>
        </div>
      </div>

      <el-table v-loading="loading" :data="filteredModels" border stripe>
        <el-table-column prop="id" label="ID" width="70" sortable />
        <el-table-column prop="modelName" label="模型名称" min-width="160" show-overflow-tooltip sortable>
          <template #default="{ row }">
            <span>{{ row.modelName }}</span>
            <el-tooltip v-if="row.fileExists === false" content="模型文件不存在，无法激活或用于预测" placement="top">
              <el-icon class="file-warn-icon">
                <WarningFilled />
              </el-icon>
            </el-tooltip>
            <el-tooltip v-if="credibilityWarnings(row).length" placement="top" :show-after="200">
              <template #content>
                <div class="risk-tip">
                  <div class="risk-tip-title">可信度警示（基于留出测试集）</div>
                  <div v-for="(w, i) in credibilityWarnings(row)" :key="i">· {{ w }}</div>
                </div>
              </template>
              <el-icon class="risk-warn-icon"><WarningFilled /></el-icon>
            </el-tooltip>
          </template>
        </el-table-column>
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
        <el-table-column label="激活" width="105" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.isActivated" type="success" size="small" effect="dark">激活中</el-tag>
            <el-button v-else-if="userStore.isAdmin && isActivatable(row)" type="success" link size="small" :icon="Star"
              @click="handleActivate(row)">设为激活</el-button>
            <el-tag v-else-if="isActivatable(row)" type="info" size="small" effect="plain">未激活</el-tag>
            <span v-else class="muted-text">—</span>
          </template>
        </el-table-column>
        <el-table-column label="启用状态" width="95" align="center" sortable
          :sort-method="(a, b) => (a.status || 0) - (b.status || 0)">
          <template #default="{ row }">
            <el-switch v-if="userStore.isAdmin" :model-value="row.status === 1" inline-prompt active-text="启"
              inactive-text="停" @change="handleStatusChange(row)" />
            <el-tag v-else :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="description" label="说明" min-width="220" show-overflow-tooltip />
        <el-table-column label="操作" width="80" align="center" fixed="right">
          <template #default="{ row }">
            <template v-if="userStore.isAdmin">
              <el-tooltip v-if="row.isActivated" content="当前线上激活模型不可删除" placement="top">
                <span class="disabled-btn-wrap">
                  <el-button :icon="Delete" circle size="small" disabled />
                </span>
              </el-tooltip>
              <el-tooltip v-else-if="row.referenced" content="该模型已被预测记录引用，无法删除，请改用停用" placement="top">
                <span class="disabled-btn-wrap">
                  <el-button type="danger" :icon="Delete" circle size="small" disabled />
                </span>
              </el-tooltip>
              <el-button v-else type="danger" :icon="Delete" circle size="small" @click="handleDelete(row)" />
            </template>
            <span v-else class="muted-text">—</span>
          </template>
        </el-table-column>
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
        <el-tooltip v-if="userStore.isAdmin"
          content="CODE / HISTORY / FUSION 三组特征在完全相同的数据、划分方式（默认 TIME_BASED）与随机种子下各训练一个 XGBoost 模型" placement="top">
          <el-button type="primary" plain :icon="DataAnalysis" :loading="comparing"
            @click="handleCompare">三组对比实验</el-button>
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
        <el-table-column label="激活" width="105" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.isActivated" type="success" size="small" effect="dark">激活中</el-tag>
            <el-tag v-else type="info" size="small" effect="plain">基线模型</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="启用状态" width="95" align="center">
          <template #default="{ row }">
            <el-switch v-if="userStore.isAdmin" :model-value="row.status === 1" inline-prompt active-text="启"
              inactive-text="停" @change="handleStatusChange(row)" />
            <el-tag v-else :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80" align="center">
          <template #default="{ row }">
            <template v-if="userStore.isAdmin">
              <el-tooltip v-if="row.referenced" content="该模型已被预测记录引用，无法删除，请改用停用" placement="top">
                <span class="disabled-btn-wrap">
                  <el-button type="danger" :icon="Delete" circle size="small" disabled />
                </span>
              </el-tooltip>
              <el-button v-else type="danger" :icon="Delete" circle size="small" @click="handleDelete(row)" />
            </template>
            <span v-else class="muted-text">—</span>
          </template>
        </el-table-column>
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
        <el-tooltip v-if="userStore.isAdmin"
          content="使用 microsoft/codebert-base 提取 Commit Message + 文件路径 + Diff 代码的 CLS 768 维语义向量，训练 LogisticRegression；与 XGBoost 使用完全相同的样本、标签与时间划分；首次运行需下载模型并批量编码，请耐心等待"
          placement="top">
          <el-button type="success" plain :icon="Connection" :loading="semanticTraining" @click="handleSemanticTrain">训练
            CodeBERT Baseline</el-button>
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
        <el-table-column label="激活" width="105" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.isActivated" type="success" size="small" effect="dark">激活中</el-tag>
            <el-tag v-else type="info" size="small" effect="plain">语义基线</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="启用状态" width="95" align="center">
          <template #default="{ row }">
            <el-switch v-if="userStore.isAdmin" :model-value="row.status === 1" inline-prompt active-text="启"
              inactive-text="停" @change="handleStatusChange(row)" />
            <el-tag v-else :type="row.status === 1 ? 'success' : 'info'" size="small">
              {{ row.status === 1 ? '启用' : '禁用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="80" align="center">
          <template #default="{ row }">
            <template v-if="userStore.isAdmin">
              <el-tooltip v-if="row.referenced" content="该模型已被预测记录引用，无法删除，请改用停用" placement="top">
                <span class="disabled-btn-wrap">
                  <el-button type="danger" :icon="Delete" circle size="small" disabled />
                </span>
              </el-tooltip>
              <el-button v-else type="danger" :icon="Delete" circle size="small" @click="handleDelete(row)" />
            </template>
            <span v-else class="muted-text">—</span>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无语义模型，点击右上角「训练 CodeBERT Baseline」生成（Embedding 会缓存，重复训练无需重新编码）" :image-size="70" />
        </template>
      </el-table>

      <div class="model-tip">
        <el-text type="info" size="small">
          输入 = Commit Message + 修改文件路径 + Git Diff 有效代码行（剥离 diff/index/@@ 等元信息，二进制文件不入模，超长自动截断）；向量策略固定 CLS 768
          维；模型文件与缓存不入库
        </el-text>
      </div>
    </div>

    <!-- Final Fusion 线上模型训练：确认样本统计 → 后台训练轮询 -->
    <el-dialog v-model="fusionDialogVisible" title="训练 Final Fusion 线上模型" width="660px" :close-on-click-modal="false"
      @closed="handleFusionDialogClosed">
      <!-- 阶段一：训练前样本统计与确认 -->
      <div v-if="fusionMode === 'confirm'" v-loading="fusionStatsLoading">
        <el-alert type="info" :closable="false" show-icon>
          <template #title>
            训练消费固定融合数据集 fusion_dataset.npz：15 维 JIT 缺陷特征 + 768 维 CodeBERT CLS
            语义向量 = 783 维，按固定时间划分训练，一次产出 Final Fusion-LR 与
            Final Fusion-XGBoost 两个候选；CodeBERT 编码已缓存，重训无需重新编码。
          </template>
        </el-alert>

        <div class="fusion-stats">
          <div class="fusion-stat fusion-stat-pos">
            <span class="fusion-stat-label">缺陷样本（正）</span>
            <b>{{ labelStats?.positive ?? '-' }}</b>
          </div>
          <div class="fusion-stat fusion-stat-neg">
            <span class="fusion-stat-label">正常样本（负）</span>
            <b>{{ labelStats?.negative ?? '-' }}</b>
          </div>
          <div class="fusion-stat fusion-stat-unlabeled">
            <span class="fusion-stat-label">未标注 Commit</span>
            <b>{{ labelStats?.unlabeled ?? '-' }}</b>
          </div>
        </div>

        <el-text size="small" type="info">
          已标注 {{ labelStats?.labeled ?? '-' }} / 共 {{ labelStats?.total ?? '-' }} 条 Commit；
          临时标签 {{ labelStats?.temporary ?? 0 }} 条不参与训练。
          实际训练样本量与正负分布以引擎固定融合数据集为准，启动时引擎会再次校验。
        </el-text>

        <el-alert type="warning" :closable="false" show-icon style="margin-top: 12px"
          title="训练 ≠ 上线：新模型注册后为未激活状态，需在列表中手动「设为激活」后，新发起的预测才会切换到新版本。" />
      </div>

      <!-- 阶段二：后台训练进度轮询 -->
      <div v-else>
        <el-steps v-if="fusionTask?.steps?.length" :active="fusionActiveStep" align-center finish-status="success"
          small>
          <el-step v-for="s in fusionTask.steps" :key="s.key" :title="s.label" :status="stepStatusOf(s.status)" />
        </el-steps>

        <el-progress :percentage="fusionTask?.percent ?? 0" :status="fusionProgressStatus" style="margin-top: 20px" />

        <div class="fusion-msg">
          <el-text size="small" type="info">
            {{ fusionTask?.message || '任务已提交，等待引擎响应…' }}
          </el-text>
        </div>

        <el-alert v-if="fusionTask?.status === 'SUCCESS'" type="success" :closable="false" show-icon
          style="margin-top: 12px">
          <template #title>
            新模型已注册：{{ fusionResultNames }}。请在列表中设为激活后，新发起的预测才会指向新版本。
          </template>
        </el-alert>
        <el-alert v-else-if="fusionTask?.status === 'FAILED'" type="error" :closable="false" show-icon
          style="margin-top: 12px">
          <template #title>
            训练失败{{ fusionTask.error ? '：' + fusionTask.error : '' }}
          </template>
        </el-alert>
      </div>

      <template #footer>
        <template v-if="fusionMode === 'confirm'">
          <el-button @click="fusionDialogVisible = false">取消</el-button>
          <el-button type="primary" :loading="fusionStarting" :disabled="fusionStatsLoading"
            @click="confirmFusionTrain">确认训练</el-button>
        </template>
        <template v-else>
          <el-button v-if="fusionFinished" type="primary" @click="fusionDialogVisible = false">完成</el-button>
          <el-button v-else @click="fusionDialogVisible = false">后台运行，关闭窗口</el-button>
        </template>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Connection,
  Cpu,
  DataAnalysis,
  Delete,
  MagicStick,
  Search,
  Star,
  WarningFilled
} from '@element-plus/icons-vue'
import {
  activateModel,
  deleteModel,
  disableModel,
  enableModel,
  getFusionTrainTask,
  getLabelStats,
  getModels,
  trainComparison,
  trainFinalFusion,
  trainModel,
  trainSemanticModel
} from '@/api/model'
import { useUserStore } from '@/stores/user'

const userStore = useUserStore()

/** 可被设为线上激活的模型范围（与后端 FusionModelResolver 口径一致） */
const ACTIVATABLE_CODES = ['FINAL_FUSION_LR', 'FINAL_FUSION_XGBOOST']

function isActivatable(row) {
  return row.modelType === 'FUSION' && ACTIVATABLE_CODES.includes(row.modelCode)
}

/**
 * 训练结果可信度警示（与后端激活门禁同一口径）：
 * 样本 <30 / F1 缺失或≈0 / 精确率或召回率为 0 / ROC-AUC <0.60。
 * 列表行内以橙色警示图标展示，激活时后端 412 门禁也会拦截要求二次确认。
 */
function credibilityWarnings(row) {
  const warnings = []
  if (row.trainSamples == null) {
    warnings.push('训练样本数缺失，无法评估可信度')
  } else if (Number(row.trainSamples) < 30) {
    warnings.push(`训练样本仅 ${row.trainSamples} 条（少于 30 条），指标波动可能很大`)
  }
  const f1 = Number(row.f1Score)
  if (row.f1Score == null) {
    warnings.push('缺少 F1 指标')
  } else if (f1 < 0.01) {
    warnings.push(`F1=${f1.toFixed(4)}，几乎无缺陷识别能力`)
  }
  if (row.precisionScore != null && Number(row.precisionScore) === 0) {
    warnings.push('精确率为 0，不会给出任何缺陷预警')
  }
  if (row.recallScore != null && Number(row.recallScore) === 0) {
    warnings.push('召回率为 0，无法识别任何缺陷样本')
  }
  if (row.rocAuc == null) {
    warnings.push('缺少 ROC-AUC 指标')
  } else if (Number(row.rocAuc) < 0.6) {
    warnings.push(`ROC-AUC=${Number(row.rocAuc).toFixed(4)}，区分度接近随机猜测`)
  }
  return warnings
}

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

/**
 * 设为激活（两段式确认）：
 * 1) 普通确认 → force=false 提交；
 * 2) 后端上线门禁返回 412（指标异常 / 样本过少）时，用返回的风险清单二次确认，
 *    用户仍坚持则 force=true 强制激活；其余错误走全局拦截器提示。
 */
async function handleActivate(row) {
  const name = `模型「${row.modelName} ${row.modelVersion ?? ''}」`
  try {
    await ElMessageBox.confirm(
      `确认将${name}设为线上激活模型？激活后新发起的预测将使用该模型。`,
      '激活确认',
      { type: 'warning', confirmButtonText: '设为激活', cancelButtonText: '取消' }
    )
  } catch {
    return
  }

  try {
    await activateModel(row.id, { force: false, silent: true })
    ElMessage.success('模型已激活')
    await loadModels()
    return
  } catch (error) {
    const status = error?.response?.status
    const payload = error?.response?.data
    const warnings = payload?.data?.warnings
    if (status === 412 && Array.isArray(warnings) && warnings.length) {
      try {
        await ElMessageBox.confirm(
          `${name}存在上线风险：\n\n${warnings.map((w) => '· ' + w).join('\n')}\n\n`
            + '指标在样本量不足时可能严重失真。确认仍要强制激活？',
          '上线门禁：模型可信度不足',
          {
            type: 'error',
            confirmButtonText: '了解风险，强制激活',
            cancelButtonText: '取消',
            customClass: 'activate-risk-confirm'
          }
        )
      } catch {
        return
      }
      try {
        await activateModel(row.id, { force: true })
        ElMessage.success('模型已强制激活')
        await loadModels()
      } catch {
        // 全局拦截器统一提示
      }
      return
    }
    ElMessage.error(payload?.message || '激活失败')
  }
}

/**
 * 启停开关：el-switch 为受控模式（model-value 绑定数据），
 * 先二次确认再调接口；失败由全局拦截器提示并重新拉取以回滚开关状态。
 */
async function handleStatusChange(row) {
  const enabling = row.status !== 1
  try {
    await ElMessageBox.confirm(
      enabling
        ? `确认启用模型「${row.modelName} ${row.modelVersion ?? ''}」？`
        : `确认停用模型「${row.modelName} ${row.modelVersion ?? ''}」？停用后该模型不再参与预测与默认解析。`,
      enabling ? '启用确认' : '停用确认',
      { type: 'warning', confirmButtonText: enabling ? '启用' : '停用', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    if (enabling) {
      await enableModel(row.id)
    } else {
      await disableModel(row.id)
    }
    ElMessage.success(enabling ? '模型已启用' : '模型已停用')
  } catch {
    // 失败原因（如停用当前激活模型）已由全局响应拦截器统一提示，不再向上抛出
  } finally {
    // 无论成功失败都重新拉取：成功同步状态，失败回滚开关（如停用当前激活模型被后端拒绝）
    await loadModels()
  }
}

/** 物理删除：二次确认；被引用 / 激活中由后端拒绝并给出原因 toast */
async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确认删除模型「${row.modelName} ${row.modelVersion ?? ''}」？删除后不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  try {
    await deleteModel(row.id)
    ElMessage.success('模型已删除')
  } catch {
    // 失败原因（被预测引用 / 当前激活）已由全局响应拦截器统一提示
    return
  }
  await loadModels()
}

// ---------------------------------------------------------------
// Final Fusion 线上模型 Web 化训练（确认统计 → 后台训练 → 轮询进度）
// ---------------------------------------------------------------

const FUSION_POLL_INTERVAL = 2500

const fusionDialogVisible = ref(false)
/** confirm=训练前确认页；running=后台训练进度页 */
const fusionMode = ref('confirm')
const fusionStatsLoading = ref(false)
const fusionStarting = ref(false)
const labelStats = ref(null)
const fusionTask = ref(null)
let fusionPollTimer = null
/** 轮询中的任务 id，用于关闭弹窗时判断是否提示"后台继续运行" */
let fusionPollingTaskId = null

const fusionFinished = computed(
  () => fusionTask.value?.status === 'SUCCESS' || fusionTask.value?.status === 'FAILED'
)

/** el-steps 的 active：当前 running 步骤下标；全部完成时等于步骤数 */
const fusionActiveStep = computed(() => {
  const steps = fusionTask.value?.steps
  if (!steps?.length) return 0
  if (fusionTask.value.status === 'SUCCESS') return steps.length
  const runningIdx = steps.findIndex((s) => s.status === 'running')
  return runningIdx >= 0 ? runningIdx : 0
})

const fusionProgressStatus = computed(() => {
  if (fusionTask.value?.status === 'SUCCESS') return 'success'
  if (fusionTask.value?.status === 'FAILED') return 'exception'
  return undefined
})

const fusionResultNames = computed(() => {
  const models = fusionTask.value?.result?.models
  if (!Array.isArray(models) || !models.length) return 'LR / XGBoost 新版本'
  return models
    .map((m) => `${m.modelName ?? m.modelCode} ${m.modelVersion ?? ''}`.trim())
    .join('、')
})

function stepStatusOf(status) {
  if (status === 'done') return 'finish'
  if (status === 'running') return 'process'
  return 'wait'
}

function stopFusionPolling() {
  if (fusionPollTimer) {
    clearInterval(fusionPollTimer)
    fusionPollTimer = null
  }
  fusionPollingTaskId = null
}

async function openFusionDialog() {
  fusionMode.value = 'confirm'
  labelStats.value = null
  fusionTask.value = null
  fusionDialogVisible.value = true
  fusionStatsLoading.value = true
  try {
    const res = await getLabelStats()
    labelStats.value = res.data
  } catch {
    // 统计加载失败原因已由全局拦截器提示；弹窗保持打开，用户可关闭后重试
  } finally {
    fusionStatsLoading.value = false
  }
}

async function pollFusionTask(taskId) {
  try {
    const res = await getFusionTrainTask(taskId)
    fusionTask.value = res.data
    if (fusionTask.value.status === 'SUCCESS') {
      stopFusionPolling()
      ElMessage.success('Final Fusion 训练完成，新模型已注册')
      await loadModels()
    } else if (fusionTask.value.status === 'FAILED') {
      stopFusionPolling()
    }
  } catch (error) {
    // 404 等终止性错误：停止轮询，避免无意义重试（轮询为 silent，无全局 toast）
    if (error?.response?.status === 404) {
      stopFusionPolling()
      fusionTask.value = {
        status: 'FAILED',
        percent: fusionTask.value?.percent ?? 0,
        message: '任务查询失败',
        error: '引擎上未找到该训练任务，可能已被清理或引擎已重启'
      }
    }
    // 网络抖动等其余错误：保留定时器，下一轮继续
  }
}

function startFusionPolling(taskId) {
  stopFusionPolling()
  fusionPollingTaskId = taskId
  pollFusionTask(taskId)
  fusionPollTimer = setInterval(() => pollFusionTask(taskId), FUSION_POLL_INTERVAL)
}

async function confirmFusionTrain() {
  if (fusionStarting.value) return
  fusionStarting.value = true
  try {
    const res = await trainFinalFusion()
    fusionMode.value = 'running'
    fusionTask.value = null
    startFusionPolling(res.data?.taskId)
  } catch (error) {
    // 引擎已有训练进行中（409）时，错误信息携带在途任务 id，直接接管轮询
    const msg = error?.response?.data?.message || ''
    const activeId = msg.match(/fusion_train_[A-Za-z0-9_]+/)?.[0]
    if (activeId) {
      fusionMode.value = 'running'
      fusionTask.value = null
      startFusionPolling(activeId)
      ElMessage.info('检测到已有训练任务进行中，已为你切换到该任务进度')
    }
    // 其余失败（预检不通过等）已由全局拦截器统一提示，停留在确认页
  } finally {
    fusionStarting.value = false
  }
}

/** 弹窗关闭动画结束后：停止前端轮询；未完成任务仍在引擎后台继续执行 */
function handleFusionDialogClosed() {
  const stillRunning =
    fusionPollingTaskId &&
    fusionTask.value &&
    !['SUCCESS', 'FAILED'].includes(fusionTask.value.status)
  stopFusionPolling()
  fusionMode.value = 'confirm'
  fusionTask.value = null
  labelStats.value = null
  if (stillRunning) {
    ElMessage.info('训练仍在引擎后台执行，稍后可刷新模型列表查看新注册的模型')
  }
}

onBeforeUnmount(stopFusionPolling)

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

.muted-text {
  color: var(--el-text-color-placeholder);
}

.file-warn-icon {
  margin-left: 4px;
  color: var(--el-color-danger);
  vertical-align: -2px;
}

.risk-warn-icon {
  margin-left: 4px;
  color: var(--el-color-warning);
  vertical-align: -2px;
  cursor: help;
}

.risk-tip-title {
  font-weight: 600;
  margin-bottom: 4px;
}

/* disabled 按钮不响应鼠标事件，包裹一层 span 才能让 tooltip 正常触发 */
.disabled-btn-wrap {
  display: inline-flex;
  cursor: not-allowed;
}

/* Final Fusion 训练弹窗：标签样本统计三卡片 */
.fusion-stats {
  display: flex;
  gap: 12px;
  margin: 16px 0;
}

.fusion-stat {
  flex: 1;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 6px;
  padding: 14px 8px;
  border: 1px solid var(--el-border-color-light);
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
}

.fusion-stat b {
  font-size: 24px;
  line-height: 1.2;
}

.fusion-stat-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.fusion-stat-pos b {
  color: var(--el-color-danger);
}

.fusion-stat-neg b {
  color: var(--el-color-success);
}

.fusion-stat-unlabeled b {
  color: var(--el-text-color-secondary);
}

.fusion-msg {
  margin-top: 10px;
  min-height: 20px;
}
</style>
