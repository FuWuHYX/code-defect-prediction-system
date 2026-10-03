<template>
  <div class="page-container">
    <el-alert v-if="!activeCommitId" type="warning" :closable="false" show-icon
      title="未指定 Commit，请输入 commit_info 主键 ID 发起预测，或从 Commit 详情页进入" class="page-alert" />

    <!-- 越权访问他人 Commit（403）/ Commit 不存在（404）的兜底结果页 -->
    <AccessResult v-if="accessError" :type="accessError" />

    <div v-if="!accessError" class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">Final Fusion 缺陷预测</span>
        <div>
          <el-input v-if="!routeCommitId" v-model.number="manualCommitId" placeholder="输入 Commit ID"
            style="width: 160px; margin-right: 8px" clearable />
          <el-button type="primary" :icon="Refresh" :loading="predicting" :disabled="!activeCommitId"
            @click="handlePredict">
            {{ prediction ? '重新预测' : '发起预测' }}
          </el-button>
          <!-- LLM 未配置时置灰并说明；预测与 SHAP 不依赖该可选增强 -->
          <el-tooltip v-if="llmLoaded && !llmConfigured" placement="top"
            content="AI 自然语言解释为可选增强，需管理员配置 LLM 服务">
            <span class="disabled-btn-wrap">
              <el-button :icon="View" disabled>AI 解释</el-button>
            </span>
          </el-tooltip>
          <el-button v-else :icon="View"
            :disabled="!activeCommitId || !prediction || prediction.predictionStatus !== 'SUCCESS'"
            @click="goExplanation">
            AI 解释
          </el-button>
        </div>
      </div>

      <el-alert v-if="llmLoaded && !llmConfigured" type="info" :closable="false" show-icon
        title="AI 自然语言解释为可选增强，需管理员配置 LLM 服务；不影响缺陷预测与 SHAP 分析"
        class="page-alert" />

      <el-skeleton v-if="loading" :rows="3" animated />

      <el-alert v-else-if="loadError" :title="loadError" type="info" :closable="false" show-icon class="page-alert" />

      <template v-else-if="prediction">
        <el-alert v-if="prediction.predictionStatus === 'FAILED'" type="error" :closable="false" show-icon
          :title="`预测失败：${prediction.errorMessage || '未知错误'}`" class="page-alert" />
        <el-descriptions :column="3" border>
          <el-descriptions-item label="Commit ID">{{ prediction.commitId }}</el-descriptions-item>
          <el-descriptions-item label="预测模型">
            {{ prediction.modelName }}（{{ prediction.modelCode }} {{ prediction.modelVersion }}）
          </el-descriptions-item>
          <el-descriptions-item label="预测时间">{{ prediction.updateTime }}</el-descriptions-item>
          <el-descriptions-item label="预测标签">
            <el-tag v-if="prediction.predictionStatus === 'SUCCESS'"
              :type="prediction.predictionLabel === 1 ? 'danger' : 'success'">
              {{ prediction.predictionLabel === 1 ? '缺陷' : '正常' }}
            </el-tag>
            <span v-else>--</span>
          </el-descriptions-item>
          <el-descriptions-item label="缺陷概率">
            <span v-if="prediction.predictionStatus === 'SUCCESS'">
              {{ formatPercent(prediction.defectProbability) }}
            </span>
            <span v-else>--</span>
          </el-descriptions-item>
          <el-descriptions-item label="风险等级">
            <RiskTag :level="prediction.riskLevel" />
          </el-descriptions-item>
          <el-descriptions-item label="推理耗时">
            {{ prediction.inferenceTimeMs != null ? prediction.inferenceTimeMs + ' ms' : '--' }}
          </el-descriptions-item>
          <el-descriptions-item label="SHAP 状态">
            <el-tag :type="shapStatusMeta.type" size="small">{{ shapStatusMeta.text }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="正常概率">
            <span v-if="prediction.predictionStatus === 'SUCCESS'">
              {{ formatPercent(prediction.normalProbability) }}
            </span>
            <span v-else>--</span>
          </el-descriptions-item>
        </el-descriptions>
      </template>
    </div>

    <div v-if="!accessError && prediction && prediction.predictionStatus === 'SUCCESS'" class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">SHAP Top {{ shap?.topN || 10 }} 特征贡献</span>
        <el-tag size="small" type="info">
          {{ shap?.explainerType || '--' }} · 单位 {{ shap?.valueUnit || 'LOG_ODDS' }}
        </el-tag>
      </div>

      <el-alert v-if="shapLoadError" :title="shapLoadError" type="warning" :closable="false" show-icon
        class="page-alert" />

      <template v-else-if="shap">
        <el-table :data="shap.contributions" size="small" stripe>
          <el-table-column label="排名" prop="rank" width="70" align="center" sortable />
          <el-table-column prop="featureDisplayName" min-width="210" sortable>
            <template #header>
              JIT 缺陷特征（15 维）
              <el-tooltip placement="top">
                <template #content>JIT 缺陷特征（15 维 = 5 维代码特征 CODE + 10 维变更行为特征 HISTORY）</template>
                <el-icon class="th-tip-icon"><InfoFilled /></el-icon>
              </el-tooltip>
            </template>
            <template #default="{ row }">
              <span v-if="featureGroupOf(row.featureName)"
                :class="featureGroupOf(row.featureName) === 'CODE' ? 'feat-code' : 'feat-history'">
                {{ featureGroupOf(row.featureName) }}
              </span>
              {{ row.featureDisplayName }}
              <span class="muted">（{{ row.featureName }}）</span>
            </template>
          </el-table-column>
          <el-table-column label="特征值" prop="featureValue" width="110" align="right" sortable />
          <el-table-column label="SHAP 贡献" prop="shapValue" width="120" align="right" sortable>
            <template #default="{ row }">
              <span :class="shapContributionMeta(row.contribution).cls">
                {{ formatSigned(row.shapValue) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="方向" prop="contribution" width="90" align="center" sortable>
            <template #default="{ row }">
              <el-tag :type="shapContributionMeta(row.contribution).type" size="small">
                {{ shapContributionMeta(row.contribution).text }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>

        <el-descriptions :column="2" border class="semantic-box">
          <el-descriptions-item label="CodeBERT 语义贡献（768维聚合）">
            <span :class="semanticMeta.cls">{{ formatSigned(shap.semanticTotalContribution) }}</span>
            <el-tag :type="semanticMeta.type" size="small" style="margin-left: 8px">
              {{ semanticMeta.text }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="基准值 / 预测值（log-odds）">
            {{ formatSigned(shap.baseValue) }} / {{ formatSigned(shap.predictionValue) }}
          </el-descriptions-item>
        </el-descriptions>
      </template>
    </div>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { InfoFilled, Refresh, View } from '@element-plus/icons-vue'
import RiskTag from '@/components/RiskTag.vue'
import AccessResult from '@/components/AccessResult.vue'
import { getLatestPrediction, getPredictionShap, predictCommit } from '@/api/prediction'
import { shapContributionMeta, shapDirectionMeta } from '@/utils/dict'
import { useLlmHealth } from '@/composables/useLlmHealth'

const route = useRoute()
const router = useRouter()

// LLM 可选增强开关（引擎 /health 的 llm_configured）
const { llmConfigured, llmLoaded, refreshLlmHealth } = useLlmHealth()
onMounted(refreshLlmHealth)

const routeCommitId = computed(() => route.params.commitId || '')
const manualCommitId = ref(null)
const activeCommitId = computed(() => routeCommitId.value || manualCommitId.value)

/**
 * 15 维 JIT 特征分组（与引擎 app/schemas/model_schema.py FEATURE_NAMES 对齐）：
 * CODE 5 维 = la/ld/lt/complexity/method_count；HISTORY 10 维 = nf/nd/ns/entropy/nuc/age/ndev/exp/rexp/sexp。
 * CodeBERT 语义聚合项不属于 JIT 15 维，返回空串不打组标。
 */
const CODE_FEATURES = ['la', 'ld', 'lt', 'complexity', 'method_count']
function featureGroupOf(featureName) {
  const name = String(featureName || '').toLowerCase()
  if (CODE_FEATURES.includes(name)) return 'CODE'
  if (name === 'codebert_semantic_total') return ''
  return 'HISTORY'
}

const loading = ref(false)
const predicting = ref(false)
const prediction = ref(null)
const loadError = ref('')
// 按 ID 加载失败的兜底态：'' 正常 | 'forbidden' 403 无权限 | 'notFound' 404 不存在
const accessError = ref('')
const shap = ref(null)
const shapLoadError = ref('')

const shapStatusMeta = computed(() => {
  const map = {
    SUCCESS: { type: 'success', text: '已生成' },
    FAILED: { type: 'warning', text: '解释失败' },
    NOT_GENERATED: { type: 'info', text: '未生成' }
  }
  return map[prediction.value?.shapStatus] || { type: 'info', text: '--' }
})

const semanticMeta = computed(() => {
  const meta = shapDirectionMeta(shap.value?.semanticTotalContribution)
  return meta.text === '--' ? { ...meta, text: '--' } : { ...meta, text: `语义${meta.text}` }
})

function formatPercent(v) {
  if (v == null) return '--'
  return `${(Number(v) * 100).toFixed(2)}%`
}

function formatSigned(v) {
  if (v == null) return '--'
  return Number(v).toFixed(4)
}

async function loadAll(commitId) {
  if (!commitId) return
  loading.value = true
  loadError.value = ''
  shapLoadError.value = ''
  accessError.value = ''
  prediction.value = null
  shap.value = null
  try {
    const res = await getLatestPrediction(commitId)
    if (res.code === 200 && res.data) {
      prediction.value = res.data
      if (res.data.predictionStatus === 'SUCCESS' && res.data.shapStatus === 'SUCCESS') {
        await loadShap(commitId)
      } else if (res.data.predictionStatus === 'SUCCESS') {
        // 预测成功但无 SHAP：明确告知原因，不静默留空表
        shapLoadError.value = shapUnavailableMessage(res.data)
      }
    } else {
      loadError.value = res.message || '暂无预测结果'
    }
  } catch (e) {
    // 403/404 属于资源访问问题，渲染兜底结果页；其余按「暂无预测结果」处理
    const status = e?.response?.status
    if (status === 403 || status === 404) {
      accessError.value = status === 403 ? 'forbidden' : 'notFound'
    } else {
      loadError.value = '暂无预测结果，点击「发起预测」开始'
    }
  } finally {
    loading.value = false
  }
}

/** SHAP 不可用时给出可区分的具体原因（FAILED=引擎计算失败 / 其它=尚未生成） */
function shapUnavailableMessage(pred) {
  return pred?.shapStatus === 'FAILED'
    ? 'SHAP 解释计算失败（引擎侧计算异常），预测结果仍然有效；可重新发起预测以重试生成解释'
    : 'SHAP 解释尚未生成，可重新发起预测生成解释'
}

async function loadShap(commitId) {
  try {
    const res = await getPredictionShap(commitId, 10)
    if (res.code === 200 && res.data) {
      shap.value = res.data
    } else {
      shapLoadError.value = res.message || 'SHAP 解释未生成'
    }
  } catch (e) {
    // 按 HTTP 状态区分原因，避免所有失败统一归因为「查询失败」
    const status = e?.response?.status
    const serverMessage = e?.response?.data?.message
    if (status === 403) {
      shapLoadError.value = serverMessage || '无权限查看该 Commit 的 SHAP 解释'
    } else if (status === 404) {
      shapLoadError.value = serverMessage || 'SHAP 解释未生成，请先完成一次成功预测'
    } else if (status >= 500) {
      shapLoadError.value = serverMessage || 'SHAP 解释查询失败（服务端异常），请稍后重试'
    } else {
      shapLoadError.value = serverMessage || 'SHAP 解释查询失败，请检查网络后重试'
    }
  }
}

async function handlePredict() {
  const commitId = activeCommitId.value
  if (!commitId) {
    ElMessage.warning('请先输入 Commit ID')
    return
  }
  predicting.value = true
  try {
    const res = await predictCommit(commitId, 10)
    if (res.code === 200 && res.data) {
      prediction.value = res.data
      loadError.value = ''
      ElMessage.success('预测完成并已落库')
      if (res.data.shapStatus === 'SUCCESS') {
        await loadShap(commitId)
      } else if (res.data.predictionStatus === 'SUCCESS') {
        shapLoadError.value = shapUnavailableMessage(res.data)
      }
    }
  } catch (e) {
    // 失败也已落 FAILED 记录，刷新一次展示
    await loadAll(commitId)
  } finally {
    predicting.value = false
  }
}

function goExplanation() {
  router.push({ name: 'Explanation', params: { commitId: activeCommitId.value } })
}

watch(routeCommitId, (v) => {
  if (v) {
    loadAll(v)
  } else {
    // 从 /prediction/:id 切回 /prediction 时清空残留展示，避免误读上一 Commit 的结果
    manualCommitId.value = null
    prediction.value = null
    shap.value = null
    loadError.value = ''
    shapLoadError.value = ''
    accessError.value = ''
  }
}, { immediate: true })
</script>

<style scoped>
.page-alert {
  margin-bottom: 16px;
}

/* disabled 按钮不响应鼠标事件，包裹一层 span 才能让 tooltip 正常触发 */
.disabled-btn-wrap {
  display: inline-flex;
  cursor: not-allowed;
}

.semantic-box {
  margin-top: 14px;
}

.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}

/* 表头口径提示图标 */
.th-tip-icon {
  margin-left: 4px;
  vertical-align: -2px;
  color: var(--el-color-info);
  cursor: help;
}

/* JIT 15 维行内分组标签：CODE 蓝 / HISTORY 青 */
.feat-code,
.feat-history {
  display: inline-block;
  margin-right: 6px;
  padding: 0 5px;
  border-radius: 4px;
  font-size: 11px;
  line-height: 18px;
  font-weight: 600;
}

.feat-code {
  color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.feat-history {
  color: var(--el-color-success);
  background: var(--el-color-success-light-9);
}

.risk-pos {
  color: var(--el-color-danger);
  font-weight: 600;
}

.risk-neg {
  color: var(--el-color-success);
  font-weight: 600;
}

.risk-neutral {
  color: var(--el-text-color-secondary);
  font-weight: 600;
}
</style>
