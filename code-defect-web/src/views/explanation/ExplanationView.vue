<template>
  <div class="explain-page">
    <!-- 第一层：页头 -->
    <header class="explain-header">
      <div>
        <h2 class="explain-title">可解释分析</h2>
        <p class="explain-subtitle">SHAP 特征贡献与 AI 辅助风险解读（最终结论以 Final Fusion 模型为准）</p>
      </div>
    </header>

    <el-alert v-if="!activeCommitId" type="warning" :closable="false" show-icon
      title="未指定 Commit，请输入 Commit ID 查询 SHAP 解释，或从预测结果页进入" class="page-alert" />

    <!-- 越权访问他人 Commit（403）/ Commit 不存在（404）的兜底结果页 -->
    <AccessResult v-if="accessError" :type="accessError" />

    <!-- SHAP 特征贡献 -->
    <section v-if="!accessError" class="page-card">
      <div class="page-card-header">
        <span class="page-card-title">SHAP 特征贡献（Final Fusion）</span>
        <div class="shap-tools">
          <template v-if="!routeCommitId">
            <el-input v-model.number="manualInput" placeholder="输入 Commit ID" class="commit-input"
              clearable @keyup.enter="applyManualId" />
            <el-button type="primary" :icon="Search" :disabled="!manualInput"
              @click="applyManualId">查询</el-button>
          </template>
          <el-radio-group v-model="topN" size="small" @change="reload">
            <el-radio-button :label="5">Top 5</el-radio-button>
            <el-radio-button :label="10">Top 10</el-radio-button>
            <el-radio-button :label="15">Top 15</el-radio-button>
          </el-radio-group>
        </div>
      </div>

      <el-skeleton v-if="loading" :rows="5" animated />
      <el-alert v-else-if="errorMessage" :title="errorMessage" type="info" :closable="false" show-icon />

      <template v-else-if="shap">
        <!-- 关键指标条（均来自真实 SHAP 响应，缺陷概率 CountUp） -->
        <div class="shap-metrics">
          <div class="shap-metric">
            <span class="shap-metric__label">缺陷概率</span>
            <span class="shap-metric__value" :class="probClass(shap.defectProbability)">
              {{ probDisplay }}<em v-if="hasProb" class="shap-metric__unit">%</em>
            </span>
          </div>
          <div class="shap-metric">
            <span class="shap-metric__label">基准值</span>
            <span class="shap-metric__value">{{ formatSigned(shap.baseValue) }}</span>
          </div>
          <div class="shap-metric">
            <span class="shap-metric__label">预测值（log-odds）</span>
            <span class="shap-metric__value">{{ formatSigned(shap.predictionValue) }}</span>
          </div>
          <div class="shap-metric">
            <span class="shap-metric__label">语义贡献（768 维聚合）</span>
            <span class="shap-metric__value" :class="semanticValueClass">
              {{ formatSigned(shap.semanticTotalContribution) }}
            </span>
          </div>
        </div>

        <el-descriptions :column="3" border class="meta-box">
          <el-descriptions-item label="模型">
            {{ shap.modelName }}（{{ shap.modelCode }} {{ shap.modelVersion }}）
          </el-descriptions-item>
          <el-descriptions-item label="解释器">{{ shap.explainerType }}</el-descriptions-item>
          <el-descriptions-item label="单位">{{ shap.valueUnit }}</el-descriptions-item>
        </el-descriptions>

        <el-table :data="shap.contributions" size="small" stripe class="shap-table">
          <el-table-column label="排名" prop="rank" width="70" align="center" sortable />
          <el-table-column prop="featureDisplayName" min-width="220" sortable>
            <template #header>
              JIT 缺陷特征（15 维）
              <el-tooltip placement="top">
                <template #content>JIT 缺陷特征（15 维 = 5 维代码特征 CODE + 10 维变更行为特征 HISTORY）</template>
                <el-icon class="th-tip-icon"><InfoFilled /></el-icon>
              </el-tooltip>
            </template>
            <template #default="{ row }">
              <span :class="featureGroupOf(row.featureName) === 'CODE' ? 'feat-code' : 'feat-history'">
                {{ featureGroupOf(row.featureName) === 'CODE' ? 'CODE' : 'HISTORY' }}
              </span>
              {{ row.featureDisplayName }}
              <span class="muted">（{{ row.featureName }}）</span>
            </template>
          </el-table-column>
          <el-table-column label="特征值" prop="featureValue" width="120" align="right" sortable />
          <el-table-column label="SHAP 贡献" prop="shapValue" width="140" align="right" sortable>
            <template #default="{ row }">
              <span :class="shapContributionMeta(row.contribution).cls">
                {{ formatSigned(row.shapValue) }}
              </span>
            </template>
          </el-table-column>
          <el-table-column label="方向" prop="contribution" width="110" align="center" sortable>
            <template #default="{ row }">
              <span class="dir-pill" :class="`is-${shapContributionMeta(row.contribution).type}`">
                {{ shapContributionMeta(row.contribution).text }}
              </span>
            </template>
          </el-table-column>
        </el-table>

        <div class="semantic-note">
          <el-icon :size="15" class="semantic-note__icon">
            <InfoFilled />
          </el-icon>
          <div>
            <p class="semantic-note__title">
              CodeBERT 语义部分（768 维聚合成 1 项）：{{ formatSigned(shap.semanticTotalContribution) }}
            </p>
            <p class="semantic-note__desc">
              {{ semanticText }}；SHAP 正值增加缺陷风险（增风险），负值降低缺陷风险（降风险），约为 0 记为中性。768 个 embedding 维度不逐维展示。
            </p>
          </div>
        </div>
      </template>
    </section>

    <!-- AI 风险分析（LLM 仅负责解释与建议，最终分类以 Final Fusion 为准） -->
    <section v-if="!accessError" class="page-card ai-card">
      <div class="page-card-header">
        <span class="page-card-title">
          AI 风险分析
          <span class="title-chip">辅助分析</span>
        </span>
        <div class="ai-actions">
          <span class="status-pill" :class="`is-${statusMeta.tone}`">
            <i v-if="statusMeta.tone === 'success'" class="pill-dot pill-dot--breath" />
            {{ statusMeta.text }}
          </span>
          <span v-if="explanation.llmProvider" class="muted llm-meta">
            {{ explanation.llmProvider }} / {{ explanation.llmModel }}
          </span>
          <el-tooltip v-if="llmLoaded && !llmConfigured" placement="top"
            content="AI 自然语言解释为可选增强，需管理员配置 LLM 服务">
            <span class="disabled-btn-wrap">
              <el-button type="primary" size="default" class="btn-shiny" disabled>
                {{ explanation.status === 'SUCCESS' ? '重新生成 AI 解释' : '生成 AI 解释' }}
              </el-button>
            </span>
          </el-tooltip>
          <el-button v-else type="primary" size="default" class="btn-shiny" :loading="generating"
            :disabled="!hasSuccessfulPrediction" @click="generate">
            {{ generating
              ? '生成中…'
              : explanation.status === 'SUCCESS'
                ? '重新生成 AI 解释'
                : '生成 AI 解释' }}
          </el-button>
        </div>
      </div>

      <!-- LLM 可选增强未配置：仅 info 提示并置灰按钮，不影响 SHAP 分析 -->
      <el-alert v-if="llmLoaded && !llmConfigured && !generating && explanation.status !== 'SUCCESS'"
        type="info" :closable="false" show-icon class="ai-optional-alert"
        title="AI 自然语言解释为可选增强，需管理员配置 LLM 服务；不影响缺陷预测与 SHAP 分析" />

      <!-- 前置：必须先有成功预测 -->
      <el-alert v-else-if="!hasSuccessfulPrediction && !generating" type="info" :closable="false" show-icon
        title="请先在预测页完成一次成功的 Final Fusion 预测，再生成 AI 解释" />

      <!-- 生成中 -->
      <el-skeleton v-else-if="generating" :rows="6" animated class="ai-loading" />

      <!-- 失败：展示后端持久化的实际错误，允许重新生成 -->
      <template v-else-if="explanation.status === 'FAILED'">
        <el-alert type="error" :closable="false" show-icon title="AI 解释生成失败"
          :description="explanation.error || 'LLM 服务暂时不可用或返回解析失败，原有预测结果不受影响。'" />
        <div class="retry-box">
          <el-button type="primary" size="small" class="btn-shiny" @click="generate">重新生成</el-button>
        </div>
      </template>

      <!-- 成功 -->
      <template v-else-if="explanation.status === 'SUCCESS'">
        <!-- LLM 不可用时引擎以本地规则兜底生成解释，显式标注避免误认为真实大模型输出 -->
        <el-alert v-if="isFallbackExplanation" type="warning" :closable="false" show-icon class="ai-optional-alert"
          title="当前解释由本地规则引擎兜底生成（LLM 服务未配置或调用失败），非大模型输出，仅供参考" />

        <!-- 最终预测结论（以 Final Fusion 为准，LLM 不参与分类） -->
        <div class="conclusion-strip">
          <i class="conclusion-dot" :class="prediction.predictionLabel === 1 ? 'is-danger' : 'is-safe'" />
          <span class="strip-label">Final Fusion 预测结论</span>
          <span class="conclusion-pill" :class="prediction.predictionLabel === 1 ? 'is-danger' : 'is-safe'">
            {{ prediction.predictionLabel === 1 ? '预测有缺陷' : '预测无缺陷' }}
          </span>
          <span class="conclusion-pill" :class="riskTone(prediction.riskLevel)">
            风险等级：{{ prediction.riskLevel || '--' }}
          </span>
          <span class="conclusion-pill is-info">缺陷概率：{{ formatPercent(prediction.defectProbability) }}</span>
        </div>

        <div class="ai-section">
          <div class="ai-section-title">变更概述</div>
          <p class="ai-text">
            {{ summaryTyped }}<span v-if="summaryTyping" class="type-caret" aria-hidden="true" />
            <template v-if="!summaryTyped && !summaryTyping">模型未返回变更概述</template>
          </p>
        </div>

        <div class="ai-section">
          <div class="ai-section-title">风险原因分析</div>
          <div v-if="prediction.riskReason || reasonTyping" class="warn-box">
            <el-icon :size="16" class="warn-box__icon">
              <WarningFilled />
            </el-icon>
            <div>
              <p class="warn-box__text">
                {{ reasonTyped }}<span v-if="reasonTyping" class="type-caret" aria-hidden="true" />
              </p>
              <p class="warn-box__foot">以上为结合真实 Diff 与 SHAP 结果的可能性分析，不代表代码一定存在缺陷。</p>
            </div>
          </div>
          <span v-else class="muted">模型未返回风险原因分析</span>
        </div>

        <div class="ai-section">
          <div class="ai-section-title">可能缺陷类型</div>
          <div v-if="explanation.defectType.length" class="tag-list">
            <span v-for="(item, i) in explanation.defectType" :key="`dt-${i}`" class="semi-tag semi-tag--danger">
              {{ item }}
            </span>
          </div>
          <span v-else class="muted">模型未给出明确的缺陷类型</span>
        </div>

        <div class="ai-section">
          <div class="ai-section-title">重点风险代码</div>
          <template v-if="explanation.riskCode.length">
            <pre v-for="(item, i) in explanation.riskCode" :key="`rc-${i}`" class="risk-code">{{ item }}</pre>
          </template>
          <span v-else class="muted">模型未定位到具体风险代码片段</span>
        </div>
      </template>

      <!-- 未生成 -->
      <el-empty v-else description="尚未生成 AI 解释" :image-size="84">
        <div class="empty-hint">需先存在成功的 Final Fusion 预测结果</div>
      </el-empty>
    </section>

    <el-row v-if="!accessError" :gutter="16">
      <el-col :xs="24" :lg="12">
        <div class="page-card suggest-card">
          <div class="page-card-header">
            <span class="page-card-title">修改建议</span>
          </div>
          <template v-if="generating">
            <el-skeleton :rows="4" animated />
          </template>
          <ol v-else-if="explanation.status === 'SUCCESS' && explanation.modifySuggestion.length" class="suggest-list">
            <li v-for="(item, i) in explanation.modifySuggestion" :key="`ms-${i}`">
              <span class="suggest-index">{{ i + 1 }}</span>
              <span>{{ item }}</span>
            </li>
          </ol>
          <el-empty v-else :image-size="64" description="生成 AI 解释后展示修改建议" />
        </div>
      </el-col>
      <el-col :xs="24" :lg="12">
        <div class="page-card suggest-card">
          <div class="page-card-header">
            <span class="page-card-title">测试建议</span>
          </div>
          <template v-if="generating">
            <el-skeleton :rows="4" animated />
          </template>
          <ol v-else-if="explanation.status === 'SUCCESS' && explanation.testSuggestion.length" class="suggest-list">
            <li v-for="(item, i) in explanation.testSuggestion" :key="`ts-${i}`">
              <span class="suggest-index">{{ i + 1 }}</span>
              <span>{{ item }}</span>
            </li>
          </ol>
          <el-empty v-else :image-size="64" description="生成 AI 解释后展示测试建议" />
        </div>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { InfoFilled, Search, WarningFilled } from '@element-plus/icons-vue'
