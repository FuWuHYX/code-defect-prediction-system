<template>
  <el-row :gutter="16" class="analysis-row">
    <!-- 阈值 → 混淆矩阵模拟 -->
    <el-col :xs="24" :lg="14">
      <div class="page-card chart-card analysis-card">
        <div class="page-card-head">
          <div class="chart-head__text">
            <div class="head-refresh" :class="{ 'is-loading': confusionLoading, 'is-disabled': !projectId }"
              :title="projectId ? '刷新混淆指标' : '请先选择项目'" @click="projectId && loadConfusion()">
              <el-icon :size="50" class="chart-title__icon chart-title__icon--green">
                <Histogram />
              </el-icon>
              <span class="head-refresh__badge">
                <el-icon :size="12">
                  <Refresh />
                </el-icon>
              </span>
            </div>
            <div class="chart-head__main">
              <span class="chart-title">缺陷阈值模拟（只读试算）</span>
              <p class="chart-subtitle">
                基于每个 Commit 最近一次成功预测与真实标签重算混淆矩阵，不重新推理、不改线上阈值
              </p>
            </div>
          </div>
          <el-select v-model="projectId" placeholder="选择项目" filterable style="width: 200px"
            @change="loadAll">
            <el-option v-for="p in projects" :key="p.id" :label="p.projectName" :value="p.id" />
          </el-select>
        </div>

        <template v-if="projectId">
          <div class="threshold-row">
            <span class="threshold-label">判定阈值</span>
            <el-slider v-model="threshold" class="threshold-slider" :min="0.01" :max="0.99"
              :step="0.01" :format-tooltip="(v) => v.toFixed(2)"
              @change="loadConfusion" />
            <el-input-number v-model="threshold" :min="0.01" :max="0.99" :step="0.01"
              :precision="2" size="small" style="width: 110px" @change="loadConfusion" />
          </div>

          <el-alert v-if="confusion && Number(confusion.sampleCount) < 30" type="warning"
            :closable="false" show-icon class="trust-alert"
            :title="`仅 ${confusion.sampleCount} 个已标注且已预测样本，指标波动可能很大，结论仅供参考`" />

          <div v-if="confusion" class="confusion-grid">
            <div class="cm-card tp"><b>{{ confusion.current.tp }}</b><span>TP 命中缺陷</span></div>
            <div class="cm-card fp"><b>{{ confusion.current.fp }}</b><span>FP 误报</span></div>
            <div class="cm-card fn"><b>{{ confusion.current.fn }}</b><span>FN 漏报</span></div>
            <div class="cm-card tn"><b>{{ confusion.current.tn }}</b><span>TN 正确放行</span></div>
          </div>

          <div v-if="confusion" class="metric-line">
            <span>精确率 <b :class="metricClass(confusion.current.precision)">{{ pct(confusion.current.precision) }}</b></span>
            <span>召回率 <b :class="metricClass(confusion.current.recall)">{{ pct(confusion.current.recall) }}</b></span>
            <span>特异度 <b>{{ pct(confusion.current.specificity) }}</b></span>
            <span>准确率 <b>{{ pct(confusion.current.accuracy) }}</b></span>
            <span>F1 <b :class="metricClass(confusion.current.f1)">{{ pct(confusion.current.f1) }}</b></span>
            <span class="muted-note">样本 {{ confusion.positiveCount }} 正 / {{ confusion.negativeCount }} 负</span>
          </div>

          <div v-if="confusion" ref="curveChartEl" class="analysis-chart" />
          <el-skeleton v-else-if="confusionLoading" animated :rows="8" class="chart-skeleton" />
          <el-empty v-else-if="confusionError" :image-size="70" :description="confusionError" />
        </template>
        <el-empty v-else description="请选择项目查看阈值模拟" :image-size="80" />
      </div>
    </el-col>

    <!-- 全局 SHAP 汇总 -->
    <el-col :xs="24" :lg="10">
      <div class="page-card chart-card analysis-card">
        <div class="page-card-head">
          <div class="chart-head__text">
            <div class="head-refresh" :class="{ 'is-loading': shapLoading, 'is-disabled': !projectId }"
              :title="projectId ? '刷新全局 SHAP' : '请先选择项目'" @click="projectId && loadShap()">
              <el-icon :size="50" class="chart-title__icon chart-title__icon--purple">
                <DataAnalysis />
              </el-icon>
              <span class="head-refresh__badge">
                <el-icon :size="12">
                  <Refresh />
                </el-icon>
              </span>
            </div>
            <div class="chart-head__main">
              <span class="chart-title">全局 SHAP 特征贡献</span>
              <p class="chart-subtitle">
                按特征聚合平均绝对贡献，颜色表示平均作用方向
              </p>
            </div>
          </div>
          <el-switch v-model="onlyLabeled" inline-prompt active-text="仅已标注"
            inactive-text="全部" @change="() => projectId && loadShap()" />
        </div>

        <template v-if="projectId">
          <el-alert v-if="shap && Number(shap.commitCount) < 30" type="warning"
            :closable="false" show-icon class="trust-alert"
            :title="`全局 SHAP 仅覆盖 ${shap.commitCount} 个 Commit 预测，样本不足时排名可能不稳定`" />
          <div v-if="shap" ref="shapChartEl" class="analysis-chart shap-chart" />
          <el-skeleton v-else-if="shapLoading" animated :rows="8" class="chart-skeleton" />
          <el-empty v-else-if="shapError" :image-size="70" :description="shapError" />
        </template>
        <el-empty v-else description="选择项目后展示全局 SHAP" :image-size="80" />
      </div>
    </el-col>
  </el-row>
