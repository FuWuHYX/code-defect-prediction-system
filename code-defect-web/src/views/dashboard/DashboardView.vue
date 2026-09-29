<template>
  <div class="dashboard-page">
    <!-- 第一层：数据概览大面板（标题 + 服务状态卡，背景图通铺） -->
    <section class="dash-panel">
      <div class="dash-panel__head">
        <div class="dash-hero__body">
          <h2 class="dash-title">数据概览</h2>
          <p class="dash-subtitle">全面掌握系统运行状态、预测统计与项目风险分布，助力代码质量持续提升</p>
        </div>
        <div class="dash-hero__actions">
          <el-button v-if="userStore.isAdmin" class="dash-hero__btn dash-hero__btn--primary"
            @click="serviceDialogVisible = true">
            <el-icon>
              <Tools />
            </el-icon>
            <span>服务管理</span>
          </el-button>
          <el-button class="dash-hero__btn" :loading="checking" @click="refreshServices()">
            <el-icon v-if="!checking">
              <Refresh />
            </el-icon>
            <span>{{ checking ? '检测中…' : '检测服务状态' }}</span>
          </el-button>
        </div>
      </div>

      <!-- 服务状态卡片（Web 前端 / Spring Boot 后端 / AI 引擎） -->
      <div class="service-grid">
        <div v-for="item in serviceRows" :key="item.key" class="service-card page-card-flat">
          <div class="service-card__head">
            <span class="service-card__icon" :style="{ background: item.tintBg }">
              <!-- Spring Boot：官方图标（本地 SVG 资源）；其余卡片用 Element 图标 -->
              <img v-if="item.key === 'backend'" :src="springBootIcon" width="29" height="29" alt="Spring Boot" />
              <el-icon v-else :size="26" :style="{ color: item.tint }">
                <component :is="item.icon" />
              </el-icon>
            </span>
            <div class="service-card__meta">
              <span class="service-card__name">{{ item.label }}</span>
              <span class="service-card__desc">
                <span v-for="(line, idx) in item.desc" :key="idx" class="service-card__desc-line">{{ line }}</span>
              </span>
            </div>
            <span class="service-card__badge" :class="statusBadgeClass(item.status)">
              {{ statusText(item.status) }}
            </span>
          </div>
          <svg class="service-card__spark" viewBox="0 0 220 44" preserveAspectRatio="none" aria-hidden="true">
            <defs>
              <linearGradient :id="`spark-fill-${item.key}`" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" :stop-color="sparkColor(item.status, item.key)" stop-opacity="0.26" />
                <stop offset="100%" :stop-color="sparkColor(item.status, item.key)" stop-opacity="0.02" />
              </linearGradient>
            </defs>
            <g v-if="item.status === 'UP'" class="spark-flow">
              <path :d="sparkArea(item.status)" :fill="`url(#spark-fill-${item.key})`" stroke="none" />
              <path :d="sparkArea(item.status)" :fill="`url(#spark-fill-${item.key})`" stroke="none"
                transform="translate(220 0)" />
              <path :d="sparkPath(item.status, item.key)" :stroke="sparkColor(item.status, item.key)" stroke-width="2.5"
                fill="none" stroke-linecap="round" />
              <path :d="sparkPath(item.status, item.key)" :stroke="sparkColor(item.status, item.key)" stroke-width="2.5"
                fill="none" stroke-linecap="round" transform="translate(220 0)" />
            </g>
            <g v-else-if="item.status === 'DOWN'" class="spark-ecg">
              <!-- 底层虚线：整条心电波形全覆盖 -->
              <path class="spark-ecg__track" :d="SPARK_DOWN" :stroke="sparkColor(item.status, item.key)" fill="none"
                stroke-width="2" stroke-linecap="round" stroke-linejoin="round" pathLength="100" />
              <!-- 上层实线：沿虚线从无到有，只扫描一半后归零 -->
              <path class="spark-ecg__scan" :d="SPARK_DOWN" :stroke="sparkColor(item.status, item.key)" fill="none"
                stroke-width="3" stroke-linecap="round" stroke-linejoin="round" pathLength="100" />
            </g>
            <path v-else class="spark-checking" :d="SPARK_CHECKING" :stroke="sparkColor(item.status, item.key)"
              stroke-width="2.5" fill="none" stroke-linecap="round" />
          </svg>
        </div>
      </div>
    </section>

    <!-- 第二层：统计指标（真实数据库聚合 + CountUp） -->
    <section v-if="overviewLoading" class="metric-grid">
      <div v-for="n in 7" :key="n" class="metric-skeleton page-card-flat">
        <el-skeleton animated>
          <template #template>
            <div class="sk-row">
              <el-skeleton-item variant="circle" style="width: 40px; height: 40px" />
              <div style="flex: 1">
                <el-skeleton-item variant="h3" style="width: 55%" />
                <el-skeleton-item variant="text" style="width: 80%; margin-top: 8px" />
              </div>
            </div>
          </template>
        </el-skeleton>
      </div>
    </section>
    <section v-else class="metric-grid">
      <MetricCard v-for="item in metrics" :key="item.title" :title="item.title" :value="item.value"
        :numeric="item.numeric" :decimals="item.decimals" :suffix="item.suffix" :icon="item.icon" :color="item.color" />
    </section>

    <!-- 第三层：风险分布 + 预测趋势 -->
    <el-row :gutter="16" class="chart-row">
      <el-col :xs="24" :lg="13">
        <div class="page-card chart-card">
          <div class="page-card-head">
            <div class="chart-head__text">
              <div class="head-refresh" :class="{ 'is-loading': overviewLoading }" title="刷新风险分布数据"
                @click="loadOverview">
                <el-icon :size="50" class="chart-title__icon">
                  <PieChart />
                </el-icon>
                <span class="head-refresh__badge">
                  <el-icon :size="12">
                    <Refresh />
                  </el-icon>
                </span>
              </div>
              <div class="chart-head__main">
                <span class="chart-title">风险等级分布</span>
                <p class="chart-subtitle">基于当前模型对 Commit 的预测结果统计</p>
              </div>
            </div>
            <span v-if="overview?.defaultModel" class="head-chip">
              <el-icon :size="12">
                <Box />
              </el-icon>
              {{ overview.defaultModel.modelCode }} {{ overview.defaultModel.modelVersion }}
            </span>
          </div>
          <div v-if="hasRiskData" ref="riskChartEl" class="chart-box" />
          <el-skeleton v-else-if="overviewLoading" animated :rows="6" class="chart-skeleton" />
          <el-empty v-else :image-size="76" description="暂无预测数据" />
        </div>
      </el-col>
      <el-col :xs="24" :lg="11">
        <div class="page-card chart-card">
          <div class="page-card-head">
            <div class="chart-head__text">
              <div class="head-refresh" :class="{ 'is-loading': loadingTrend }" title="刷新预测趋势数据" @click="loadTrend">
                <el-icon :size="50" class="chart-title__icon chart-title__icon--cyan">
                  <DataLine />
                </el-icon>
                <span class="head-refresh__badge">
                  <el-icon :size="12">
                    <Refresh />
                  </el-icon>
                </span>
              </div>
              <div class="chart-head__main">
                <span class="chart-title">最近预测趋势</span>
                <p class="chart-subtitle">展示最近一段时间的预测数量和高风险数量变化趋势</p>
              </div>
            </div>
            <el-radio-group v-model="trendDays" size="small" class="chart-range" @change="loadTrend">
              <el-radio-button :label="7">近 7 天</el-radio-button>
              <el-radio-button :label="30">近 30 天</el-radio-button>
            </el-radio-group>
          </div>
          <div v-if="hasTrendData" ref="trendChartEl" class="chart-box" />
          <el-skeleton v-else-if="loadingTrend" animated :rows="6" class="chart-skeleton" />
          <el-empty v-else :image-size="76" description="暂无预测数据" />
        </div>
      </el-col>
    </el-row>

    <!-- 第四层：阈值模拟 + 全局 SHAP（只读试算） -->
    <ModelAnalysisPanel />

    <!-- 第五层：标注漏斗（DB 标签转化 + 管理员 SZZ 审核进度） -->
    <LabelFunnelPanel />

    <!-- 第四层：最近高风险 Commit -->
    <div class="page-card" v-loading="loadingHighRisk">
      <div class="page-card-head">
        <div class="chart-head__text">
          <div class="head-refresh" :class="{ 'is-loading': loadingHighRisk }" title="刷新高风险列表" @click="loadHighRisk">
            <el-icon :size="50" class="risk-title__icon">
              <WarnTriangleFilled />
            </el-icon>
            <span class="head-refresh__badge">
              <el-icon :size="12">
                <Refresh />
              </el-icon>
            </span>
          </div>
          <div class="chart-head__main">
            <span class="risk-title">最近高风险 Commit</span>
            <p class="chart-subtitle">展示模型预测为高风险的 Commit 列表，便于及时关注和处理</p>
          </div>
        </div>
        <span v-if="overview?.defaultModel" class="head-chip">
          <el-icon :size="12">
            <Box />
          </el-icon>
          {{ overview.defaultModel.modelName }}
        </span>
      </div>
      <el-table :data="highRiskCommits" size="small" stripe class="risk-table">
        <template #empty><span /></template>
        <el-table-column label="Commit ID" prop="commitId" width="100" align="center" />
        <el-table-column label="Hash" prop="shortHash" width="100">
          <template #default="{ row }">
            <span class="mono">{{ row.shortHash || '--' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="提交信息" min-width="220" show-overflow-tooltip>
          <template #default="{ row }">
            {{ firstLine(row.commitMessage) || '--' }}
          </template>
        </el-table-column>
        <el-table-column label="项目" prop="projectName" min-width="120" show-overflow-tooltip />
        <el-table-column label="缺陷概率" width="110" align="right">
          <template #default="{ row }">
            <span class="prob-text" :class="probClass(row.defectProbability)">
              {{ formatPercent(row.defectProbability) }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="风险等级" width="100" align="center">
          <template #default="{ row }">
            <RiskTag :level="row.riskLevel" />
          </template>
        </el-table-column>
        <el-table-column label="提交时间" width="170">
          <template #default="{ row }">{{ formatTime(row.commitTime) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="150" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="goCommitDetail(row)">
              详情
            </el-button>
            <el-button type="primary" link size="small" @click="goExplanation(row)">
              AI 解释
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <div v-if="!loadingHighRisk && !highRiskCommits.length" class="risk-empty">
        <svg class="risk-empty__img" viewBox="0 0 120 120" fill="none" aria-hidden="true">
          <rect x="30" y="22" width="52" height="64" rx="8" fill="#F2F3F5" />
          <rect x="30" y="22" width="52" height="64" rx="8" fill="url(#emptyShade)" opacity="0.5" />
          <line x1="40" y1="40" x2="72" y2="40" stroke="#C9CDD4" stroke-width="3.4" stroke-linecap="round" />
          <line x1="40" y1="52" x2="72" y2="52" stroke="#C9CDD4" stroke-width="3.4" stroke-linecap="round" />
          <line x1="40" y1="64" x2="60" y2="64" stroke="#C9CDD4" stroke-width="3.4" stroke-linecap="round" />
          <circle cx="72" cy="72" r="15" fill="#fff" stroke="#C9CDD4" stroke-width="4" />
          <line x1="83" y1="83" x2="94" y2="94" stroke="#C9CDD4" stroke-width="5" stroke-linecap="round" />
          <defs>
            <linearGradient id="emptyShade" x1="0" y1="0" x2="1" y2="1">
              <stop stop-color="#E8EBF0" />
              <stop offset="1" stop-color="#F7F8FA" />
            </linearGradient>
          </defs>
        </svg>
        <p class="risk-empty__title">暂无高风险 Commit</p>
        <p class="risk-empty__hint">当前没有预测为高风险的 Commit，代码质量良好！</p>
      </div>
    </div>

    <!-- 服务启动中心（仅管理员）：启动/检测核心服务，关闭后同步顶部服务状态 -->
    <ServiceLauncherDialog v-model="serviceDialogVisible" @closed="refreshServices()" />
  </div>
</template>

<script setup>
// ECharts 全量单入口引入：此前曾使用 echarts/core + charts/components/renderers
// 按需注册，但 Vite 8(rolldown) dev 预构建会将子包拆为多个共享 chunk，导致首页
// 懒加载首屏时 core 注册表单例错乱（registers.registerChartView is not a function）
// 而白屏；echarts 仅本页使用且已通过 manualChunks 独立懒加载分包，故采用单入口
// 全量引入以保证 dev/prod 行为一致。
import * as echarts from 'echarts'
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import MetricCard from '@/components/MetricCard.vue'
import RiskTag from '@/components/RiskTag.vue'
import ServiceLauncherDialog from '@/components/ServiceLauncherDialog.vue'
import ModelAnalysisPanel from './ModelAnalysisPanel.vue'
import LabelFunnelPanel from './LabelFunnelPanel.vue'
import { probeServices } from '@/utils/serviceProbe'
import springBootIcon from '@/assets/spring-boot.svg'
import { getDashboardOverview, getHighRiskCommits, getPredictionTrend } from '@/api/dashboard'
import { useUserStore } from '@/stores/user'

const router = useRouter()
const userStore = useUserStore()

/* 服务启动中心弹窗（仅管理员入口可见） */
const serviceDialogVisible = ref(false)

/* ---------------- 系统运行状态（保留原逻辑） ---------------- */
const STATUS = {
  UP: 'UP',
  DOWN: 'DOWN',
  CHECKING: 'CHECKING'
}

const services = ref({
  frontend: STATUS.CHECKING,
  backend: STATUS.CHECKING,
  engine: STATUS.CHECKING
})

const checking = ref(false)

const serviceRows = computed(() => [
  {
    key: 'frontend',
    label: 'Web Frontend',
    desc: ['可视化交互与数据展示终端', 'Vue 3 + Vite / 客户端单页渲染 (SPA)'],
    icon: 'Monitor',
    tint: '#2E6BFF',
    tintBg: '#E8F1FF',
    status: services.value.frontend
  },
  {
    key: 'backend',
    label: 'Spring Boot Backend',
    desc: ['业务逻辑处理与数据持久化服务', 'Spring Boot / RESTful 核心业务与调度服务'],
    icon: null,
    tint: '#00A870',
    tintBg: '#E4F8EF',
    status: services.value.backend
  },
  {
    key: 'engine',
    label: 'AI Engine',
    desc: ['代码特征提取、缺陷预测与 SHAP 解释引擎', 'FastAPI / LLM & ML 模型推理与异步服务'],
    icon: 'Cpu',
    tint: '#7B5CFF',
    tintBg: '#F1EEFF',
    status: services.value.engine
  }
])

async function refreshServices(silent = false) {
  if (!silent) {
    checking.value = true
    // 三个服务同时进入检测态，UP 波浪组在结果返回后同一 tick 挂载，保证动画相位一致
    services.value.frontend = STATUS.CHECKING
    services.value.backend = STATUS.CHECKING
    services.value.engine = STATUS.CHECKING
  }

  // 状态检测由前端自行完成（no-cors 直连探测 8080/8000），不依赖 Manager；
  // Manager 在线时自动采用其结果（含 PID/运行时长），离线时降级为直连探测
  const result = await probeServices()
  services.value.backend = result.data['spring-boot']?.running ? STATUS.UP : STATUS.DOWN
  services.value.engine = result.data['fast-api']?.running ? STATUS.UP : STATUS.DOWN

  // 前端页面本身已在浏览器中运行，恒为 UP
  services.value.frontend = STATUS.UP

  checking.value = false
}

function statusText(status) {
  if (status === STATUS.UP) return '运行中'
  if (status === STATUS.DOWN) return '异常'
  return '检测中'
}

function statusBadgeClass(status) {
  if (status === STATUS.UP) return 'is-up'
  if (status === STATUS.DOWN) return 'is-down'
  return 'is-checking'
}

/* 正常状态：大波幅柔顺起伏 + 无缝循环（首尾同高、水平切线，峰谷贴近上下边缘） */
const SPARK_UP =
  'M0,24 C14,24 22,4 40,6 C54,8 58,40 76,41 C90,42 98,6 116,5 C130,4 138,38 156,40 C170,42 178,10 196,8 C204,7 212,24 220,24'

/* 异常状态：标准 ECG 心电监护波形（基线 + 明显小P波 + 大QRS尖峰 + 第二QRS），配合 spark-ecg 虚线轨道与扫描动画 */
const SPARK_DOWN =
  'M0,24 H50 L56,24 L60,8 L66,24 H74 L84,3 L96,41 L104,24 H128 L138,9 L148,34 L156,24 H220'
const SPARK_CHECKING = 'M 0 24 H 220'

function sparkPath(status) {
  if (status === STATUS.UP) return SPARK_UP
  if (status === STATUS.DOWN) return SPARK_DOWN
  return SPARK_CHECKING
}

function sparkArea(status) {
  return `${sparkPath(status)} L220,44 L0,44 Z`
}

function sparkColor(status, key) {
  if (status === STATUS.CHECKING) return '#c9cdd4'
  if (status === STATUS.DOWN) return '#F53F3F'
  return { frontend: '#4B86FA', backend: '#23C343', engine: '#7B5CFF' }[key] || '#4B86FA'
}

/* ---------------- 统计数据 ---------------- */
const overview = ref(null)
const overviewLoading = ref(false)
const trendData = ref([])
const trendDays = ref(7)
const loadingTrend = ref(false)
const highRiskCommits = ref([])
const loadingHighRisk = ref(false)

function toPercentNumber(v) {
  return v == null ? null : Number(v) * 100
}

const metrics = computed(() => {
  const o = overview.value
  const model = o?.defaultModel
  return [
    { title: '项目总数', numeric: o?.projectCount ?? 0, decimals: 0, value: o?.projectCount ?? 0, suffix: '个', icon: 'Folder', color: '#0064FA' },
    { title: 'Commit 总数', numeric: o?.commitCount ?? 0, decimals: 0, value: o?.commitCount ?? 0, suffix: '条', icon: 'Document', color: '#0FC6C2' },
    { title: '已分析 Commit', numeric: o?.analyzedCommitCount ?? 0, decimals: 0, value: o?.analyzedCommitCount ?? 0, suffix: '条', icon: 'TrendCharts', color: '#722ED1' },
    { title: '高风险 Commit', numeric: o?.highRiskCount ?? 0, decimals: 0, value: o?.highRiskCount ?? 0, suffix: '条', icon: 'Warning', color: '#F53F3F' },
    // 无数据时 formatPercent 返回 '--'，suffix 置空避免拼出 '--%'
    { title: '平均缺陷概率', numeric: toPercentNumber(o?.averageDefectProbability), decimals: 2, value: formatPercent(o?.averageDefectProbability), suffix: o?.averageDefectProbability == null ? '' : '%', icon: 'Histogram', color: '#FF7D00' },
    { title: '模型 F1', numeric: model?.f1 ?? null, decimals: 4, value: model?.f1 != null ? model.f1.toFixed(4) : '--', suffix: '', icon: 'Cpu', color: '#722ED1' },
    { title: '模型 AUC', numeric: model?.rocAuc ?? null, decimals: 4, value: model?.rocAuc != null ? model.rocAuc.toFixed(4) : '--', suffix: '', icon: 'Histogram', color: '#0E7AFA' }
  ]
})

const hasRiskData = computed(() => {
  const o = overview.value
  if (!o) return false
  return (o.lowRiskCount || 0) + (o.mediumRiskCount || 0) + (o.highRiskCount || 0) > 0
})

const hasTrendData = computed(() => trendData.value.some((i) => i.total > 0))

function formatPercent(v) {
  if (v == null) return '--'
  return `${(Number(v) * 100).toFixed(2)}%`
}

function probClass(v) {
  if (v == null) return ''
  const p = Number(v)
  if (p >= 0.67) return 'is-high'
  if (p >= 0.34) return 'is-mid'
  return 'is-low'
}

function firstLine(msg) {
  if (!msg) return ''
  return String(msg).split('\n')[0]
}

function formatTime(t) {
  if (!t) return '--'
  return String(t).replace('T', ' ').slice(0, 19)
}

async function loadOverview() {
  overviewLoading.value = true
  try {
    const res = await getDashboardOverview()
    if (res.code === 200 && res.data) {
      overview.value = res.data
    }
  } catch (e) {
    overview.value = null
  } finally {
    overviewLoading.value = false
  }
  // 数据更新后重绘风险分布（刷新、数据从无到有/从有到无均覆盖）
  await nextTick()
  renderRiskChart()
}

async function loadTrend() {
  loadingTrend.value = true
  try {
    const res = await getPredictionTrend(trendDays.value)
    trendData.value = res.code === 200 && Array.isArray(res.data) ? res.data : []
  } catch (e) {
    trendData.value = []
  } finally {
    loadingTrend.value = false
  }
  // 数据更新后重绘（切换 7/30 天、数据从无到有/从有到无均覆盖）
  await nextTick()
  renderTrendChart()
}

async function loadHighRisk() {
  loadingHighRisk.value = true
  try {
    const res = await getHighRiskCommits(5)
    highRiskCommits.value = res.code === 200 && Array.isArray(res.data) ? res.data : []
  } catch (e) {
    highRiskCommits.value = []
  } finally {
    loadingHighRisk.value = false
  }
}

/* ---------------- ECharts ---------------- */
const riskChartEl = ref(null)
const trendChartEl = ref(null)
let riskChart = null
let trendChart = null

function renderRiskChart() {
  // 无数据时容器被 v-if 移除：释放旧实例，避免持有已卸载 DOM
  if (!riskChartEl.value || !hasRiskData.value) {
    riskChart?.dispose()
    riskChart = null
    return
  }
  // 数据从无到有时容器重新挂载，DOM 引用变化需重新 init
  if (!riskChart || riskChart.getDom() !== riskChartEl.value) {
    riskChart?.dispose()
    riskChart = echarts.init(riskChartEl.value)
  }
  const o = overview.value
  const low = o?.lowRiskCount || 0
  const medium = o?.mediumRiskCount || 0
  const high = o?.highRiskCount || 0
  const total = low + medium + high
  riskChart.setOption({
    color: ['#00B42A', '#FF7D00', '#F53F3F'],
    tooltip: { trigger: 'item', formatter: '{b}<br/>{c} 条（{d}%）' },
    legend: {
      bottom: 4,
      icon: 'circle',
      itemWidth: 13,
      itemHeight: 13,
      itemGap: 32,
      textStyle: { fontSize: 14, color: '#4e5969' }
    },
    graphic: [
      {
        type: 'text', left: 'center', top: '34%',
        style: { text: String(total), fontSize: 30, fontWeight: 700, fill: '#1d2129' }
      },
      {
        type: 'text', left: 'center', top: '49%',
        style: { text: '总计', fontSize: 12.5, fill: '#86909c' }
      },
      {
        type: 'text', left: 'center', top: '58%',
        style: { text: 'Commit', fontSize: 12.5, fill: '#86909c' }
      }
    ],
    series: [
      {
        name: '风险等级分布',
        type: 'pie',
        radius: ['46%', '64%'],
        center: ['50%', '44%'],
        avoidLabelOverlap: true,
        itemStyle: { borderRadius: 8, borderColor: '#fff', borderWidth: 3 },
        label: {
          show: true,
          position: 'outside',
          alignTo: 'none',
          color: '#4e5969',
          fontSize: 12,
          lineHeight: 17,
          margin: 10,
          formatter: '{b}\n{c} 条 ({d}%)'
        },
        labelLine: { show: true, length: 14, length2: 12, smooth: true },
        labelLayout: { hideOverlap: false },
        data: [
          { name: '低风险 LOW', value: low },
          { name: '中风险 MEDIUM', value: medium },
          { name: '高风险 HIGH', value: high }
        ]
      }
    ]
  })
}

function renderTrendChart() {
  // 无数据时容器被 v-if 移除：释放旧实例，避免持有已卸载 DOM
  if (!trendChartEl.value || !hasTrendData.value) {
    trendChart?.dispose()
    trendChart = null
    return
  }
  // 数据从无到有时容器重新挂载，DOM 引用变化需重新 init
  if (!trendChart || trendChart.getDom() !== trendChartEl.value) {
    trendChart?.dispose()
    trendChart = echarts.init(trendChartEl.value)
  }
  const dates = trendData.value.map((i) => i.date?.slice(5))
  trendChart.setOption({
    color: ['#0064FA', '#F53F3F'],
    tooltip: { trigger: 'axis' },
    legend: {
      bottom: 4,
      itemGap: 30,
      itemWidth: 20,
      itemHeight: 13,
      textStyle: { fontSize: 14, color: '#4e5969' },
      data: [
        { name: '预测总数', icon: 'roundRect' },
        { name: '高风险数', icon: 'circle' }
      ]
    },
    grid: { left: 64, right: 24, top: 28, bottom: 48 },
    xAxis: {
      type: 'category',
      data: dates,
      boundaryGap: true,
      axisTick: { show: false },
      axisLine: { lineStyle: { color: '#e5e6eb' } },
      axisLabel: { color: '#86909c', fontSize: 11 },
      splitLine: { show: true, lineStyle: { color: '#f2f3f5' } }
    },
    yAxis: {
      type: 'value',
      min: 0,
      // 纵轴是整数计数：强制最小刻度间隔为 1，让 ECharts 自动生成整数刻度，
      // 避免此前固定 interval:0.2 产生 0/0.2/0.4… 密集小数标签互相重叠
      minInterval: 1,
      max: (v) => {
        const m = Math.max(v.max ?? 0, 1)
        // 顶部预留约 20% 余量，并向上取整为整数刻度
        return Math.max(1, Math.ceil(m * 1.2))
      },
      name: '预测数量',
      nameLocation: 'middle',
      nameGap: 34,
      nameTextStyle: { color: '#86909c', fontSize: 12 },
      axisLabel: { color: '#86909c', fontSize: 11 },
      axisLine: { show: false },
      axisTick: { show: false },
      splitLine: { lineStyle: { color: '#f2f3f5' } }
    },
    series: [
      {
        name: '预测总数',
        type: 'bar',
        data: trendData.value.map((i) => i.total),
        itemStyle: { color: '#0064FA', borderRadius: [4, 4, 0, 0] },
        barMaxWidth: 14
      },
      {
        name: '高风险数',
        type: 'line',
        data: trendData.value.map((i) => i.highRisk),
        itemStyle: { color: '#ffffff', borderColor: '#F53F3F', borderWidth: 2 },
        lineStyle: { width: 2.5, color: '#F53F3F' },
        symbol: 'circle',
        symbolSize: 8,
        showSymbol: true,
        smooth: true
      }
    ]
  })
}

function handleResize() {
  riskChart?.resize()
  trendChart?.resize()
}

/* ---------------- 跳转 ---------------- */
function goCommitDetail(row) {
  router.push({ name: 'CommitDetail', params: { id: row.commitId } })
}

function goExplanation(row) {
  router.push({ name: 'Explanation', params: { commitId: row.commitId } })
}

/* ---------------- 生命周期 ---------------- */
// 首页状态轮询间隔：静默同步 Manager /status，与服务中心状态保持一致
const STATUS_POLL_MS = 5000
let statusTimer = null

onMounted(async () => {
  // resize 监听必须在首个 await 前同步注册：若注册放在异步回调之后，
  // 接口慢于用户离开页面时 onBeforeUnmount 先执行，监听器会永久泄漏
  window.addEventListener('resize', handleResize)
  refreshServices()
  // 首页状态自动跟随服务中心：定时静默同步 Manager 状态（弹窗启停、
  // 命令行启停、服务崩溃都会被捕获），静默模式不闪「检测中」避免曲线抖动
  statusTimer = window.setInterval(() => refreshServices(true), STATUS_POLL_MS)
  loadHighRisk()
  // loadTrend/loadOverview 内部会在数据到达后自行重绘图表
  await Promise.all([loadOverview(), loadTrend()])
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', handleResize)
  if (statusTimer) {
    clearInterval(statusTimer)
    statusTimer = null
  }
  riskChart?.dispose()
  trendChart?.dispose()
  riskChart = null
  trendChart = null
})
</script>

<style scoped>
.dashboard-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

/* 第一层：数据概览大面板（背景图通铺，含标题与服务卡） */
.dash-panel {
  position: relative;
  display: flex;
  flex-direction: column;
  gap: 22px;
  overflow: hidden;
  padding: 28px 28px 24px;
  border-radius: 10px;
  border: 1px solid #e4edfe;
  background: #f4f8ff url('../../../images/背景图.png') right center / cover no-repeat;
  box-shadow: 0 4px 14px rgba(0, 80, 200, 0.06);
}

/* 左侧柔白蒙层：保证标题可读，右侧保留背景图主视觉 */
.dash-panel::before {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(100deg,
      rgba(255, 255, 255, 0.78) 0%,
      rgba(255, 255, 255, 0.34) 42%,
      rgba(255, 255, 255, 0) 68%);
  pointer-events: none;
}

.dash-panel__head {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}

.dash-panel .service-grid {
  position: relative;
  z-index: 1;
}

/* 服务卡毛玻璃化，背景图可从卡后透出 */
.dash-panel .service-card {
  background: rgba(255, 255, 255, 0.82);
  border-color: rgba(255, 255, 255, 0.95);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
}

.dash-hero__body {
  position: relative;
  z-index: 1;
}

.dash-title {
  margin: 0 0 8px;
  font-size: 24px;
  font-weight: 700;
  letter-spacing: 0.5px;
  color: #0f1d3d;
}

.dash-subtitle {
  margin: 0;
  font-size: 13px;
  color: #6b7794;
}

.dash-hero__actions {
  position: relative;
  z-index: 1;
  display: flex;
  align-items: center;
  gap: 10px;
  flex-shrink: 0;
}

.dash-hero__btn {
  position: relative;
  z-index: 1;
  flex-shrink: 0;
  height: 38px;
  padding: 0 18px;
  border-color: #d6e1f5;
  border-radius: 8px;
  color: #2e6bff;
  background: rgba(255, 255, 255, 0.92);
  font-weight: 500;
  box-shadow: 0 4px 12px rgba(46, 107, 255, 0.14);
}

/* 服务管理主按钮：品牌蓝填充 */
.dash-hero__btn--primary {
  border-color: transparent;
  color: #ffffff;
  background: linear-gradient(135deg, #1677ff 0%, #3a86ff 100%);
  box-shadow: 0 5px 14px rgba(22, 119, 255, 0.28);
}

.dash-hero__btn--primary:hover {
  background: linear-gradient(135deg, #0f66e6 0%, #2f7af2 100%);
}

.dash-hero__btn:hover {
  border-color: #9dbeff;
  background: #ffffff;
  color: #0064fa;
}

/* 服务状态卡片 */
.page-card-flat {
  background: #ffffff;
  border: 1px solid #f2f3f5;
  border-radius: 8px;
  box-shadow: 0 4px 10px rgba(0, 0, 0, 0.05);
}

.service-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 16px;
}

.service-card {
  display: flex;
  flex-direction: column;
  justify-content: space-between;
  gap: 8px;
  min-height: 108px;
  padding: 16px 20px 10px;
  transition: transform 0.2s ease, box-shadow 0.2s ease, border-color 0.2s ease;
}

.service-card:hover {
  transform: translateY(-2px);
  border-color: #e0e6f0;
  box-shadow: 0 8px 18px rgba(0, 0, 0, 0.08);
}

.service-card__head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}

.service-card__icon {
  position: relative;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 50px;
  height: 50px;
  border-radius: 13px;
  border: 1px solid color-mix(in srgb, currentColor 16%, transparent);
  box-shadow:
    0 6px 14px -6px color-mix(in srgb, currentColor 45%, transparent),
    inset 0 1px 0 rgba(255, 255, 255, 0.65);
  flex-shrink: 0;
  transition: transform 0.25s ease, box-shadow 0.25s ease;
}

/* 顶部内高光，增强玻璃质感 */
.service-card__icon::after {
  content: '';
  position: absolute;
  inset: 0;
  border-radius: inherit;
  background: linear-gradient(160deg, rgba(255, 255, 255, 0.5), rgba(255, 255, 255, 0) 55%);
  pointer-events: none;
}

.service-card__icon .el-icon {
  position: relative;
  z-index: 1;
}

.service-card:hover .service-card__icon {
  transform: translateY(-2px) scale(1.05);
  box-shadow:
    0 10px 20px -8px color-mix(in srgb, currentColor 55%, transparent),
    inset 0 1px 0 rgba(255, 255, 255, 0.7);
}

.service-card__meta {
  display: flex;
  flex: 1;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  padding-top: 1px;
}

.service-card__name {
  font-size: 15px;
  font-weight: 700;
  color: #1d2129;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.service-card__desc {
  font-size: 12px;
  color: #86909c;
  display: flex;
  flex-direction: column;
  line-height: 1.55;
}

.service-card__desc-line {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.service-card__badge {
  flex-shrink: 0;
  margin-left: auto;
  font-size: 12.5px;
  font-weight: 500;
  padding: 3px 12px;
  border-radius: 999px;
  white-space: nowrap;
}

.service-card__badge.is-up {
  color: #00a870;
  background: #e4f8ef;
}

.service-card__badge.is-down {
  color: #f53f3f;
  background: #ffece8;
}

.service-card__badge.is-checking {
  color: #4e5969;
  background: #f2f3f5;
}

.service-card__spark {
  width: 100%;
  height: 30px;
  margin-top: 6px;
  padding-left: 58%;
  overflow: hidden;
}

/* 波浪向右流动：双份波形拼接，位移一个平铺宽度（220 用户单位）后无缝循环 */
.spark-flow {
  animation: spark-flow 7s linear infinite;
}

@keyframes spark-flow {
  from {
    transform: translateX(-220px);
  }

  to {
    transform: translateX(0);
  }
}

/* 异常 ECG：底层虚线轨（pathLength 归一化为 100，3 实 5 空） */
.spark-ecg__track {
  stroke-dasharray: 3 5;
  stroke-linecap: butt;
  opacity: 0.45;
}

/* 异常 ECG：实线沿虚线从无到有，扫描到 75%（offset 25）后同帧瞬间归零，不后退 */
.spark-ecg__scan {
  stroke-linecap: round;
  stroke-dasharray: 100;
  animation: ecg-scan 2.6s linear infinite;
}

@keyframes ecg-scan {
  0% {
    stroke-dashoffset: 100;
  }

  60%,
  61% {
    stroke-dashoffset: 25;
  }

  62%,
  100% {
    stroke-dashoffset: 100;
  }
}

/* 检测中：虚线向前跑动 */
.spark-checking {
  stroke-dasharray: 6 6;
  animation: spark-dash 0.9s linear infinite;
}

@keyframes spark-dash {
  to {
    stroke-dashoffset: -12;
  }
}

@media (prefers-reduced-motion: reduce) {

  .spark-flow,
  .spark-ecg__scan,
  .spark-checking {
    animation: none;
  }

  .spark-ecg__scan {
    stroke-dashoffset: 25;
  }
}

/* 指标网格：7 张卡严格一行 */
.metric-grid {
  display: grid;
  grid-template-columns: repeat(7, minmax(0, 1fr));
  gap: 16px;
}

.metric-grid :deep(.metric-card) {
  padding: 14px 14px;
  gap: 10px;
  border-radius: 8px;
}

.metric-grid :deep(.metric-icon) {
  width: 38px;
  height: 38px;
}

.metric-grid :deep(.metric-value) {
  font-size: 20px;
}

@media (max-width: 1280px) {
  .metric-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

.metric-skeleton {
  padding: 16px 18px;
}

.sk-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.chart-row {
  margin: 0;
}

.chart-card {
  margin-bottom: 0;
  height: 100%;
}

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

/* 标题 + 副标题文本列，与左侧图标构成两列 */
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

/* 各卡片图标差异化配色 */
.chart-title__icon--cyan {
  color: #0fc6c2;
}

.chart-subtitle {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: #86909c;
}

.chart-box {
  width: 100%;
  height: 300px;
}

.chart-skeleton {
  padding: 10px 4px;
}

/* 胶囊式时间范围切换 */
.chart-range {
  flex-shrink: 0;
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

.head-refresh .chart-title__icon,
.head-refresh .risk-title__icon {
  transition: transform 0.15s ease;
}

.head-refresh:active .chart-title__icon,
.head-refresh:active .risk-title__icon {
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

@keyframes head-refresh-spin {
  to {
    transform: rotate(360deg);
  }
}

.chart-range :deep(.el-radio-button__inner) {
  padding: 7px 16px;
  font-size: 12.5px;
  border-color: #e5e6eb;
  color: #4e5969;
  background: #fff;
  box-shadow: none;
}

.chart-range :deep(.el-radio-button:first-child .el-radio-button__inner) {
  border-radius: 8px 0 0 8px;
}

.chart-range :deep(.el-radio-button:last-child .el-radio-button__inner) {
  border-radius: 0 8px 8px 0;
}

.chart-range :deep(.el-radio-button.is-active .el-radio-button__inner) {
  border-color: #0064fa;
  background: #0064fa;
  color: #ffffff;
  box-shadow: 0 3px 8px rgba(0, 100, 250, 0.25);
}

.head-chip {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: #0064fa;
  background: #eef4ff;
  border: 1px solid #c9ddff;
  border-radius: 999px;
  padding: 4px 12px;
  white-space: nowrap;
  max-width: 46%;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 高风险标题 */
.risk-title {
  display: block;
  font-size: 15px;
  font-weight: 600;
  color: #1d2129;
  line-height: 18px;
}

.risk-title__icon {
  flex-shrink: 0;
  color: #f53f3f;
}

.mono {
  font-family: 'JetBrains Mono', Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: #4e5969;
}

.prob-text {
  font-variant-numeric: tabular-nums;
  font-weight: 600;
}

.prob-text.is-high {
  color: #f53f3f;
}

.prob-text.is-mid {
  color: #ff7d00;
}

.prob-text.is-low {
  color: #00b42a;
}

/* 高风险表：无数据时只保留表头 */
.risk-table :deep(.el-table__empty-block) {
  display: none;
}

.risk-table :deep(.el-table__header-wrapper th) {
  background: #f7f8fa;
  color: #4e5969;
  font-weight: 600;
}

.risk-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  padding: 30px 0 36px;
}

.risk-empty__img {
  width: 96px;
  height: 96px;
  margin-bottom: 10px;
}

.risk-empty__title {
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: #4e5969;
}

.risk-empty__hint {
  margin: 6px 0 0;
  font-size: 12.5px;
  color: #86909c;
}

/* 响应式 */
@media (max-width: 900px) {
  .service-grid {
    grid-template-columns: 1fr;
  }

  .dash-hero__decor {
    display: none;
  }
}
</style>