import AccessResult from '@/components/AccessResult.vue'
import { generateExplanation, getLatestPrediction, getPredictionShap } from '@/api/prediction'
import { shapContributionMeta, shapDirectionMeta } from '@/utils/dict'
import { useCountUp } from '@/composables/useCountUp'
import { useTypewriter } from '@/composables/useTypewriter'
import { useLlmHealth } from '@/composables/useLlmHealth'

const route = useRoute()

// LLM 可选增强开关（引擎 /health 的 llm_configured）
const { llmConfigured, llmLoaded, refreshLlmHealth } = useLlmHealth()
onMounted(refreshLlmHealth)

const routeCommitId = computed(() => route.params.commitId || '')
// manualInput 为输入框草稿，manualCommitId 为已点「查询」生效的 Commit ID；
// 二者分离，避免每次击键都触发查询
const manualInput = ref(null)
const manualCommitId = ref(null)
const activeCommitId = computed(() => routeCommitId.value || manualCommitId.value)

function applyManualId() {
  const id = Number(manualInput.value)
  if (!Number.isFinite(id) || id <= 0) {
    ElMessage.warning('请输入有效的 Commit ID')
    return
  }
  // 相同 ID 重复点击不重复请求
  if (manualCommitId.value === id) {
    reload()
    return
  }
  manualCommitId.value = id
}