</template>

<script setup>
import * as echarts from 'echarts'
import { nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { DataAnalysis, Histogram, Refresh } from '@element-plus/icons-vue'
import { getProjectList } from '@/api/project'
import { getConfusionMetrics, getGlobalShap } from '@/api/analysis'

const projects = ref([])
const projectId = ref(null)
const threshold = ref(0.5)
const onlyLabeled = ref(true)

const confusion = ref(null)
const confusionLoading = ref(false)
const confusionError = ref('')
const shap = ref(null)
const shapLoading = ref(false)
const shapError = ref('')

const curveChartEl = ref(null)
const shapChartEl = ref(null)
let curveChart = null
let shapChart = null

function pct(v) {
  return v == null ? '--' : `${(Number(v) * 100).toFixed(1)}%`
}

function metricClass(v) {
  if (v == null) return ''
  const n = Number(v)
  if (n < 0.3) return 'metric-bad'
  if (n < 0.6) return 'metric-warn'
  return 'metric-good'
}

async function loadProjects() {
  try {
    const res = await getProjectList({ page: 1, size: 100 })
    projects.value = res.data?.records || []
  } catch {
    projects.value = []
  }
}

async function loadConfusion() {
  if (!projectId.value) return
  confusionLoading.value = true
  confusionError.value = ''
  try {
    const res = await getConfusionMetrics({
      projectId: projectId.value,
      threshold: Number(threshold.value.toFixed(2))
    })
    confusion.value = res.data
    await nextTick()
    renderCurveChart()
  } catch (e) {
    confusion.value = null
    curveChart?.dispose()
    curveChart = null
    confusionError.value = e?.response?.status === 404
      ? (e.response.data?.message || '缺少可评估样本（需已标注提交且存在成功预测）')
      : (e?.response?.data?.message || '混淆指标加载失败')
  } finally {
    confusionLoading.value = false
  }
}

async function loadShap() {
  if (!projectId.value) return
  shapLoading.value = true
  shapError.value = ''
  try {
    const res = await getGlobalShap({
      projectId: projectId.value,
      topN: 16,
      onlyLabeled: onlyLabeled.value
    })
    shap.value = res.data
    await nextTick()
    renderShapChart()
  } catch (e) {
    shap.value = null
    shapChart?.dispose()
    shapChart = null
    shapError.value = e?.response?.status === 404
      ? (e.response.data?.message || '暂无 SHAP 数据（需先执行融合预测）')
      : (e?.response?.data?.message || '全局 SHAP 加载失败')
  } finally {
    shapLoading.value = false
  }
}

function loadAll() {
  confusion.value = null
  shap.value = null
  loadConfusion()
  loadShap()
}

function renderCurveChart() {
  if (!curveChartEl.value || !confusion.value?.curve) return
  if (!curveChart || curveChart.getDom() !== curveChartEl.value) {
    curveChart?.dispose()
    curveChart = echarts.init(curveChartEl.value)
  }
  const curve = confusion.value.curve
  const t = Number(confusion.value.currentThreshold)
  curveChart.setOption({
    tooltip: { trigger: 'axis', valueFormatter: (v) => `${(Number(v) * 100).toFixed(1)}%` },
    legend: {
      bottom: 0, icon: 'roundRect', itemGap: 24,
      textStyle: { fontSize: 12.5, color: '#4e5969' },
      data: ['精确率', '召回率', 'F1', '特异度']
    },
    grid: { left: 48, right: 20, top: 24, bottom: 44 },
    xAxis: {
      type: 'category',
      data: curve.map((i) => i.threshold),
      name: '阈值',
      axisLabel: { color: '#86909c', fontSize: 10, interval: 2 },
      axisLine: { lineStyle: { color: '#e5e6eb' } }
    },
    yAxis: {
      type: 'value', min: 0, max: 1,
      axisLabel: { color: '#86909c', formatter: (v) => `${v * 100}%` },
      splitLine: { lineStyle: { color: '#f2f3f5' } }
    },
    series: [
      { name: '精确率', type: 'line', smooth: true, showSymbol: false,
        data: curve.map((i) => i.precision), itemStyle: { color: '#0064FA' } },
      { name: '召回率', type: 'line', smooth: true, showSymbol: false,
        data: curve.map((i) => i.recall), itemStyle: { color: '#F53F3F' } },
      { name: 'F1', type: 'line', smooth: true, showSymbol: false, lineStyle: { width: 3 },
        data: curve.map((i) => i.f1), itemStyle: { color: '#722ED1' },
        markLine: {
          symbol: 'none', silent: true,
          lineStyle: { color: '#ff7d00', type: 'dashed' },
          label: { formatter: `当前 ${t.toFixed(2)}`, color: '#ff7d00' },
          data: [{ xAxis: t.toFixed(2) }]
        } },
      { name: '特异度', type: 'line', smooth: true, showSymbol: false,
        data: curve.map((i) => i.specificity), itemStyle: { color: '#00B42A' } }
    ]
  })
}

function renderShapChart() {
  if (!shapChartEl.value || !shap.value?.features?.length) return
  if (!shapChart || shapChart.getDom() !== shapChartEl.value) {
    shapChart?.dispose()
    shapChart = echarts.init(shapChartEl.value)
  }
  // ECharts 类目轴从下往上排，反转一次让最大贡献在顶部
  const features = [...shap.value.features].reverse()
  shapChart.setOption({
    tooltip: {
      trigger: 'axis', axisPointer: { type: 'shadow' },
      formatter: (params) => {
        const p = params[0]
        const f = features[p.dataIndex]
        return `${f.displayName}<br/>平均绝对贡献：${Number(f.meanAbs).toFixed(4)}`
          + `<br/>有向均值：${Number(f.meanSigned).toFixed(4)}`
          + `<br/>正向作用占比：${(Number(f.positiveRatio) * 100).toFixed(1)}%`
          + `<br/>样本数：${f.sampleCount}`
      }
    },
    grid: { left: 8, right: 28, top: 10, bottom: 24, containLabel: true },
    xAxis: {
      type: 'value',
      axisLabel: { color: '#86909c' },
      splitLine: { lineStyle: { color: '#f2f3f5' } }
    },
    yAxis: {
      type: 'category',
      data: features.map((f) => f.displayName),
      axisLabel: { color: '#4e5969', fontSize: 11, width: 130, overflow: 'truncate' },
      axisLine: { lineStyle: { color: '#e5e6eb' } }
    },
    series: [{
      type: 'bar',
      barMaxWidth: 16,
      data: features.map((f) => ({
        value: f.meanAbs,
        // 平均作用方向偏正 = 抬升缺陷概率（红），偏负 = 抑制（绿）
        itemStyle: {
          color: Number(f.meanSigned) >= 0 ? '#F53F3F' : '#00B42A',
          borderRadius: [0, 4, 4, 0]
        }
      })),
      label: {
        show: true, position: 'right', fontSize: 10, color: '#86909c',
        formatter: (p) => Number(p.value).toFixed(3)
      }
    }]
  })
}

function handleResize() {
  curveChart?.resize()
  shapChart?.resize()
}

onMounted(async () => {
  await loadProjects()
  window.addEventListener('resize', handleResize)
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  curveChart?.dispose()
  shapChart?.dispose()
  curveChart = null
  shapChart = null
})
</script>

<style scoped>
.analysis-card {
  height: 100%;
}

/* 卡片头部与「风险等级分布 / 最近预测趋势」保持同款布局 */
.page-card-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
}

