<template>
  <div class="page-card szz-panel">
    <div class="page-card-header">
      <span class="page-card-title">缺陷标注（SZZ）</span>
      <div class="panel-head-extra">
        <el-tag v-if="runMeta.generatedAt" type="info" size="small" effect="plain">
          最近分析：{{ runMeta.generatedAt }}
        </el-tag>
        <el-button size="small" plain :icon="Clock" @click="openHistory">运行历史</el-button>
        <el-tag type="warning" size="small" effect="plain">ADMIN 专属</el-tag>
      </div>
    </div>

    <el-tabs v-model="activeTab" class="szz-tabs">
      <!-- ===================== ① 运行 SZZ ===================== -->
      <el-tab-pane name="run">
        <template #label>
          <span class="tab-label"><span class="tab-no">1</span>运行 SZZ</span>
        </template>

        <el-alert type="info" :closable="false" show-icon class="szz-alert"
          title="SZZ 通过 Bug-fix Commit 的 git diff + git blame 自动追溯缺陷诱导提交，产出候选供人工审核；分析过程只读，不会直接改动任何标签。" />

        <el-form :model="runForm" label-width="120px" class="run-form" @submit.prevent>
          <el-form-item label="处理 Commit 上限">
            <el-input-number v-model="runForm.limit" :min="1" :step="20" controls-position="right"
              placeholder="留空 = 全量" style="width: 200px" />
            <span class="form-hint">留空处理时间窗内全部 Bug-fix Commit；首次建议先用小值（如 20）试跑</span>
          </el-form-item>
          <el-form-item label="最低候选置信度">
            <el-select v-model="runForm.minConfidence" style="width: 160px">
              <el-option label="LOW（召回最全）" value="LOW" />
              <el-option label="MEDIUM" value="MEDIUM" />
              <el-option label="HIGH（最精确）" value="HIGH" />
            </el-select>
          </el-form-item>
          <el-form-item label="时间窗（可选）">
            <el-date-picker v-model="runForm.since" type="date" value-format="YYYY-MM-DD"
              placeholder="起始日期" style="width: 170px" />
            <span class="date-sep">至</span>
            <el-date-picker v-model="runForm.until" type="date" value-format="YYYY-MM-DD"
              placeholder="截止日期" style="width: 170px" />
          </el-form-item>
          <el-form-item label="强制刷新缓存">
            <el-switch v-model="runForm.forceRefresh" />
            <span class="form-hint">忽略引擎已缓存的 diff / blame 结果重新计算（耗时显著增加）</span>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" :icon="VideoPlay" :loading="starting"
              :disabled="taskRunning" @click="handleStart">
              {{ taskRunning ? 'SZZ 分析进行中…' : '开始 SZZ 分析' }}
            </el-button>
          </el-form-item>
        </el-form>

        <el-steps v-if="task" :active="activeStepIndex" align-center :process-status="taskFailed ? 'error' : 'process'"
          class="run-steps">
          <el-step v-for="s in task.steps" :key="s.key" :title="s.label" :status="stepStatus(s.status)" />
        </el-steps>

        <div v-if="task" class="task-body">
          <div class="task-head">
            <el-tag :type="taskStatusType" size="small" effect="dark">{{ taskStatusLabel }}</el-tag>
            <span class="task-message">{{ task.message || '准备中…' }}</span>
            <el-tooltip v-if="taskRunning && etaHint" :content="etaHint" placement="top">
              <el-tag size="small" type="info" effect="plain">
                ETA ≈ {{ formatDuration(etaSeconds) }}
                <span v-if="task.stats?.eta?.paramsChanged" class="eta-changed">（参数已变）</span>
              </el-tag>
            </el-tooltip>
          </div>
          <el-progress :percentage="task.percent || 0" :status="taskFailed ? 'exception' : (taskSucceeded ? 'success' : undefined)"
            :stroke-width="16" text-inside />
          <el-alert v-if="task.status === 'FAILED' && task.error" type="error" :closable="false" show-icon
            title="SZZ 分析失败" :description="task.error" class="szz-alert" />
          <div v-if="taskSucceeded && task.result" class="run-result">
            <el-alert type="success" :closable="false" show-icon class="szz-alert"
              :title="`分析完成：导出缺陷诱导候选 ${task.result.candidateCount ?? 0} 个，请切换到「候选审核」`" />
            <div class="report-grid">
              <div class="report-item"><span>仓库 Commit 总数</span><b>{{ reportVal('commit_total') }}</b></div>
              <div class="report-item"><span>Bug-fix 候选数</span><b>{{ reportVal('bugfix_candidate_count') }}</b></div>
              <div class="report-item"><span>已处理修复提交</span><b>{{ reportVal('processed_fix_commit_count') }}</b></div>
              <div class="report-item"><span>删除行分析数</span><b>{{ reportVal('deleted_code_lines_analyzed') }}</b></div>
              <div class="report-item"><span>blame 成功 / 失败</span>
                <b>{{ reportVal('blame_success_count') }} / {{ reportVal('blame_failure_count') }}</b>
              </div>
              <div class="report-item"><span>未标注候选</span><b>{{ reportVal('unlabeled_inducing_candidates') }}</b></div>
              <div class="report-item"><span>已有标签冲突</span><b>{{ reportVal('existing_label_conflicts') }}</b></div>
              <div class="report-item">
                <span>DB 缺失证据</span>
                <b :class="{ 'report-warn': Number(reportNum('db_missing_evidence')) > 0 }">
                  {{ reportVal('db_missing_evidence') }}
                </b>
              </div>
              <div class="report-item"><span>耗时（秒）</span><b>{{ reportVal('runtime_seconds') }}</b></div>
            </div>
            <el-tooltip v-if="bszzInfo" :content="bszzInfo" placement="top">
              <el-tag size="small" type="info" effect="plain" class="bszz-tag">B-SZZ 已启用</el-tag>
            </el-tooltip>
            <el-alert v-if="Number(reportNum('db_missing_evidence')) > 0" type="warning"
              :closable="false" show-icon class="szz-alert"
              :title="`有 ${reportVal('db_missing_evidence')} 条 blame 证据对应提交不在数据库中（可能来自未同步的历史提交），已在候选聚合时跳过`" />
          </div>
        </div>
      </el-tab-pane>

      <!-- ===================== ② 候选审核 ===================== -->
      <el-tab-pane name="review">
        <template #label>
          <span class="tab-label"><span class="tab-no">2</span>候选审核</span>
        </template>

        <div v-if="!hasRun" class="empty-tip">
          <el-empty description="尚未运行 SZZ，请先在「运行 SZZ」发起分析" />
        </div>
        <template v-else>
          <div class="review-toolbar">
            <el-select v-model="filters.confidence" style="width: 150px" @change="onFilterSearch">
              <el-option label="全部置信度" value="ALL" />
              <el-option label="HIGH" value="HIGH" />
              <el-option label="MEDIUM" value="MEDIUM" />
              <el-option label="LOW" value="LOW" />
            </el-select>
            <el-select v-model="filters.decision" style="width: 140px" @change="onFilterSearch">
              <el-option label="全部审核态" value="ALL" />
              <el-option label="未审核" value="UNREVIEWED" />
              <el-option label="已接受" value="ACCEPT" />
              <el-option label="已驳回" value="REJECT" />
            </el-select>
            <el-input v-model="filters.keyword" style="width: 240px" placeholder="Hash / Commit Message"
              clearable @keyup.enter="onFilterSearch" @clear="onFilterSearch" />
            <el-button :icon="Search" @click="onFilterSearch">筛选</el-button>
            <el-button :icon="Refresh" @click="loadCandidates">刷新</el-button>
            <el-select v-model="evidenceLimit" style="width: 172px" title="每条候选最多展示的证据行数"
              @change="onEvidenceLimitChange">
              <el-option label="证据 10 条/候选" :value="10" />
              <el-option label="证据 20 条/候选" :value="20" />
              <el-option label="证据 50 条/候选" :value="50" />
              <el-option label="证据 100 条/候选" :value="100" />
              <el-option label="证据 200 条/候选" :value="200" />
            </el-select>
            <div class="toolbar-spacer"></div>
            <el-button type="success" plain @click="batchAccept('HIGH')">本页接受 HIGH</el-button>
            <el-button type="danger" plain @click="batchReject()">本页全部驳回</el-button>
            <el-button type="primary" :loading="reviewSaving" @click="saveReview">保存审核（试算）</el-button>
          </div>

          <div class="review-meta">
            <span>候选时间：<b>{{ runMeta.generatedAt || '--' }}</b></span>
            <span>当前筛选：<b>{{ candidateData.total ?? 0 }}</b> 条</span>
            <span>HIGH <b :class="distClass('HIGH')">{{ dist.HIGH ?? 0 }}</b></span>
            <span>MEDIUM <b class="dist-medium">{{ dist.MEDIUM ?? 0 }}</b></span>
            <span>LOW <b class="dist-low">{{ dist.LOW ?? 0 }}</b></span>
            <span class="meta-hint">参数 minConfidence={{ runMeta.params?.minConfidence || '--'
              }}，limit={{ runMeta.params?.limit ?? '全量' }}</span>
          </div>

          <el-table :data="candidateData.candidates || []" v-loading="candidatesLoading"
            row-key="inducingCommitId" class="candidate-table" border size="small"
            :row-class-name="candidateRowClass">
            <el-table-column type="expand">
              <template #default="{ row }">
                <div class="evidence-wrap">
                  <div class="evidence-title">
                    逐行 blame 证据（共 {{ row.evidenceTotal ?? row.evidenceCount ?? 0 }} 条，
                    当前展示 {{ row.evidence?.length ?? 0 }} 条，可在右上角调整上限）
                  </div>
                  <el-table :data="row.evidence" size="small" border>
                    <el-table-column label="修复提交" width="130">
                      <template #default="{ row: ev }">
                        <span class="mono">{{ shortHash(ev.fixCommitHash) }}</span>
                      </template>
                    </el-table-column>
                    <el-table-column label="被追溯文件 / 行" min-width="260">
                      <template #default="{ row: ev }">
                        <div class="mono file-path">{{ ev.filePath }}:{{ ev.lineNumberParent }}</div>
                        <div class="line-content">{{ ev.lineContent }}</div>
                      </template>
                    </el-table-column>
                    <el-table-column label="blame 作者 / 时间" width="190">
                      <template #default="{ row: ev }">
                        <div>{{ ev.blameAuthor || '--' }}</div>
                        <div class="muted">{{ ev.blameTime || '--' }}</div>
                      </template>
                    </el-table-column>
                    <el-table-column label="行类型" width="90">
                      <template #default="{ row: ev }">
                        <el-tag size="small" effect="plain">{{ ev.lineType || '--' }}</el-tag>
                      </template>
                    </el-table-column>
                  </el-table>
                </div>
              </template>
            </el-table-column>
            <el-table-column label="候选提交" min-width="240">
              <template #default="{ row }">
                <div class="mono commit-hash">{{ shortHash(row.inducingCommitHash) }}</div>
                <div class="commit-msg">{{ row.inducingCommitMessage || '(无提交说明)' }}</div>
                <div class="muted">{{ row.inducingCommitTime }}</div>
              </template>
            </el-table-column>
            <el-table-column label="置信度" width="92" align="center">
              <template #default="{ row }">
                <el-tag :type="confidenceType(row.confidence)" size="small" effect="dark">
                  {{ row.confidence }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="修复/证据" width="100" align="center">
              <template #default="{ row }">
                <div>{{ row.fixCommitCount }} 修复</div>
                <div class="muted">{{ row.evidenceCount }} 证据行</div>
              </template>
            </el-table-column>
            <el-table-column label="当前标签" width="120" align="center">
              <template #default="{ row }">
                <el-tag v-if="row.currentDefectLabel === 1" type="danger" size="small">缺陷</el-tag>
                <el-tag v-else-if="row.currentDefectLabel === 0" type="success" size="small">正常</el-tag>
                <el-tag v-else type="info" size="small">未标注</el-tag>
                <div v-if="row.currentLabelSource" class="muted source-text">{{ row.currentLabelSource }}</div>
              </template>
            </el-table-column>
            <el-table-column label="人工审核" width="250" align="center">
              <template #default="{ row }">
                <el-radio-group v-model="decisionMap[row.inducingCommitId].decision" size="small">
                  <el-radio-button value="ACCEPT">接受</el-radio-button>
                  <el-radio-button value="REJECT">驳回</el-radio-button>
                </el-radio-group>
                <el-button link type="info" size="small" @click="clearDecision(row)">清除</el-button>
                <el-popover :width="320" trigger="click" placement="left"
                  @before-enter="ensureDecisionSlot(row)">
                  <template #reference>
                    <el-button link size="small"
                      :type="decisionMap[row.inducingCommitId]?.note ? 'warning' : 'info'">
                      备注<span v-if="decisionMap[row.inducingCommitId]?.note"> ●</span>
                    </el-button>
                  </template>
                  <div class="note-pop">
                    <div class="note-pop-title">审核备注（最多 500 字，随决策保存）</div>
                    <el-input v-model="decisionMap[row.inducingCommitId].note" type="textarea"
                      :rows="4" maxlength="500" show-word-limit resize="none"
                      placeholder="如：误报原因 / 采纳依据，便于复审与驳回记忆闭环" />
                    <div class="note-pop-actions">
                      <el-button size="small" @click="decisionMap[row.inducingCommitId].note = ''">
                        清空
                      </el-button>
                      <el-button size="small" type="primary">完成</el-button>
                    </div>
                  </div>
                </el-popover>
              </template>
            </el-table-column>
          </el-table>

          <div class="pager-wrap">
            <el-pagination background layout="total, sizes, prev, pager, next, jumper"
              :total="Number(candidateData.total) || 0"
              :current-page="pagination.page" :page-size="pagination.pageSize"
              :page-sizes="[10, 20, 50]"
              @current-change="onPageChange" @size-change="onSizeChange" />
          </div>
        </template>
      </el-tab-pane>

      <!-- ===================== ③ 应用写入 ===================== -->
      <el-tab-pane name="apply">
        <template #label>
          <span class="tab-label"><span class="tab-no">3</span>应用写入</span>
        </template>

        <el-alert type="warning" :closable="false" show-icon class="szz-alert"
          title="写入规则：仅「接受」且当前 defect_label 为空的提交会被写为 defect_label=1、label_source=SZZ；MANUAL / DATASET 人工或数据集标签绝不覆盖；「驳回」仅记录审核结论，不写任何标签。" />

        <div v-if="reviewResult" class="apply-summary">
          <div class="summary-card accept">
            <b>{{ reviewResult.accepted ?? 0 }}</b><span>接受</span>
          </div>
          <div class="summary-card reject">
            <b>{{ reviewResult.rejected ?? 0 }}</b><span>驳回</span>
          </div>
          <div class="summary-card writable">
            <b>{{ reviewResult.wouldWrite ?? reviewResult.applied ?? 0 }}</b>
            <span>{{ reviewResult.mode === 'apply' ? '实际写入' : '预计可写入' }}</span>
          </div>
          <div class="summary-card blocked">
            <b>{{ (reviewResult.skipped?.length || 0) + (reviewResult.errors?.length || 0) }}</b>
            <span>跳过 / 异常</span>
          </div>
        </div>

        <div class="apply-actions">
          <el-button :icon="Search" :loading="reviewSaving" @click="saveReview">1. 保存并试算（不写库）</el-button>
          <el-button type="danger" :icon="CircleCheck" :loading="applying" :disabled="!reviewResult"
            @click="confirmApply">2. 确认写入缺陷标签</el-button>
          <span v-if="!reviewResult" class="form-hint">请先保存试算，确认接受 / 驳回与可写入数量无误后再写入</span>
        </div>

        <el-alert v-if="applyResult" type="success" :closable="false" show-icon class="szz-alert"
          :title="`写入完成：实际写入 ${applyResult.applied ?? 0} 条 SZZ 正样本标签，标签总览已同步刷新`" />

        <div v-if="reviewResult?.skipped?.length" class="issue-block">
          <div class="issue-title">跳过明细（{{ reviewResult.skipped.length }}）</div>
          <el-table :data="reviewResult.skipped" size="small" border>
            <el-table-column label="Commit ID" prop="commitId" width="120" />
            <el-table-column label="Hash" width="150">
              <template #default="{ row }"><span class="mono">{{ shortHash(row.commitHash) }}</span></template>
            </el-table-column>
            <el-table-column label="原因">
              <template #default="{ row }">{{ reasonText(row.reason) }}</template>
            </el-table-column>
          </el-table>
        </div>
        <div v-if="reviewResult?.errors?.length" class="issue-block">
          <div class="issue-title issue-danger">异常明细（{{ reviewResult.errors.length }}）</div>
          <el-table :data="reviewResult.errors" size="small" border>
            <el-table-column label="Commit ID" prop="commitId" width="120" />
            <el-table-column label="原因">
              <template #default="{ row }">{{ reasonText(row.reason) }}</template>
            </el-table-column>
          </el-table>
        </div>
      </el-tab-pane>

      <!-- ===================== ④ 标签总览 ===================== -->
      <el-tab-pane name="stats">
        <template #label>
          <span class="tab-label"><span class="tab-no">4</span>标签总览</span>
        </template>

        <div class="stats-toolbar">
          <el-button :icon="Refresh" :loading="statsLoading" @click="loadStats">刷新统计</el-button>
          <el-button type="primary" plain @click="$router.push('/models')">前往模型训练（XGBoost）</el-button>
          <span v-if="statsUpdatedAt" class="muted">更新于 {{ statsUpdatedAt }}</span>
        </div>

        <div class="stats-cards">
          <div class="stat-card total"><b>{{ stats.total ?? 0 }}</b><span>Commit 总数</span></div>
          <div class="stat-card positive"><b>{{ stats.positive ?? 0 }}</b><span>缺陷（1）</span></div>
          <div class="stat-card negative"><b>{{ stats.negative ?? 0 }}</b><span>正常（0）</span></div>
          <div class="stat-card unlabeled"><b>{{ stats.unlabeled ?? 0 }}</b><span>未标注</span></div>
        </div>

        <div class="source-title">标签来源分布 label_source</div>
        <div class="source-list">
          <div v-for="item in sourceItems" :key="item.key" class="source-item">
            <div class="source-head">
              <el-tag :type="item.type" size="small" effect="plain">{{ item.key }}</el-tag>
              <span class="muted">{{ item.desc }}</span>
              <b>{{ item.count }}</b>
            </div>
            <el-progress :percentage="sourcePercent(item.count)" :stroke-width="10"
              :show-text="false" :color="item.color" />
          </div>
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- 运行历史抽屉：参数 / 候选数 / 耗时，作为 ETA 与重跑参考 -->
    <el-drawer v-model="historyVisible" title="SZZ 运行历史（最近 10 次）" size="520px">
      <div v-loading="historyLoading">
        <el-empty v-if="!historyLoading && !historyRuns.length"
          description="暂无运行历史（成功运行后自动保留 7 天）" />
        <el-timeline v-else>
          <el-timeline-item v-for="(run, idx) in historyRuns" :key="(run.taskId || idx)"
            :timestamp="run.generatedAt" placement="top" type="primary">
            <div class="run-history-card">
              <div class="rh-row">
                <el-tag size="small" effect="plain">候选 {{ run.candidateCount ?? 0 }}</el-tag>
                <el-tag size="small" type="info" effect="plain">
                  耗时 {{ formatDuration(run.runtimeSeconds) }}
                </el-tag>
                <el-tag v-if="run.bugfixCandidateCount != null" size="small" type="warning"
                  effect="plain">修复提交 {{ run.processedFixCommitCount ?? 0 }}</el-tag>
              </div>
              <div class="rh-params">
                时间窗：{{ run.params?.since || '不限' }} ~ {{ run.params?.until || '不限' }}；
                minConfidence={{ run.params?.minConfidence || '--' }}；
                limit={{ run.params?.limit ?? '全量' }}；
                强制刷新={{ run.params?.forceRefresh ? '是' : '否' }}
              </div>
              <div v-if="run.confidenceDistribution" class="rh-dist">
                <span v-for="(n, lv) in run.confidenceDistribution" :key="lv" class="rh-dist-item">
                  {{ lv }}: <b>{{ n }}</b>
                </span>
              </div>
              <el-tag v-if="Number(run.dbMissingEvidence) > 0" size="small" type="danger"
                effect="plain" class="rh-missing">
                DB 缺失证据 {{ run.dbMissingEvidence }}
              </el-tag>
            </div>
          </el-timeline-item>
        </el-timeline>
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { CircleCheck, Clock, Refresh, Search, VideoPlay } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  getActiveSzzTask,
  getProjectLabelStats,
  getSzzCandidates,
  getSzzRuns,
  getSzzTask,
  startSzzTask,
  submitSzzDecisions
} from '@/api/szz'
import {
  buildDecisions,
  chunkDecisions,
  createChunkMerge,
  ensureDecisionSlot as ensureSlot,
  mergeChunkResult,
  seedDecisions as seedRows
} from '@/utils/szz-decisions'