const topN = ref(10)
const loading = ref(false)
const generating = ref(false)
const shap = ref(null)
const prediction = ref(null)
const errorMessage = ref('')
// 按 ID 加载失败的兜底态：'' 正常 | 'forbidden' 403 无权限 | 'notFound' 404 不存在
const accessError = ref('')

const hasSuccessfulPrediction = computed(
  () => prediction.value?.predictionStatus === 'SUCCESS'
)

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

/** LLM 解释视图状态：NOT_GENERATED / SUCCESS / FAILED + 六段内容 */
const explanation = computed(() => {
  const p = prediction.value || {}
  const toList = (v) => (Array.isArray(v) ? v : [])
  return {
    status: p.explanationStatus || 'NOT_GENERATED',
    error: p.explanationError || '',
    llmProvider: p.llmProvider || '',
    llmModel: p.llmModel || '',
    defectType: toList(p.defectType),
    riskCode: toList(p.riskCode),
    modifySuggestion: toList(p.modifySuggestion),
    testSuggestion: toList(p.testSuggestion)
  }
})

/** 本地规则兜底解释：引擎在 LLM 未配置/调用失败时以 provider=local-fallback 生成 */
const isFallbackExplanation = computed(
  () => explanation.value.status === 'SUCCESS' && explanation.value.llmProvider === 'local-fallback'
)