.chart-head__text {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
}

.chart-head__main {
  min-width: 0;
}

.chart-title {
  display: block;
  font-size: 15px;
  font-weight: 600;
  color: #1d2129;
  line-height: 18px;
}

.chart-title__icon {
  flex-shrink: 0;
  color: #0064fa;
}

.chart-title__icon--green {
  color: #00b42a;
}

.chart-title__icon--purple {
  color: #722ed1;
}

.chart-subtitle {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: #86909c;
}

/* 左上角图标热区刷新：悬停浮现角标，加载时旋转 */
.head-refresh {
  position: relative;
  flex-shrink: 0;
  width: 50px;
  height: 50px;
  border-radius: 10px;
  cursor: pointer;
}

.head-refresh .chart-title__icon {
  transition: transform 0.15s ease;
}

.head-refresh:active .chart-title__icon {
  transform: scale(0.9);
}

.head-refresh__badge {
  position: absolute;
  right: -5px;
  bottom: -5px;
  width: 20px;
  height: 20px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  background: #ffffff;
  border: 1px solid #d9e6ff;
  color: #0064fa;
  box-shadow: 0 2px 6px rgba(0, 80, 200, 0.18);
  opacity: 0;
  transform: scale(0.6);
  transition: opacity 0.18s ease, transform 0.18s ease;
  pointer-events: none;
}