const props = defineProps({
  projectId: { type: Number, required: true }
})

const router = useRouter()

const activeTab = ref('run')
const POLL_INTERVAL = 2500
let pollTimer = null

// ---------------- ① 运行 ----------------
const runForm = reactive({
  limit: null,
  minConfidence: 'LOW',
  since: '',
  until: '',
  forceRefresh: false
})
const starting = ref(false)
const task = ref(null)
const taskRunning = computed(() => {
  const s = task.value?.status
  return s === 'PENDING' || s === 'RUNNING'
})
const taskSucceeded = computed(() => task.value?.status === 'SUCCESS')
const taskFailed = computed(() => task.value?.status === 'FAILED')
const activeStepIndex = computed(() => {
  const steps = task.value?.steps || []
  if (taskSucceeded.value) return steps.length
  const idx = steps.findIndex(s => s.status === 'running')
  return idx >= 0 ? idx : 0
})
const taskStatusType = computed(() => {
  return { PENDING: 'info', RUNNING: 'warning', SUCCESS: 'success', FAILED: 'danger' }[task.value?.status] || 'info'
})
const taskStatusLabel = computed(() => {
  return { PENDING: '等待中', RUNNING: '执行中', SUCCESS: '已完成', FAILED: '失败' }[task.value?.status] || '执行中'
})

