<template>
  <div class="page-container">
    <el-alert v-if="!activeCommitId" type="warning" :closable="false" show-icon
      title="未指定 Commit，请输入 commit_info 主键 ID 发起预测，或从 Commit 详情页进入" class="page-alert" />

    <div class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">Final Fusion 缺陷预测</span>
        <div>
          <el-input v-if="!routeCommitId" v-model.number="manualCommitId" placeholder="输入 Commit ID"
            style="width: 160px; margin-right: 8px" clearable />
          <el-button type="primary" :icon="Refresh" :loading="predicting" :disabled="!activeCommitId"
            @click="handlePredict">
            {{ prediction ? '重新预测' : '发起预测' }}
          </el-button>
          <el-button :icon="View"
            :disabled="!activeCommitId || !prediction || prediction.predictionStatus !== 'SUCCESS'"
            @click="goExplanation">
            AI 解释
          </el-button>
        </div>
      </div>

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

    <div v-if="prediction && prediction.predictionStatus === 'SUCCESS'" class="page-card">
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
          <el-table-column label="特征" prop="featureDisplayName" min-width="170" sortable>
            <template #default="{ row }">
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
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { Refresh, View } from '@element-plus/icons-vue'
import RiskTag from '@/components/RiskTag.vue'
import { getLatestPrediction, getPredictionShap, predictCommit } from '@/api/prediction'
import { shapContributionMeta, shapDirectionMeta } from '@/utils/dict'

const route = useRoute()
const router = useRouter()

const routeCommitId = computed(() => route.params.commitId || '')
const manualCommitId = ref(null)
const activeCommitId = computed(() => routeCommitId.value || manualCommitId.value)

const loading = ref(false)
const predicting = ref(false)
const prediction = ref(null)
const loadError = ref('')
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
  prediction.value = null
  shap.value = null
  try {
    const res = await getLatestPrediction(commitId)
    if (res.code === 200 && res.data) {
      prediction.value = res.data
      if (res.data.predictionStatus === 'SUCCESS' && res.data.shapStatus === 'SUCCESS') {
        await loadShap(commitId)
      }
    } else {
      loadError.value = res.message || '暂无预测结果'
    }
  } catch (e) {
    loadError.value = '暂无预测结果，点击「发起预测」开始'
  } finally {
    loading.value = false
  }
}

async function loadShap(commitId) {
  try {
    const res = await getPredictionShap(commitId, 10)
    if (res.code === 200 && res.data) {
      shap.value = res.data
    } else {
      shapLoadError.value = res.message || 'SHAP 结果不可用'
    }
  } catch (e) {
    shapLoadError.value = 'SHAP 结果查询失败'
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
  }
}, { immediate: true })
</script>

<style scoped>
.page-alert {
  margin-bottom: 16px;
}

.semantic-box {
  margin-top: 14px;
}

.muted {
  color: var(--el-text-color-secondary);
  font-size: 12px;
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