/** 解释状态标签：NOT_GENERATED/GENERATING/SUCCESS/FAILED → 未生成/生成中/生成成功/生成失败 */
const statusMeta = computed(() => {
  if (generating.value) return { tone: 'warning', text: '生成中' }
  const map = {
    SUCCESS: { tone: 'success', text: '生成成功' },
    FAILED: { tone: 'danger', text: '生成失败' },
    NOT_GENERATED: { tone: 'info', text: '未生成' }
  }
  return map[explanation.value.status] || { tone: 'info', text: '未生成' }
})

const semanticText = computed(() => {
  const v = shap.value?.semanticTotalContribution
  if (v == null) return ''
  const meta = shapDirectionMeta(v)
  if (meta.text === '中性') return '语义信息整体为中性（不显著增加或降低缺陷风险）'
  return meta.text === '增风险' ? '语义信息整体增加缺陷风险' : '语义信息整体降低缺陷风险'
})

const semanticValueClass = computed(() => {
  const v = shap.value?.semanticTotalContribution
  if (v == null) return ''
  const meta = shapDirectionMeta(v)
  if (meta.text === '增风险') return 'is-danger-text'
  if (meta.text === '降风险') return 'is-safe-text'
  return ''
})

/* ---------------- 缺陷概率 CountUp（真实数据） ---------------- */
const hasProb = computed(() => shap.value?.defectProbability != null)
const probPercentSource = computed(() =>
  hasProb.value ? Number(shap.value.defectProbability) * 100 : null
)
const { display: probDisplay } = useCountUp(probPercentSource, { decimals: 2, fallback: '--' })