function stepStatus(status) {
  if (taskFailed.value) return 'error'
  return { pending: 'wait', running: 'process', done: 'finish' }[status] || 'wait'
}

function reportVal(key) {
  const v = task.value?.result?.report?.[key]
  return v ?? '--'
}

/** 报告数值（缺失返回 0，用于条件判断） */
function reportNum(key) {
  const v = task.value?.result?.report?.[key]
  return v ?? 0
}

/** B-SZZ 增强项说明（blame 忽略空白 / 行内移动检测 / 重命名相似度） */
const bszzInfo = computed(() => {
  const b = task.value?.result?.report?.bszz
  if (!b) return ''
  const sim = b.rename_similarity ?? b.renameSimilarity ?? 50
  return `B-SZZ 增强：blame ${b.ignore_whitespace ? '忽略空白差异(-w)' : '保留空白差异'}，`
    + `${b.detect_moves ? '检测行内移动/重命名(-M' + sim + '%)' : '未启移动检测'}`
})

const etaSeconds = computed(() => task.value?.stats?.eta?.lastRuntimeSeconds || 0)
const etaHint = computed(() => {
  const eta = task.value?.stats?.eta
  if (!eta?.lastRuntimeSeconds) return ''
  const base = `参考 ${eta.lastGeneratedAt || '上次'} 运行，耗时约 `
    + formatDuration(eta.lastRuntimeSeconds)
    + (eta.lastCandidateCount != null ? `，产出候选 ${eta.lastCandidateCount} 个` : '')
  return eta.paramsChanged ? base + '；本次参数有变化，实际耗时可能不同' : base
})

