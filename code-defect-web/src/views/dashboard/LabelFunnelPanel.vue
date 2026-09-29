<template>
  <div class="page-card funnel-card">
    <div class="page-card-head">
      <div class="chart-head__text">
        <el-icon :size="50" class="chart-title__icon chart-title__icon--orange">
          <Filter />
        </el-icon>
        <div class="chart-head__main">
          <span class="chart-title">标注漏斗</span>
          <p class="chart-subtitle">
            从全部 Commit 到正/负样本的标注转化；管理员额外可见 SZZ 候选审核进度
          </p>
        </div>
      </div>
      <el-button type="primary" plain round class="funnel-refresh-btn" :icon="Refresh"
        :loading="loading" @click="loadAll">
        {{ loading ? '刷新中…' : '刷新' }}
      </el-button>
    </div>

    <el-row :gutter="16" v-loading="loading">
      <!-- 左：数据库标签漏斗（所有角色可见） -->
      <el-col :xs="24" :md="userStore.isAdmin ? 14 : 24">
        <div class="funnel-section">
          <div class="funnel-section__title">
            <span>数据库标签</span>
            <span v-if="db" class="funnel-section__meta">标注率 {{ ratio(db.labeled, db.total) }}</span>
          </div>

          <template v-if="db && Number(db.total) > 0">
            <!-- 阶段 1：全部 Commit -->
            <div class="funnel-stage">
              <span class="funnel-stage__label">全部 Commit</span>
              <div class="funnel-stage__track">
                <div class="funnel-stage__bar is-total" :style="{ width: '100%' }" />
              </div>
              <span class="funnel-stage__value">{{ db.total }}</span>
            </div>

            <!-- 阶段 2：已标注 -->
            <div class="funnel-stage">
              <span class="funnel-stage__label">已标注</span>
              <div class="funnel-stage__track">
                <div class="funnel-stage__bar is-labeled"
                  :style="{ width: pctWidth(db.labeled, db.total) }" />
              </div>
              <span class="funnel-stage__value">{{ db.labeled }}</span>
            </div>

            <!-- 阶段 3：正/负样本 -->
            <div class="funnel-stage funnel-stage--split">
              <span class="funnel-stage__label">正 / 负样本</span>
              <div class="funnel-stage__track funnel-stage__track--stack">
                <div class="funnel-stage__bar is-positive"
                  :style="{ width: pctWidth(db.positive, db.total) }"
                  :title="`正样本 ${db.positive}`" />
                <div class="funnel-stage__bar is-negative"
                  :style="{ width: pctWidth(db.negative, db.total) }"
                  :title="`负样本 ${db.negative}`" />
              </div>
              <span class="funnel-stage__value funnel-stage__value--pair">
                <b class="is-positive-text">{{ db.positive }}</b>
                <i>/</i>
                <b class="is-negative-text">{{ db.negative }}</b>
              </span>
            </div>

            <!-- 阶段 4：未标注 -->
            <div class="funnel-stage">
              <span class="funnel-stage__label">未标注</span>
              <div class="funnel-stage__track">
                <div class="funnel-stage__bar is-unlabeled"
                  :style="{ width: pctWidth(db.unlabeled, db.total) }" />
              </div>
              <span class="funnel-stage__value">{{ db.unlabeled }}</span>
            </div>

            <!-- 来源分布 + 临时标签提醒 -->
            <div class="funnel-chips">
              <el-tag v-for="src in sourceChips" :key="src.key" size="small" effect="plain"
                :type="src.type" class="funnel-chip">
                {{ src.key }} {{ src.value }}
              </el-tag>
              <el-tag v-if="Number(db.temporary) > 0" size="small" type="warning" effect="dark"
                class="funnel-chip">
                临时标签 {{ db.temporary }}
              </el-tag>
            </div>
          </template>

          <el-empty v-else-if="dbError" :image-size="64" :description="dbError">
            <el-button size="small" type="primary" @click="loadDbStats">重试</el-button>
          </el-empty>
          <el-skeleton v-else-if="loading" animated :rows="4" />
          <el-empty v-else :image-size="64" description="暂无 Commit 数据" />
        </div>
      </el-col>

      <!-- 右：SZZ 审核漏斗（仅 ADMIN；USER 调 /api/szz/** 会 403） -->
      <el-col v-if="userStore.isAdmin" :xs="24" :md="10">
        <div class="funnel-section">
          <div class="funnel-section__title">
            <span>SZZ 候选审核</span>
            <span v-if="szz" class="funnel-section__meta">
              累计运行 {{ Number(szz.runCount) || 0 }} 次
            </span>
          </div>

          <template v-if="szz && Number(szz.candidatesExported) > 0">
            <!-- 单条分段堆叠条：接受 / 驳回 / 待审核 -->
            <div class="szz-stack" :title="stackTitle">
              <div v-if="seg.accepted > 0" class="szz-stack__seg is-accepted"
                :style="{ width: pctWidth(seg.accepted, szz.candidatesExported) }" />
              <div v-if="seg.rejected > 0" class="szz-stack__seg is-rejected"
                :style="{ width: pctWidth(seg.rejected, szz.candidatesExported) }" />
              <div v-if="seg.pending > 0" class="szz-stack__seg is-pending"
                :style="{ width: pctWidth(seg.pending, szz.candidatesExported) }" />
            </div>

            <div class="szz-legend">
              <div class="szz-legend__row">
                <span class="szz-legend__dot is-accepted" />
                <span class="szz-legend__name">已接受（写正样本）</span>
                <span class="szz-legend__num">{{ seg.accepted }}</span>
                <span class="szz-legend__pct">{{ ratio(seg.accepted, szz.candidatesExported) }}</span>
              </div>
              <div class="szz-legend__row">
                <span class="szz-legend__dot is-rejected" />
                <span class="szz-legend__name">已驳回</span>
                <span class="szz-legend__num">{{ seg.rejected }}</span>
                <span class="szz-legend__pct">{{ ratio(seg.rejected, szz.candidatesExported) }}</span>
              </div>
              <div class="szz-legend__row">
                <span class="szz-legend__dot is-pending" />
                <span class="szz-legend__name">待审核</span>
                <span class="szz-legend__num">{{ seg.pending }}</span>
                <span class="szz-legend__pct">{{ ratio(seg.pending, szz.candidatesExported) }}</span>
              </div>
            </div>

            <div class="funnel-section__foot">
              最近候选集导出 <b>{{ szz.candidatesExported }}</b> 条，
              接受率 <b>{{ ratio(seg.accepted, szz.candidatesExported) }}</b>
            </div>
          </template>

          <el-empty v-else-if="szzError" :image-size="64" :description="szzError">
            <el-button size="small" type="primary" @click="loadSzzStats">重试</el-button>
          </el-empty>
          <el-skeleton v-else-if="loading" animated :rows="4" />
          <el-empty v-else :image-size="64" description="暂无 SZZ 候选导出，请先运行 SZZ 分析" />
        </div>
      </el-col>
    </el-row>
  </div>
</template>

<script setup>
import { computed, onMounted, ref } from 'vue'
import { Filter, Refresh } from '@element-plus/icons-vue'
import { getLabelStats } from '@/api/model'
import { getProjectLabelStats } from '@/api/szz'
import { useUserStore } from '@/stores/user'

const userStore = useUserStore()

const loading = ref(false)
const db = ref(null)
const dbError = ref('')
const szz = ref(null)
const szzError = ref('')

function pctWidth(n, total) {
  const t = Number(total) || 0
  if (t <= 0) return '0%'
  return `${Math.min(100, Math.max(0, (Number(n) / t) * 100))}%`
}

function ratio(n, total) {
  const t = Number(total) || 0
  if (t <= 0) return '--'
  return `${((Number(n) / t) * 100).toFixed(1)}%`
}

// 来源分布：只展示有意义的三个来源，计数为 0 时降级为 info 灰
const sourceChips = computed(() => {
  const by = db.value?.bySource || {}
  return [
    { key: 'SZZ', value: by.SZZ || 0, type: Number(by.SZZ) > 0 ? 'success' : 'info' },
    { key: 'MANUAL', value: by.MANUAL || 0, type: Number(by.MANUAL) > 0 ? 'primary' : 'info' },
    { key: 'DATASET', value: by.DATASET || 0, type: Number(by.DATASET) > 0 ? 'warning' : 'info' }
  ]
})

// 待审核 = 已导出 - 已接受 - 已驳回（历史决策可能多于当前导出集，夹到非负）
const seg = computed(() => {
  const exported = Number(szz.value?.candidatesExported) || 0
  const accepted = Number(szz.value?.acceptedDecisions) || 0
  const rejected = Number(szz.value?.rejectedDecisions) || 0
  const pending = Math.max(0, exported - accepted - rejected)
  return { accepted, rejected, pending }
})

const stackTitle = computed(() =>
  `已接受 ${seg.value.accepted} / 已驳回 ${seg.value.rejected} / 待审核 ${seg.value.pending}`)

async function loadDbStats() {
  dbError.value = ''
  try {
    const res = await getLabelStats({ silent: true })
    db.value = res.code === 200 && res.data ? res.data : null
    if (!db.value) dbError.value = '标签统计加载失败'
  } catch (e) {
    db.value = null
    dbError.value = e?.response?.data?.message || '标签统计加载失败'
  }
}

async function loadSzzStats() {
  // 安全门禁：该端点仅 ADMIN 可访问，非管理员直接跳过，避免触发 403
  if (!userStore.isAdmin) return
  szzError.value = ''
  try {
    // 不传 projectId：引擎才会附带 dist.szz 漏斗（纯读 Web 产物文件）
    const res = await getProjectLabelStats(undefined, { silent: true })
    szz.value = res.code === 200 && res.data ? (res.data.szz || null) : null
    if (!szz.value) szzError.value = 'SZZ 漏斗数据缺失'
  } catch (e) {
    szz.value = null
    szzError.value = e?.response?.data?.message || 'SZZ 审核统计加载失败'
  }
}

async function loadAll() {
  loading.value = true
  try {
    await Promise.all([loadDbStats(), loadSzzStats()])
  } finally {
    loading.value = false
  }
}

onMounted(loadAll)
</script>

<style scoped>
.funnel-card {
  padding-bottom: 18px;
}

.funnel-refresh-btn {
  flex-shrink: 0;
  font-weight: 500;
  box-shadow: 0 2px 6px rgba(0, 100, 250, 0.12);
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

.chart-title__icon--orange {
  color: #ff7d00;
}

.chart-subtitle {
  margin: 6px 0 0;
  font-size: 12.5px;
  line-height: 1.5;
  color: #86909c;
}

.funnel-section {
  height: 100%;
  padding: 8px 4px 0;
}

.funnel-section__title {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  margin-bottom: 14px;
  font-size: 13.5px;
  font-weight: 600;
  color: #1d2129;
}

.funnel-section__meta {
  font-size: 12px;
  font-weight: 500;
  color: #86909c;
}

/* 漏斗阶段行：标签（定宽）+ 条形轨道（弹性）+ 数值 */
.funnel-stage {
  display: flex;
  align-items: center;
  gap: 12px;
  margin-bottom: 12px;
}