/* ---------------- AI 文本打字机（仅真实 API 文本，SUCCESS 时播放） ---------------- */
const { displayed: summaryTyped, typing: summaryTyping } = useTypewriter(
  () => (explanation.value.status === 'SUCCESS' ? prediction.value?.changeSummary || '' : '')
)
const { displayed: reasonTyped, typing: reasonTyping } = useTypewriter(
  () => (explanation.value.status === 'SUCCESS' ? prediction.value?.riskReason || '' : '')
)

function formatSigned(v) {
  if (v == null) return '--'
  return Number(v).toFixed(4)
}

function formatPercent(v) {
  if (v == null) return '--'
  return `${(Number(v) * 100).toFixed(2)}%`
}

function probClass(v) {
  if (v == null) return ''
  const p = Number(v)
  if (p >= 0.67) return 'is-danger-text'
  if (p >= 0.34) return 'is-warning-text'
  return 'is-safe-text'
}

function riskTone(level) {
  if (level === 'HIGH' || level === 'CRITICAL') return 'is-danger'
  if (level === 'MEDIUM') return 'is-warning'
  return 'is-safe'
}

async function loadPrediction(seq) {
  const commitId = activeCommitId.value
  if (!commitId) {
    prediction.value = null
    return
  }
  try {
    const res = await getLatestPrediction(commitId)
    // 过期请求不写入，避免慢响应覆盖新查询
    if (seq != null && seq !== loadSeq) return
    prediction.value = res.code === 200 && res.data ? res.data : null
  } catch (e) {
    if (seq != null && seq !== loadSeq) return
    prediction.value = null
  }
}

// 查询序号：每次 reload 递增；响应返回时若已不是最新序号则丢弃，
// 避免慢响应覆盖新查询（切换 commit / topN 竞态）
let loadSeq = 0