function formatDuration(seconds) {
  const s = Number(seconds) || 0
  if (s < 60) return `${s} 秒`
  const m = Math.floor(s / 60)
  const rest = s % 60
  return m < 60 ? `${m} 分 ${rest} 秒` : `${Math.floor(m / 60)} 时 ${m % 60} 分`
}

async function handleStart() {
  if (taskRunning.value || starting.value) return
  // 前端先拦一道日期先后，后端 model_validator 还会再校验（422）
  if (runForm.since && runForm.until && runForm.since > runForm.until) {
    ElMessage.warning('时间窗起始日期不能晚于截止日期')
    return
  }
  starting.value = true
  try {
    const payload = {
      projectId: props.projectId,
      limit: runForm.limit ?? null,
      minConfidence: runForm.minConfidence,
      since: runForm.since || null,
      until: runForm.until || null,
      forceRefresh: runForm.forceRefresh
    }
    const res = await startSzzTask(payload)
    task.value = null
    ElMessage.success('SZZ 分析已启动')
    startPolling(res.data.taskId)
  } catch (e) {
    // 409 进行中：直接接续轮询已有任务；taskId 缺失时退回 active 接口
    const existing = e?.response?.data?.data?.taskId
    if (existing) {
      ElMessage.info('该项目已有 SZZ 分析进行中，已自动接续进度')
      startPolling(existing)
    } else if (e?.response?.status === 409) {
      resumeActiveTask()
    }
  } finally {
    starting.value = false
  }
}