.head-refresh:hover .head-refresh__badge,
.head-refresh.is-loading .head-refresh__badge {
  opacity: 1;
  transform: scale(1);
}

.head-refresh.is-loading {
  cursor: wait;
}

.head-refresh.is-loading .head-refresh__badge .el-icon {
  animation: head-refresh-spin 0.8s linear infinite;
}

.head-refresh.is-disabled {
  cursor: not-allowed;
  opacity: 0.55;
}

@keyframes head-refresh-spin {
  to {
    transform: rotate(360deg);
  }
}

.threshold-row {
  display: flex;
  align-items: center;
  gap: 14px;
  margin: 4px 0 12px;
}

.threshold-label {
  flex-shrink: 0;
  font-size: 13px;
  font-weight: 600;
  color: #4e5969;
}

.threshold-slider {
  flex: 1;
}

.trust-alert {
  margin-bottom: 12px;
}

.confusion-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  margin-bottom: 12px;
}

.cm-card {
  padding: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  text-align: center;
  background: var(--el-fill-color-blank);
}

.cm-card b {
  display: block;
  font-size: 24px;
  line-height: 1.2;
}

.cm-card span {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.cm-card.tp b {
  color: #00b42a;
}

.cm-card.fp b {
  color: #ff7d00;
}

.cm-card.fn b {
  color: #f53f3f;
}

.cm-card.tn b {
  color: #0064fa;
}

.metric-line {
  display: flex;
  flex-wrap: wrap;
  gap: 16px;
  margin-bottom: 8px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.metric-line b {
  margin-left: 4px;
}

.muted-note {
  color: var(--el-text-color-secondary) !important;
  font-size: 12px;
}

.metric-good {
  color: #00b42a;
}

.metric-warn {
  color: #ff7d00;
}

.metric-bad {
  color: #f53f3f;
}

.analysis-chart {
  width: 100%;
  height: 280px;
}

.shap-chart {
  height: 420px;
}

.chart-skeleton {
  padding: 10px 4px;
}

@media (max-width: 900px) {
  .confusion-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