async function reload() {
  const commitId = activeCommitId.value
  if (!commitId) return
  const seq = ++loadSeq
  loading.value = true
  errorMessage.value = ''
  accessError.value = ''
  shap.value = null
  prediction.value = null
  try {
    // SHAP 与预测结果（含解释状态）并行加载，互不阻塞
    const [shapSettled] = await Promise.allSettled([
      getPredictionShap(commitId, topN.value),
      loadPrediction(seq)
    ])
    // 期间已发起更新的查询：丢弃本次过期响应，避免覆盖新数据
    if (seq !== loadSeq) return
    if (shapSettled.status === 'fulfilled') {
      const res = shapSettled.value
      if (res && res.code === 200 && res.data) {
        shap.value = res.data
      } else {
        errorMessage.value = res?.message || '暂无 SHAP 结果，请先完成一次成功预测'
      }
    } else {
      // 403/404 属于资源访问问题，渲染兜底结果页；其余按「暂无 SHAP 结果」处理
      const status = shapSettled.reason?.response?.status
      if (status === 403 || status === 404) {
        accessError.value = status === 403 ? 'forbidden' : 'notFound'
      } else {
        errorMessage.value =
          shapSettled.reason?.message || '暂无 SHAP 结果，请先完成一次成功预测'
      }
    }
  } finally {
    // 仅最新一次查询负责收尾 loading，避免旧请求提前关掉新查询的加载态
    if (seq === loadSeq) {
      loading.value = false
    }
  }
}

async function generate() {
  const commitId = activeCommitId.value
  if (!commitId || generating.value || !hasSuccessfulPrediction.value) return
  generating.value = true
  try {
    const res = await generateExplanation(commitId, topN.value)
    if (res.code === 200 && res.data) {
      prediction.value = res.data
      ElMessage.success('AI 解释生成完成')
    } else {
      await loadPrediction()
    }
  } catch (e) {
    // 后端已在独立事务落 explanation_status=FAILED，重新拉取以展示失败原因
    await loadPrediction()
  } finally {
    generating.value = false
  }
}

watch([routeCommitId, activeCommitId], () => {
  if (activeCommitId.value) {
    reload()
  } else {
    // 从 /explanation/:id 切回 /explanation 时清空输入草稿与残留展示
    manualInput.value = null
    manualCommitId.value = null
    shap.value = null
    prediction.value = null
    errorMessage.value = ''
    accessError.value = ''
  }
}, { immediate: true })
</script>

<style scoped>
.explain-page {
  display: flex;
  flex-direction: column;
}

.explain-header {
  margin: 0 0 16px;
}

.explain-title {
  margin: 0 0 4px;
  font-size: 19px;
  font-weight: 600;
  color: #1d2129;
}

.explain-subtitle {
  margin: 0;
  font-size: 12.5px;
  color: #86909c;
}

.page-alert {
  margin-bottom: 16px;
}

.shap-tools {
  display: flex;
  align-items: center;
  gap: 8px;
}

.commit-input {
  width: 150px;
}