/**
 * 接续进行中任务（页面重新挂载 / 409 无 taskId 时使用）。
 * 活动任务查询本身静默失败，不打扰用户。
 */
async function resumeActiveTask() {
  try {
    const res = await getActiveSzzTask(props.projectId)
    const active = res?.data
    if (active && ['PENDING', 'RUNNING'].includes(active.status)) {
      startPolling(active.taskId)
      return true
    }
  } catch (e) {
    // 引擎不可用等场景：静默忽略
  }
  return false
}

/**
 * 启动轮询：连续失败 MAX_POLL_FAILURES 次才放弃（网络抖动 / 引擎短暂重启可自愈），
 * 不再静默吞掉——放弃时明确提示用户可点「刷新」恢复。
 */
const MAX_POLL_FAILURES = 3
let pollFailures = 0
// 轮询总时长上限：防止引擎任务卡死在 RUNNING（进程未重启但线程挂起）时无限轮询
const MAX_POLL_DURATION_MS = 30 * 60 * 1000
let pollStartedAt = 0

function startPolling(taskId) {
  stopPolling()
  pollFailures = 0
  pollStartedAt = Date.now()
  const tick = async () => {
    if (pollStartedAt && Date.now() - pollStartedAt > MAX_POLL_DURATION_MS) {
      stopPolling()
      ElMessage.warning('SZZ 分析超过 30 分钟仍未完成，已停止自动刷新。请检查引擎状态或稍后点「刷新」重试')
      return
    }
    try {
      const res = await getSzzTask(taskId)
      pollFailures = 0
      task.value = res.data
      if (res.data.status === 'SUCCESS') {
        stopPolling()
        ElMessage.success('SZZ 分析完成')
        await Promise.all([loadCandidates(), loadStats()])
      } else if (res.data.status === 'FAILED') {
        stopPolling()
      }
    } catch (e) {
      pollFailures += 1
      if (pollFailures >= MAX_POLL_FAILURES) {
        stopPolling()
        ElMessage.error(`SZZ 进度连续 ${MAX_POLL_FAILURES} 次拉取失败，已停止自动刷新，可稍后点「刷新」重试`)
      }
    }
  }
  tick()
  pollTimer = window.setInterval(tick, POLL_INTERVAL)
}