.funnel-stage__label {
  flex-shrink: 0;
  width: 84px;
  font-size: 12.5px;
  color: #4e5969;
}

.funnel-stage__track {
  flex: 1;
  height: 20px;
  border-radius: 5px;
  background: #f2f3f5;
  overflow: hidden;
}

.funnel-stage__track--stack {
  display: flex;
  background: transparent;
  gap: 2px;
}

.funnel-stage__bar {
  height: 100%;
  border-radius: 5px;
  min-width: 2px;
  transition: width 0.4s ease;
}

.funnel-stage__bar.is-total {
  background: linear-gradient(90deg, #4b86fa, #0064fa);
}

.funnel-stage__bar.is-labeled {
  background: linear-gradient(90deg, #37c9a0, #00b42a);
}

.funnel-stage__bar.is-positive {
  background: linear-gradient(90deg, #ff9a6e, #f53f3f);
  border-radius: 5px 0 0 5px;
}

.funnel-stage__bar.is-negative {
  background: linear-gradient(90deg, #7be0a8, #00b42a);
  border-radius: 0 5px 5px 0;
}

.funnel-stage__bar.is-unlabeled {
  background: #c9cdd4;
}

.funnel-stage__value {
  flex-shrink: 0;
  width: 56px;
  text-align: right;
  font-size: 13px;
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: #1d2129;
}

.funnel-stage__value--pair i {
  font-style: normal;
  color: #c9cdd4;
  margin: 0 3px;
}

.is-positive-text {
  color: #f53f3f;
}

.is-negative-text {
  color: #00b42a;
}

.funnel-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}

.funnel-chip {
  border-radius: 999px;
}

/* SZZ 分段堆叠条 */
.szz-stack {
  display: flex;
  height: 26px;
  border-radius: 6px;
  overflow: hidden;
  background: #f2f3f5;
  gap: 2px;
}

.szz-stack__seg {
  height: 100%;
  min-width: 2px;
  transition: width 0.4s ease;
}

.szz-stack__seg.is-accepted {
  background: linear-gradient(90deg, #37c9a0, #00b42a);
}

.szz-stack__seg.is-rejected {
  background: #ffb65e;
}

.szz-stack__seg.is-pending {
  background: linear-gradient(90deg, #6ea2ff, #0064fa);
}

.szz-legend {
  display: flex;
  flex-direction: column;
  gap: 9px;
  margin-top: 14px;
}

.szz-legend__row {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12.5px;
}

.szz-legend__dot {
  width: 9px;
  height: 9px;
  border-radius: 50%;
  flex-shrink: 0;
}

.szz-legend__dot.is-accepted {
  background: #00b42a;
}

.szz-legend__dot.is-rejected {
  background: #ffb65e;
}

.szz-legend__dot.is-pending {
  background: #0064fa;
}

.szz-legend__name {
  flex: 1;
  color: #4e5969;
}

.szz-legend__num {
  font-weight: 600;
  font-variant-numeric: tabular-nums;
  color: #1d2129;
}

.szz-legend__pct {
  width: 52px;
  text-align: right;
  color: #86909c;
  font-variant-numeric: tabular-nums;
}

.funnel-section__foot {
  margin-top: 14px;
  padding-top: 10px;
  border-top: 1px dashed #e5e6eb;
  font-size: 12px;
  color: #86909c;
}

.funnel-section__foot b {
  color: #4e5969;
}

@media (max-width: 900px) {
  .funnel-stage__label {
    width: 72px;
  }

  .funnel-stage__value {
    width: 48px;
  }
}
</style>