/* SHAP 关键指标条 */
.shap-metrics {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.shap-metric {
  padding: 12px 14px;
  background: #f7f8fa;
  border: 1px solid #f2f3f5;
  border-radius: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.shap-metric__label {
  font-size: 12px;
  color: #86909c;
}

.shap-metric__value {
  font-size: 20px;
  font-weight: 700;
  color: #1d2129;
  font-variant-numeric: tabular-nums;
}

.shap-metric__unit {
  font-style: normal;
  font-size: 12px;
  font-weight: 400;
  color: #86909c;
  margin-left: 2px;
}

.is-danger-text {
  color: #f53f3f;
}

.is-warning-text {
  color: #ff7d00;
}

.is-safe-text {
  color: #00b42a;
}

.meta-box {
  margin-bottom: 14px;
}

.shap-table {
  margin-bottom: 4px;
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

.muted {
  color: #86909c;
  font-size: 12px;
}

/* 语义说明条 */
.semantic-note {
  display: flex;
  gap: 10px;
  margin-top: 14px;
  padding: 12px 14px;
  background: #e8f3ff;
  border-radius: 8px;
}

.semantic-note__icon {
  color: #0064fa;
  margin-top: 2px;
  flex-shrink: 0;
}

.semantic-note__title {
  margin: 0 0 4px;
  font-size: 13px;
  font-weight: 600;
  color: #1d2129;
}

.semantic-note__desc {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
  color: #4e5969;
}

/* SHAP 方向胶囊 */
.dir-pill {
  display: inline-block;
  padding: 2px 10px;
  border-radius: 999px;
  font-size: 12px;
  line-height: 18px;
}

.dir-pill.is-danger {
  background: #ffece8;
  color: #f53f3f;
}

.dir-pill.is-success {
  background: #e8ffea;
  color: #00b42a;
}

.dir-pill.is-info {
  background: #f2f3f5;
  color: #4e5969;
}

/* AI 风险分析 */
.ai-card {
  margin-top: 16px;
}

.title-chip {
  margin-left: 8px;
  padding: 1px 8px;
  font-size: 11px;
  font-weight: 400;
  color: #4e5969;
  background: #f2f3f5;
  border-radius: 999px;
  vertical-align: 2px;
}

.ai-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.llm-meta {
  white-space: nowrap;
}

.ai-loading {
  padding: 8px 4px;
}

.ai-optional-alert {
  margin-bottom: 14px;
}

/* disabled 按钮不响应鼠标事件，包裹一层 span 才能让 tooltip 正常触发 */
.disabled-btn-wrap {
  display: inline-flex;
  cursor: not-allowed;
}

.retry-box {
  margin-top: 14px;
}

/* 状态胶囊 + 呼吸灯 */
.status-pill {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 24px;
  padding: 0 12px;
  border-radius: 999px;
  font-size: 12px;
}

.status-pill.is-success {
  color: #00b42a;
  background: #e8ffea;
}

.status-pill.is-danger {
  color: #f53f3f;
  background: #ffece8;
}

.status-pill.is-warning {
  color: #ff7d00;
  background: #fff7e8;
}

.status-pill.is-info {
  color: #4e5969;
  background: #f2f3f5;
}

.pill-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: currentColor;
}

.pill-dot--breath {
  background: #00b42a;
  animation: pill-breath 2s ease-out infinite;
}

@keyframes pill-breath {
  0% {
    box-shadow: 0 0 0 0 rgba(0, 180, 42, 0.5);
  }

  70% {
    box-shadow: 0 0 0 5px rgba(0, 180, 42, 0);
  }

  100% {
    box-shadow: 0 0 0 0 rgba(0, 180, 42, 0);
  }
}

/* Shiny 扫光按钮（极轻、不高频） */
.btn-shiny {
  border-radius: 6px;
  position: relative;
  overflow: hidden;
  box-shadow: 0 4px 12px rgba(0, 100, 250, 0.2);
}

.btn-shiny:not(.is-disabled):not(.is-loading)::after {
  content: '';
  position: absolute;
  top: 0;
  left: -70%;
  width: 45%;
  height: 100%;
  background: linear-gradient(100deg, transparent, rgba(255, 255, 255, 0.45), transparent);
  transform: skewX(-20deg);
  animation: btn-shine 3.6s ease-in-out infinite;
  pointer-events: none;
}

@keyframes btn-shine {

  0%,
  55% {
    left: -70%;
  }

  100% {
    left: 135%;
  }
}

/* 结论条 */
.conclusion-strip {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  padding: 12px 14px;
  margin-bottom: 18px;
  background: #f7f8fa;
  border: 1px solid #f2f3f5;
  border-radius: 8px;
}

.conclusion-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.conclusion-dot.is-danger {
  background: #f53f3f;
  animation: dot-danger 1.8s ease-out infinite;
}

.conclusion-dot.is-safe {
  background: #00b42a;
}

@keyframes dot-danger {
  0% {
    box-shadow: 0 0 0 0 rgba(245, 63, 63, 0.45);
  }

  70% {
    box-shadow: 0 0 0 6px rgba(245, 63, 63, 0);
  }

  100% {
    box-shadow: 0 0 0 0 rgba(245, 63, 63, 0);
  }
}

.strip-label {
  font-size: 13px;
  color: #4e5969;
  font-weight: 600;
  margin-right: 2px;
}

.conclusion-pill {
  padding: 2px 12px;
  border-radius: 999px;
  font-size: 12px;
}

.conclusion-pill.is-danger {
  color: #f53f3f;
  background: #ffece8;
}

.conclusion-pill.is-safe {
  color: #00b42a;
  background: #e8ffea;
}

.conclusion-pill.is-warning {
  color: #ff7d00;
  background: #fff7e8;
}

.conclusion-pill.is-info {
  color: #0064fa;
  background: #e8f3ff;
}

.ai-section {
  margin-bottom: 18px;
}

.ai-section:last-child {
  margin-bottom: 0;
}

.ai-section-title {
  font-size: 14px;
  font-weight: 600;
  color: #1d2129;
  margin-bottom: 8px;
  padding-left: 8px;
  border-left: 3px solid #0064fa;
}

.ai-text {
  margin: 0;
  font-size: 13px;
  line-height: 1.9;
  color: #4e5969;
  white-space: pre-wrap;
  word-break: break-word;
  min-height: 1.6em;
}

.type-caret {
  display: inline-block;
  width: 7px;
  height: 14px;
  margin-left: 2px;
  vertical-align: -2px;
  background: #0064fa;
  animation: caret-blink 0.9s steps(1) infinite;
}

@keyframes caret-blink {

  0%,
  50% {
    opacity: 1;
  }

  51%,
  100% {
    opacity: 0;
  }
}

/* 风险原因轻提示盒 */
.warn-box {
  display: flex;
  gap: 10px;
  padding: 12px 14px;
  background: #fff7e8;
  border: 1px solid #ffe4ba;
  border-radius: 8px;
}

.warn-box__icon {
  color: #ff7d00;
  margin-top: 2px;
  flex-shrink: 0;
}

.warn-box__text {
  margin: 0;
  font-size: 13px;
  line-height: 1.8;
  color: #7a4a00;
  white-space: pre-wrap;
  word-break: break-word;
}

.warn-box__foot {
  margin: 6px 0 0;
  font-size: 12px;
  color: #b88417;
}

.tag-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.semi-tag {
  padding: 3px 12px;
  border-radius: 999px;
  font-size: 12px;
}

.semi-tag--danger {
  background: #ffece8;
  color: #f53f3f;
}

.risk-code {
  margin: 0 0 8px;
  padding: 10px 12px;
  background: #fafafa;
  border: 1px solid #f2f3f5;
  border-left: 3px solid #f53f3f;
  border-radius: 6px;
  font-family: 'JetBrains Mono', Consolas, 'Courier New', monospace;
  font-size: 12px;
  line-height: 1.6;
  color: #cb2634;
  white-space: pre-wrap;
  word-break: break-all;
  overflow-x: auto;
}

/* 修改 / 测试建议 */
.suggest-card {
  min-height: 200px;
}

.suggest-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.suggest-list li {
  display: flex;
  gap: 10px;
  align-items: flex-start;
  font-size: 13px;
  line-height: 1.7;
  color: #4e5969;
}

.suggest-index {
  flex-shrink: 0;
  width: 20px;
  height: 20px;
  margin-top: 1px;
  border-radius: 50%;
  background: #e8f3ff;
  color: #0064fa;
  font-size: 12px;
  font-weight: 600;
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.empty-hint {
  margin-top: 2px;
  font-size: 12px;
  color: #86909c;
}

@media (max-width: 767px) {
  .shap-tools {
    width: 100%;
    justify-content: flex-start;
  }

  .ai-actions {
    gap: 8px;
  }
}
</style>