function stopPolling() {
  if (pollTimer) {
    window.clearInterval(pollTimer)
    pollTimer = null
  }
}

// ---------------- ② 候选审核 ----------------
const filters = reactive({ confidence: 'ALL', decision: 'ALL', keyword: '' })
// 服务端分页 + 每候选证据条数（引擎硬上限 200）
const pagination = reactive({ page: 1, pageSize: 20 })
const evidenceLimit = ref(20)
const candidatesLoading = ref(false)
const candidateData = ref({ total: 0, candidates: [], confidenceDistribution: {} })
const runMeta = reactive({ generatedAt: '', params: {} })
// key=commitId → { decision, note }（跨筛选 / 翻页保留未保存的本地编辑）
const decisionMap = reactive({})

const hasRun = computed(() => !!runMeta.generatedAt)
const dist = computed(() => candidateData.value.confidenceDistribution || {})

function distClass(level) {
  return level === 'HIGH' ? 'dist-high' : ''
}

function confidenceType(level) {
  return { HIGH: 'danger', MEDIUM: 'warning', LOW: 'info' }[level] || 'info'
}

/** 驳回行弱化样式，审核表一眼区分接受 / 驳回 */
function candidateRowClass({ row }) {
  return decisionMap[row.inducingCommitId]?.decision === 'REJECT' ? 'row-rejected' : ''
}

function onFilterSearch() {
  pagination.page = 1
  loadCandidates()
}

function onEvidenceLimitChange() {
  pagination.page = 1
  loadCandidates()
}

function onPageChange(page) {
  pagination.page = page
  loadCandidates()
}

function onSizeChange(size) {
  pagination.pageSize = size
  pagination.page = 1
  loadCandidates()
}

/** 打开备注弹层前行内槽位必须存在，避免 textarea 绑定到 undefined */
function ensureDecisionSlot(row) {
  ensureSlot(decisionMap, row.inducingCommitId)
}

async function loadCandidates() {
  candidatesLoading.value = true
  try {
    const res = await getSzzCandidates({
      projectId: props.projectId,
      confidence: filters.confidence,
      decision: filters.decision,
      keyword: filters.keyword,
      page: pagination.page,
      pageSize: pagination.pageSize,
      evidenceLimit: evidenceLimit.value
    }, { silent: true })
    candidateData.value = res.data
    pagination.page = Number(res.data.page) || pagination.page
    pagination.pageSize = Number(res.data.pageSize) || pagination.pageSize
    if (evidenceLimit.value !== Number(res.data.evidenceLimit)) {
      evidenceLimit.value = Number(res.data.evidenceLimit) || evidenceLimit.value
    }
    runMeta.generatedAt = res.data.generatedAt || ''
    runMeta.params = res.data.params || {}
    seedDecisions(res.data.candidates || [])
  } catch (e) {
    // 404 = 尚未运行（已 silent，不弹 toast）
    if (e?.response?.status !== 404) {
      ElMessage.error(e?.response?.data?.message || '候选加载失败')
    }
  } finally {
    candidatesLoading.value = false
  }
}

/**
 * 翻页拉取全量候选（pageSize 上限 200），用于保存 / 写入时汇总跨页决策。
 * 服务端已保存决策用于兜底，本地未保存编辑优先。
 */
async function fetchAllCandidates() {
  const all = []
  const pageSize = 200
  let page = 1
  let total = 0
  do {
    const res = await getSzzCandidates({
      projectId: props.projectId, confidence: 'ALL', decision: 'ALL', keyword: '',
      page, pageSize, evidenceLimit: 1
    }, { silent: true })
    const rows = res.data.candidates || []
    total = Number(res.data.total) || rows.length
    all.push(...rows)
    seedDecisions(rows)
    if (!rows.length) break
    page += 1
  } while (all.length < total)
  return all
}

/** 用服务端已保存决策初始化本地编辑表；已存在的本地编辑优先保留。 */
function seedDecisions(rows) {
  seedRows(decisionMap, rows)
}

function clearDecision(row) {
  decisionMap[row.inducingCommitId] = { decision: '', note: '' }
}

function batchAccept(level) {
  const rows = (candidateData.value.candidates || []).filter(c => !level || c.confidence === level)
  rows.forEach(c => {
    decisionMap[c.inducingCommitId] = {
      decision: 'ACCEPT',
      note: decisionMap[c.inducingCommitId]?.note || ''
    }
  })
  ElMessage.success(`已对本页 ${level} 候选批量接受（共 ${rows.length} 条，保存后生效；其他页不受影响）`)
}

function batchReject() {
  const rows = candidateData.value.candidates || []
  rows.forEach(c => {
    decisionMap[c.inducingCommitId] = {
      decision: 'REJECT',
      note: decisionMap[c.inducingCommitId]?.note || ''
    }
  })
  ElMessage.success(`已批量驳回本页候选（共 ${rows.length} 条，保存后生效；其他页不受影响）`)
}

/**
 * 汇总审核决策：翻页拉全量候选（忽略当前筛选），本地编辑优先，
 * 仅提交 ACCEPT / REJECT 非空项，避免把筛选外的旧编辑漏掉。
 */
async function collectDecisions() {
  const rows = await fetchAllCandidates()
  return buildDecisions(rows, decisionMap)
}

/** 引擎单次最多 500 条决策，超出时自动分片顺序提交并合并结果 */
async function submitDecisionsChunked(mode, decisions) {
  const merged = createChunkMerge(mode)
  for (const part of chunkDecisions(decisions)) {
    const res = await submitSzzDecisions({
      projectId: props.projectId, mode, decisions: part
    })
    mergeChunkResult(merged, res.data || {})
  }
  return merged
}

// ---------------- ③ 试算 / 写入 ----------------
const reviewSaving = ref(false)
const applying = ref(false)
const reviewResult = ref(null)
const applyResult = ref(null)

async function saveReview() {
  reviewSaving.value = true
  try {
    const decisions = await collectDecisions()
    if (!decisions.length) {
      ElMessage.warning('尚未做出任何审核（接受 / 驳回）')
      return
    }
    const data = await submitDecisionsChunked('review', decisions)
    reviewResult.value = data
    applyResult.value = null
    activeTab.value = 'apply'
    ElMessage.success(`试算完成：接受 ${data.accepted} / 驳回 ${data.rejected}，预计可写入 ${data.wouldWrite} 条`)
  } catch (e) {
    // 全局拦截器统一提示
  } finally {
    reviewSaving.value = false
  }
}

async function confirmApply() {
  try {
    await ElMessageBox.confirm(
      `确认写入？接受 ${reviewResult.value.accepted} 条中预计 ${reviewResult.value.wouldWrite} 条当前未标注，将写为 defect_label=1 / label_source=SZZ；MANUAL、DATASET 标签不会被覆盖。`,
      'SZZ 标签写入确认',
      { confirmButtonText: '确认写入', cancelButtonText: '取消', type: 'warning' }
    )
  } catch (e) {
    return
  }
  applying.value = true
  try {
    const decisions = await collectDecisions()
    const data = await submitDecisionsChunked('apply', decisions)
    reviewResult.value = data
    applyResult.value = data
    ElMessage.success(`写入完成：新增 SZZ 正样本标签 ${data.applied} 条`)
    // 写回后回到第一页，便于看到标签状态刷新
    pagination.page = 1
    await Promise.all([loadCandidates(), loadStats()])
  } catch (e) {
    // 全局拦截器统一提示
  } finally {
    applying.value = false
  }
}

function reasonText(reason) {
  if (!reason) return '--'
  if (reason.startsWith('PROTECTED_LABEL_SOURCE')) {
    const source = reason.split(':')[1] || ''
    return `已有受保护标签（${source}），不可覆盖`
  }
  const map = {
    ALREADY_SZZ: '此前已由 SZZ 写为正样本，幂等跳过',
    LABEL_CONFLICT: '该提交已有标签（defect_label 非空），跳过',
    COMMIT_NOT_FOUND: 'Commit 不存在或已被删除',
    NOT_IN_CANDIDATES: '不属于当前项目的本次候选集',
    UPDATE_GUARD_REJECTED: '写入守卫未命中（标签状态已变化），未写入'
  }
  return map[reason] || reason
}

// ---------------- ④ 标签总览 ----------------
const stats = ref({})
const statsLoading = ref(false)
const statsUpdatedAt = ref('')

const sourceItems = computed(() => {
  const by = stats.value.bySource || {}
  return [
    { key: 'SZZ', desc: 'SZZ 自动标注并经人工接受', count: by.SZZ || 0, type: 'warning', color: '#e6a23c' },
    { key: 'MANUAL', desc: '人工标注', count: by.MANUAL || 0, type: 'danger', color: '#f56c6c' },
    { key: 'DATASET', desc: '数据集自带标签', count: by.DATASET || 0, type: 'primary', color: '#409eff' },
    { key: 'NONE', desc: '无来源（含未标注）', count: by.NONE || 0, type: 'info', color: '#909399' }
  ]
})

function sourcePercent(count) {
  const total = stats.value.total || 0
  return total ? Math.round((count / total) * 100) : 0
}

async function loadStats() {
  statsLoading.value = true
  try {
    const res = await getProjectLabelStats(props.projectId)
    stats.value = res.data || {}
    statsUpdatedAt.value = new Date().toLocaleString('zh-CN', { hour12: false })
  } catch (e) {
    // 全局拦截器统一提示
  } finally {
    statsLoading.value = false
  }
}

// ---------------- 运行历史 ----------------
const historyVisible = ref(false)
const historyLoading = ref(false)
const historyRuns = ref([])

async function openHistory() {
  historyVisible.value = true
  historyLoading.value = true
  try {
    const res = await getSzzRuns(props.projectId, 10)
    historyRuns.value = res.data?.runs || []
  } catch (e) {
    historyRuns.value = []
  } finally {
    historyLoading.value = false
  }
}

// ---------------- 通用 ----------------
function shortHash(hash) {
  return hash ? String(hash).slice(0, 10) : '--'
}

onMounted(() => {
  loadCandidates()
  loadStats()
  // 接续本项目可能仍在运行的任务（刷新页面 / 重新进入面板不再断轮询）
  resumeActiveTask()
})

onUnmounted(stopPolling)
</script>

<style scoped>
.szz-panel {
  margin-top: 16px;
}

.panel-head-extra {
  display: flex;
  align-items: center;
  gap: 8px;
}

.szz-tabs {
  margin-top: 4px;
}

.tab-label {
  font-size: 14px;
}

.tab-no {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 18px;
  height: 18px;
  margin-right: 4px;
  border-radius: 50%;
  background: var(--el-color-primary);
  color: #fff;
  font-size: 12px;
}

.szz-alert {
  margin-bottom: 16px;
}

.form-hint {
  margin-left: 12px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.date-sep {
  margin: 0 8px;
  color: var(--el-text-color-secondary);
}

.run-form {
  max-width: 760px;
  margin-top: 8px;
}

.run-steps {
  margin: 8px 0 20px;
}

.task-body {
  max-width: 860px;
  margin: 0 auto;
}

.task-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 10px;
}

.task-message {
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.run-result {
  margin-top: 14px;
}

.report-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 10px;
  margin-top: 12px;
}

.report-item {
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  background: var(--el-fill-color-blank);
}

.report-item span {
  display: block;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-bottom: 4px;
}

.report-item b {
  font-size: 18px;
  color: var(--el-text-color-primary);
}

.empty-tip {
  padding: 30px 0;
}

.review-toolbar {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  flex-wrap: wrap;
}

.toolbar-spacer {
  flex: 1;
}

.review-meta {
  display: flex;
  align-items: center;
  gap: 18px;
  margin-bottom: 10px;
  font-size: 13px;
  color: var(--el-text-color-regular);
}

.review-meta b {
  color: var(--el-text-color-primary);
}

.dist-high {
  color: var(--el-color-danger);
}

.dist-medium {
  color: var(--el-color-warning);
}

.dist-low {
  color: var(--el-color-info);
}

.meta-hint {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.candidate-table {
  width: 100%;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 12px;
}

.commit-hash {
  color: var(--el-color-primary);
}

.commit-msg {
  margin: 2px 0;
  font-size: 13px;
  color: var(--el-text-color-primary);
  word-break: break-all;
}

.muted {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.source-text {
  margin-top: 2px;
}

.evidence-wrap {
  padding: 8px 16px 12px;
  background: var(--el-fill-color-light);
}

.evidence-title {
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--el-text-color-regular);
}

.file-path {
  word-break: break-all;
}

.line-content {
  margin-top: 2px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  word-break: break-all;
}

.apply-summary {
  display: flex;
  gap: 14px;
  margin: 16px 0;
}

.summary-card {
  flex: 1;
  padding: 16px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-lighter);
  text-align: center;
  background: var(--el-fill-color-blank);
}

.summary-card b {
  display: block;
  font-size: 26px;
  margin-bottom: 4px;
}

.summary-card span {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.summary-card.accept b {
  color: var(--el-color-success);
}

.summary-card.reject b {
  color: var(--el-color-danger);
}

.summary-card.writable b {
  color: var(--el-color-primary);
}

.summary-card.blocked b {
  color: var(--el-color-warning);
}

.apply-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 14px 0;
}

.issue-block {
  margin-top: 16px;
}

.issue-title {
  margin-bottom: 8px;
  font-weight: 600;
  color: var(--el-color-warning);
}

.issue-danger {
  color: var(--el-color-danger);
}

.stats-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 16px;
}

.stats-cards {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 12px;
}

.stat-card {
  padding: 20px;
  border-radius: 8px;
  border: 1px solid var(--el-border-color-lighter);
  text-align: center;
  background: var(--el-fill-color-blank);
}

.stat-card b {
  display: block;
  font-size: 30px;
  margin-bottom: 6px;
}

.stat-card span {
  font-size: 13px;
  color: var(--el-text-color-secondary);
}

.stat-card.positive b {
  color: var(--el-color-danger);
}

.stat-card.negative b {
  color: var(--el-color-success);
}

.stat-card.unlabeled b {
  color: var(--el-text-color-secondary);
}

.stat-card.total b {
  color: var(--el-color-primary);
}

.source-title {
  margin: 22px 0 12px;
  font-weight: 600;
}

.source-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
  max-width: 720px;
}

.source-head {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 4px;
}

.source-head b {
  margin-left: auto;
}

/* ---------------- SZZ 面板打磨新增样式 ---------------- */
.eta-changed {
  color: var(--el-color-warning);
}

.bszz-tag {
  margin-top: 10px;
}

.report-warn {
  color: var(--el-color-warning);
}

/* 驳回行弱化：浅红底 + 删除感，提示该行审核结论为驳回 */
:deep(.el-table .row-rejected td) {
  background-color: var(--el-color-danger-light-9) !important;
  color: var(--el-text-color-secondary);
}

:deep(.el-table .row-rejected:hover td) {
  background-color: var(--el-color-danger-light-8) !important;
}

.pager-wrap {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
}

.note-pop-title {
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 600;
}

.note-pop-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 8px;
}

.run-history-card .rh-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 6px;
}

.rh-params {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.6;
  word-break: break-all;
}

.rh-dist {
  margin-top: 4px;
  font-size: 12px;
}

.rh-dist-item {
  margin-right: 10px;
  color: var(--el-text-color-secondary);
}

.rh-missing {
  margin-top: 6px;
}

@media (max-width: 900px) {
  .report-grid {
    grid-template-columns: repeat(2, 1fr);
  }

  .stats-cards {
    grid-template-columns: repeat(2, 1fr);
  }

  .apply-summary {
    flex-wrap: wrap;
  }

  .summary-card {
    flex: 0 0 calc(50% - 7px);
  }
}
</style>
