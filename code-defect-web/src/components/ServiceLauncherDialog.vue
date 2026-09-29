<template>
  <el-dialog v-model="visible" width="1160px" top="2vh" align-center append-to-body class="service-launcher-dialog"
    :close-on-click-modal="false" @closed="handleClosed">
    <!-- ================= 自绘头部 ================= -->
    <template #header>
      <div class="slc-header">
        <span class="slc-header__badge">
          <el-icon :size="22">
            <Tools />
          </el-icon>
        </span>
        <div class="slc-header__text">
          <h3 class="slc-header__title">服务启动中心</h3>
          <h3 class="slc-header__title">Service Startup Center</h3>
          <p class="slc-header__subtitle">管理系统核心服务的启动与运行状态，确保系统正常运行。</p>
        </div>
        <div class="slc-header__extra">
          <span class="slc-header__clock">
            <el-icon :size="13">
              <Clock />
            </el-icon>
            当前时间 {{ nowText }}
          </span>
          <el-button size="small" :loading="detecting" @click="detectAll(true)">
            <el-icon v-if="!detecting" :size="13">
              <Refresh />
            </el-icon>
            刷新状态
          </el-button>
        </div>
      </div>
    </template>

    <div class="slc-body">
      <!-- ============ 左列：服务卡 + 一键启动 + 日志 ============ -->
      <div class="slc-main">
        <div class="slc-cards">
          <div v-for="svc in serviceCards" :key="svc.key" class="svc-card" :class="`svc-card--${svc.tone}`">
            <div class="svc-card__head">
              <span class="svc-card__icon" :class="`svc-card__icon--${svc.tone}`">
                <!-- Spring Boot：官方图标 SVG（本地资源）；AI Engine：芯片图标 -->
                <img v-if="svc.key === 'spring-boot'" :src="springBootIcon" width="26" height="26" alt="Spring Boot" />
                <el-icon v-else :size="22">
                  <Cpu />
                </el-icon>
              </span>
              <div class="svc-card__meta">
                <div class="svc-card__name-row">
                  <span class="svc-card__name">{{ svc.name }}</span>
                  <span class="svc-badge" :class="badgeClass(svc.key)">
                    <i v-if="isBusy(svc.key)" class="svc-badge__spinner" />
                    {{ badgeText(svc.key) }}
                  </span>
                </div>
                <p class="svc-card__desc">{{ svc.desc }}</p>
              </div>
            </div>
            <div class="svc-card__metrics">
              <div class="svc-metric">
                <span class="svc-metric__label">运行端口</span>
                <span class="svc-metric__value">{{ svc.port }}</span>
              </div>
              <div class="svc-metric">
                <span class="svc-metric__label">运行时长</span>
                <span class="svc-metric__value">{{ uptimeText(svc.key) }}</span>
              </div>
            </div>
            <div class="svc-card__actions">
              <el-button type="primary" class="svc-btn" :class="`svc-btn--${svc.tone}`" :loading="isBusy(svc.key)"
                @click="operate(svc.key)">
                <el-icon v-if="!isBusy(svc.key)" :size="13">
                  <RefreshRight />
                </el-icon>
                重新启动
              </el-button>
              <el-button class="svc-btn svc-btn--ghost" :disabled="isBusy(svc.key)" @click="detectAll(true)">
                <el-icon :size="13">
                  <Search />
                </el-icon>
                检测状态
              </el-button>
              <el-button class="svc-btn svc-btn--danger" :disabled="stateOf(svc.key) !== 'running' || isBusy(svc.key)"
                @click="stop(svc.key)">
                <el-icon :size="13">
                  <SwitchButton />
                </el-icon>
                停止服务
              </el-button>
            </div>
          </div>
        </div>

        <!-- 一键重启全部 -->
        <div class="slc-startall">
          <span class="slc-startall__icon">
            <el-icon :size="18">
              <Tools />
            </el-icon>
          </span>
          <div class="slc-startall__text">
            <span class="slc-startall__title">一键重启全部服务</span>
            <span class="slc-startall__desc">同时重启 Spring Boot 和 FastAPI 服务（按顺序执行）</span>
          </div>
          <el-button type="primary" class="slc-startall__btn" :loading="startingAll" @click="startAll">
            <el-icon v-if="!startingAll" :size="13">
              <Tools />
            </el-icon>
            重启全部服务
          </el-button>
        </div>

        <!-- 服务启动日志 -->
        <div class="slc-logs">
          <div class="slc-logs__head">
            <span class="slc-logs__title">
              <el-icon :size="14">
                <Document />
              </el-icon>
              服务启动日志
            </span>
            <el-button size="small" text @click="clearLogs">
              <el-icon :size="13">
                <Delete />
              </el-icon>
              清空日志
            </el-button>
          </div>
          <div ref="logsEl" class="slc-logs__terminal">
            <p v-for="(item, idx) in logs" :key="idx" class="log-line" :class="`is-${item.type}`">
              <span class="log-line__time">{{ item.time }}</span>
              <span class="log-line__icon">
                <el-icon v-if="item.type === 'success'">
                  <CircleCheckFilled />
                </el-icon>
                <el-icon v-else-if="item.type === 'error'">
                  <CircleCloseFilled />
                </el-icon>
                <el-icon v-else-if="item.type === 'step'" class="log-spin">
                  <Loading />
                </el-icon>
                <el-icon v-else>
                  <Clock />
                </el-icon>
              </span>
              <span class="log-line__text">{{ item.text }}</span>
            </p>
            <p v-if="!logs.length" class="log-line is-empty">暂无日志，点击「刷新状态」或「重启全部服务」开始</p>
          </div>
        </div>
      </div>

      <!-- ============ 右列：大卡片（背景图.jpg 铺满整卡，内嵌标题/服务小卡片/温馨提示） ============ -->
      <div class="slc-side">
        <div class="slc-side__head">
          <h4 class="slc-side__headline" :class="overallClass">{{ overallTitle }}</h4>
          <p class="slc-side__subline">{{ overallDesc }}</p>
        </div>
        <ul class="slc-side__list">
          <li v-for="svc in serviceCards" :key="svc.key" class="slc-side__item">
            <i class="slc-side__dot" :class="dotClass(svc.key)" />
            <div class="slc-side__item-text">
              <span class="slc-side__item-name">{{ svc.name }}</span>
              <span class="slc-side__item-port">{{ svc.port }}</span>
            </div>
            <span class="svc-badge svc-badge--sm" :class="badgeClass(svc.key)">{{ badgeText(svc.key) }}</span>
          </li>
        </ul>
        <div class="slc-side__tips">
          <span class="slc-side__tips-title">
            <el-icon :size="13">
              <InfoFilled />
            </el-icon>
            温馨提示
          </span>
          <ul>
            <li>请确保服务器网络畅通</li>
            <li>如需重启服务，请先停止相关业务</li>
            <li>端口占用或启动失败可查看日志排查</li>
          </ul>
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<script setup>
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import {
  CircleCheckFilled,
  CircleCloseFilled,
  Clock,
  Cpu,
  Delete,
  Document,
  InfoFilled,
  Tools,
  Loading,
  Refresh,
  RefreshRight,
  Search,
  SwitchButton
} from '@element-plus/icons-vue'
import { startOneService, stopOneService } from '@/api/manager'
import { probeServices } from '@/utils/serviceProbe'
import springBootIcon from '@/assets/spring-boot.svg'
import { ElMessageBox } from 'element-plus'

const props = defineProps({
  modelValue: { type: Boolean, default: false }
})
const emit = defineEmits(['update:modelValue', 'closed'])

const visible = computed({
  get: () => props.modelValue,
  set: (v) => emit('update:modelValue', v)
})

/* ---------------- 服务卡定义 ---------------- */
const serviceCards = [
  {
    key: 'spring-boot',
    name: 'Spring Boot Backend',
    desc: '业务逻辑处理与数据持久化服务',
    port: 8080,
    tone: 'green'
  },
  {
    key: 'fast-api',
    name: 'AI Engine',
    desc: 'FastAPI / LLM & ML 模型推理与服务',
    port: 8000,
    tone: 'violet'
  }
]

/* ---------------- 状态机 ----------------
 * checking → running / stopped / unknown
 * starting / restarting / stopping（操作中）→ running / stopped / failed
 */
const STATUS = {
  CHECKING: 'checking',
  RUNNING: 'running',
  STOPPED: 'stopped',
  STARTING: 'starting',
  RESTARTING: 'restarting',
  STOPPING: 'stopping',
  FAILED: 'failed',
  UNKNOWN: 'unknown' // Manager 不可达 / 检测请求失败：状态未知（并非"启动失败"）
}

const states = ref({
  'spring-boot': { status: STATUS.CHECKING, startedAt: null },
  'fast-api': { status: STATUS.CHECKING, startedAt: null }
})

const detecting = ref(false)
const startingAll = ref(false)

function stateOf(key) {
  return states.value[key].status
}

function isBusy(key) {
  // CHECKING 也算忙：检测期间禁用所有操作按钮，防止在途检测结果回写时
  // 覆盖 STARTING/STOPPING 状态（竞态）
  return [STATUS.STARTING, STATUS.RESTARTING, STATUS.STOPPING, STATUS.CHECKING].includes(stateOf(key))
}

const BUSY_TEXT = {
  [STATUS.STARTING]: '启动中…',
  [STATUS.RESTARTING]: '重启中…',
  [STATUS.STOPPING]: '停止中…'
}
const BADGE_TEXT = {
  [STATUS.CHECKING]: '检测中',
  [STATUS.RUNNING]: '运行中',
  [STATUS.STOPPED]: '未启动',
  [STATUS.FAILED]: '启动失败',
  [STATUS.UNKNOWN]: '检测失败',
  ...BUSY_TEXT
}

function badgeText(key) {
  return BADGE_TEXT[stateOf(key)] || '未知'
}

function badgeClass(key) {
  const s = stateOf(key)
  return {
    'is-running': s === STATUS.RUNNING,
    'is-stopped': s === STATUS.STOPPED,
    'is-failed': s === STATUS.FAILED || s === STATUS.UNKNOWN,
    'is-busy': s === STATUS.STARTING || s === STATUS.RESTARTING || s === STATUS.STOPPING || s === STATUS.CHECKING
  }
}

function dotClass(key) {
  const s = stateOf(key)
  if (s === STATUS.RUNNING) return 'is-ok'
  if (s === STATUS.FAILED || s === STATUS.UNKNOWN) return 'is-fail'
  if (s === STATUS.STARTING || s === STATUS.RESTARTING || s === STATUS.STOPPING || s === STATUS.CHECKING) return 'is-busy'
  return 'is-idle'
}

/* ---------------- 时钟 ---------------- */
const nowText = ref('')
let clockTimer = null

function tick() {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  nowText.value = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

/** 运行时长：托管启动的进程按 startedAt 计时，外部启动显示 -- */
function uptimeText(key) {
  const st = states.value[key]
  if (st.status !== STATUS.RUNNING || !st.startedAt) return '--'
  const seconds = Math.max(0, Math.floor((Date.now() - new Date(st.startedAt).getTime()) / 1000))
  const d = Math.floor(seconds / 86400)
  const h = Math.floor((seconds % 86400) / 3600)
  const m = Math.floor((seconds % 3600) / 60)
  const s = seconds % 60
  if (d > 0) return `${d}天 ${h}小时 ${m}分钟`
  if (h > 0) return `${h}小时 ${m}分钟 ${s}秒`
  if (m > 0) return `${m}分钟 ${s}秒`
  return `${s}秒`
}

/* ---------------- 日志 ---------------- */
const logs = ref([])
const logsEl = ref(null)

function shortTime() {
  return new Date().toTimeString().slice(0, 8)
}

function addLog(type, text) {
  logs.value.push({ time: shortTime(), type, text })
  if (logs.value.length > 400) {
    logs.value.splice(0, logs.value.length - 400)
  }
  // 等渲染完成后滚动到底部
  requestAnimationFrame(() => {
    logsEl.value?.scrollTo({ top: logsEl.value.scrollHeight })
  })
}

/** 网络异常归类：Manager 客户端已转译为友好提示，这里仅做兜底 */
function netErrMsg(e) {
  return e?.message || '请求异常（超时或网络错误），请稍后重试'
}

function appendLogs(lines) {
  for (const raw of lines || []) {
    const text = String(raw).replace(/^\d{2}:\d{2}:\d{2}\s+/, '')
    let type = 'info'
    if (/失败|错误|error|超时|异常|占用|未完成|未释放/i.test(text)) type = 'error'
    else if (/成功|已运行|已在运行|已释放|完成/i.test(text)) type = 'success'
    else if (/正在|开始|准备|请稍候|转出|提示/i.test(text)) type = 'step'
    addLog(type, text)
  }
}

function clearLogs() {
  logs.value = []
}

/* ---------------- 检测 / 启动 / 重启 ---------------- */

function applyRuntime(key, runtime) {
  // Manager 返回的 startedAt 为 epoch 秒（psutil create_time），转为毫秒便于计时
  const startedMs = runtime?.running && typeof runtime?.startedAt === 'number'
    ? runtime.startedAt * 1000
    : null
  states.value[key] = {
    status: runtime?.running ? STATUS.RUNNING : STATUS.STOPPED,
    startedAt: startedMs
  }
}

async function detectAll(withLog = false) {
  if (detecting.value) return
  detecting.value = true
  if (withLog) addLog('step', '开始检测服务状态 ...')
  states.value['spring-boot'].status = STATUS.CHECKING
  states.value['fast-api'].status = STATUS.CHECKING
  try {
    // 前端自检测：Manager 在线取完整信息（PID/startedAt），离线时直连探测端口
    const result = await probeServices()
    const sb = result.data['spring-boot']
    const fa = result.data['fast-api']
    applyRuntime('spring-boot', sb)
    applyRuntime('fast-api', fa)
    if (withLog) {
      const sourceText = result.source === 'manager' ? 'Manager 检测' : '前端直连检测'
      addLog('info', `检测来源：${sourceText}`)
      addLog(sb?.running ? 'success' : 'info', `Spring Boot (8080) ${sb?.running ? '端口正常，服务已运行' : '未运行'}`)
      addLog(fa?.running ? 'success' : 'info', `FastAPI (8000) ${fa?.running ? '端口正常，服务已运行' : '未运行'}`)
    }
  } catch (e) {
    // 两路检测均异常（理论上直连探测不会抛错，这里仅兜底）
    states.value['spring-boot'].status = STATUS.UNKNOWN
    states.value['fast-api'].status = STATUS.UNKNOWN
    if (withLog) addLog('error', e?.message || '状态检测失败')
  } finally {
    detecting.value = false
  }
}

/** 重启单个服务：running → 先停后启；stopped → 直接拉起（停止状态的重启等价于启动） */
async function operate(key) {
  if (isBusy(key)) return
  const wasRunning = stateOf(key) === STATUS.RUNNING
  const name = serviceCards.find((s) => s.key === key).name
  states.value[key].status = STATUS.RESTARTING
  addLog('step', `正在重启 ${name} ...`)
  try {
    if (wasRunning) {
      const stopRes = await stopOneService(key)
      appendLogs(stopRes?.data?.logs)
      if (stopRes?.code !== 200 || !stopRes?.data?.success) {
        states.value[key].status = STATUS.FAILED
        addLog('error', stopRes?.data?.message || stopRes?.message || `${name} 停止失败，已取消重启`)
        return
      }
    }
    const res = await startOneService(key)
    const outcome = res.data || {}
    appendLogs(outcome.logs)
    if (res.code === 200 && outcome.success) {
      addLog('success', outcome.message || `${name} 操作完成`)
    } else {
      states.value[key].status = STATUS.FAILED
      addLog('error', outcome.message || res.message || `${name} 操作失败`)
      return
    }
  } catch (e) {
    states.value[key].status = STATUS.FAILED
    const msg = netErrMsg(e)
    addLog('error', `${name} ${msg}`)
    if (msg.includes('未运行')) {
      addLog('warn', '恢复方法：在项目根目录执行 start-all.ps1，或运行 python code-defect-engine/manager/manager.py 启动 Manager 后重试')
    }
    return
  }
  // 操作完成后复核真实状态
  await detectAll(false)
}

/** 停止单个服务：由 Manager 杀进程树，两个服务均可正常停止并随时重新拉起 */
async function stop(key) {
  if (isBusy(key)) return
  const name = serviceCards.find((s) => s.key === key).name
  if (stateOf(key) !== STATUS.RUNNING) {
    addLog('warn', `${name} 未在运行，无需停止`)
    return
  }
  try {
    await ElMessageBox.confirm(
      `确认停止 ${name}？停止期间相关功能将不可用，可随时在本页面重新启动。`,
      '停止服务',
      { type: 'warning', confirmButtonText: '确认停止', cancelButtonText: '取消', autofocus: false }
    )
  } catch {
    return
  }
  states.value[key].status = STATUS.STOPPING // 进入「停止中」操作态
  addLog('step', `正在停止 ${name} ...`)
  try {
    const res = await stopOneService(key)
    const outcome = res.data || {}
    appendLogs(outcome.logs)
    if (res.code === 200 && outcome.success) {
      addLog('success', outcome.message || `${name} 已停止`)
    } else {
      addLog('error', outcome.message || res.message || `${name} 停止失败`)
    }
  } catch (e) {
    addLog('error', netErrMsg(e))
  }
  await detectAll(false)
}

/** 一键重启全部：按顺序 Spring Boot → FastAPI（串行，保证日志时序） */
async function startAll() {
  if (startingAll.value) return
  startingAll.value = true
  addLog('step', '开始按顺序重启全部服务（Spring Boot → FastAPI）...')
  try {
    await operate('spring-boot')
    await operate('fast-api')
    const allOk = stateOf('spring-boot') === STATUS.RUNNING && stateOf('fast-api') === STATUS.RUNNING
    if (allOk) {
      addLog('success', '所有服务已重启完成！')
    } else {
      addLog('error', '部分服务未能恢复，请查看上方日志定位原因')
    }
  } finally {
    startingAll.value = false
  }
}

/* ---------------- 侧栏汇总 ---------------- */
const overallOk = computed(
  () => stateOf('spring-boot') === STATUS.RUNNING && stateOf('fast-api') === STATUS.RUNNING
)
const overallFail = computed(
  () =>
    stateOf('spring-boot') === STATUS.FAILED ||
    stateOf('fast-api') === STATUS.FAILED ||
    stateOf('spring-boot') === STATUS.UNKNOWN ||
    stateOf('fast-api') === STATUS.UNKNOWN
)
const overallClass = computed(() =>
  overallOk.value ? 'is-ok' : overallFail.value ? 'is-fail' : 'is-warn'
)
const overallTitle = computed(() =>
  overallOk.value ? '服务运行正常' : overallFail.value ? '服务存在异常' : '部分服务未运行'
)
const overallDesc = computed(() =>
  overallOk.value
    ? '系统核心服务已全部启动并正常运行'
    : overallFail.value
      ? '存在启动失败的服务，请查看启动日志排查'
      : '部分核心服务未运行，可一键重启全部服务'
)

/* ---------------- 打开 / 关闭 ---------------- */
watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      tick()
      clockTimer = setInterval(tick, 1000)
      clearLogs()
      detectAll(true)
    } else if (clockTimer) {
      clearInterval(clockTimer)
      clockTimer = null
    }
  }
)

function handleClosed() {
  emit('closed')
}

onBeforeUnmount(() => {
  if (clockTimer) clearInterval(clockTimer)
})
</script>

<style scoped>
/* =========================================================
   头部
   ========================================================= */

.slc-header {
  display: flex;
  align-items: center;
  gap: 14px;
}

.slc-header__badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 46px;
  height: 46px;
  border-radius: 12px;
  flex-shrink: 0;
  color: #ffffff;
  background: linear-gradient(135deg, #1677ff 0%, #3a86ff 100%);
  box-shadow: 0 6px 16px rgba(22, 119, 255, 0.28);
}

.slc-header__text {
  flex: 1;
  min-width: 0;
}

.slc-header__title {
  margin: 0 0 3px;
  font-size: 19px;
  font-weight: 700;
  color: #16213a;
}

.slc-header__subtitle {
  margin: 0;
  font-size: 12.5px;
  color: #86909c;
}

.slc-header__extra {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-shrink: 0;
}

.slc-header__clock {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12px;
  color: #4e5969;
  font-family: 'JetBrains Mono', Consolas, monospace;
}

/* =========================================================
   主体两栏
   ========================================================= */

.slc-body {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 292px;
  gap: 16px;
}

.slc-main {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}

/* ---------------- 服务卡 ---------------- */

.slc-cards {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}

.svc-card {
  border: 1px solid #e8eefc;
  border-radius: 14px;
  background: linear-gradient(180deg, #ffffff 0%, #f8faff 100%);
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 12px;
  transition: box-shadow 0.2s ease;
}

.svc-card:hover {
  box-shadow: 0 8px 22px rgba(46, 107, 255, 0.1);
}

.svc-card__head {
  display: flex;
  gap: 10px;
  align-items: flex-start;
}

.svc-card__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 11px;
  flex-shrink: 0;
}

.svc-card__icon--green {
  background: #e8f8ef;
  color: #23a75f;
  box-shadow: inset 0 0 0 1px rgba(35, 167, 95, 0.16);
}

.svc-card__icon--violet {
  background: #f1eeff;
  color: #7b5cff;
  box-shadow: inset 0 0 0 1px rgba(123, 92, 255, 0.2);
}

.svc-card__meta {
  min-width: 0;
  flex: 1;
}

.svc-card__name-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.svc-card__name {
  font-size: 15px;
  font-weight: 700;
  color: #1d2129;
}

.svc-card__desc {
  margin: 4px 0 0;
  font-size: 12px;
  color: #86909c;
  line-height: 1.5;
}

/* 状态徽章 */
.svc-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 10px;
  border-radius: 999px;
  font-size: 12px;
  white-space: nowrap;
  flex-shrink: 0;
}

.svc-badge--sm {
  height: 20px;
  padding: 0 8px;
  font-size: 11px;
}

.svc-badge.is-running {
  color: #00b42a;
  background: #e8ffea;
}

.svc-badge.is-stopped {
  color: #86909c;
  background: #f2f3f5;
}

.svc-badge.is-busy {
  color: #1677ff;
  background: #e8f1ff;
}

.svc-badge.is-failed {
  color: #f53f3f;
  background: #ffece8;
}

.svc-badge__spinner {
  width: 10px;
  height: 10px;
  border-radius: 50%;
  border: 1.5px solid rgba(22, 119, 255, 0.25);
  border-top-color: #1677ff;
  animation: svc-spin 0.8s linear infinite;
}

@keyframes svc-spin {
  to {
    transform: rotate(360deg);
  }
}

/* 指标 */
.svc-card__metrics {
  display: flex;
  gap: 12px;
}

.svc-metric {
  flex: 1;
  background: #f7f9fe;
  border: 1px solid #eef2fb;
  border-radius: 10px;
  padding: 8px 12px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.svc-metric__label {
  font-size: 11.5px;
  color: #86909c;
}

.svc-metric__value {
  font-size: 16px;
  font-weight: 700;
  color: #1d2129;
  font-family: 'JetBrains Mono', Consolas, monospace;
}

/* 操作按钮 */
.svc-card__actions {
  display: flex;
  gap: 10px;
}

.svc-btn {
  flex: 1;
  border-radius: 9px;
  font-weight: 500;
}

.svc-btn--green {
  background: linear-gradient(135deg, #23a75f 0%, #3cbf75 100%);
  border-color: transparent;
  box-shadow: 0 4px 12px rgba(35, 167, 95, 0.24);
}

.svc-btn--green:hover {
  background: linear-gradient(135deg, #1e9553 0%, #35ad69 100%);
}

.svc-btn--violet {
  background: linear-gradient(135deg, #7b5cff 0%, #9a7bff 100%);
  border-color: transparent;
  box-shadow: 0 4px 12px rgba(123, 92, 255, 0.24);
}

.svc-btn--violet:hover {
  background: linear-gradient(135deg, #6c4df2 0%, #8a6bff 100%);
}

.svc-btn--ghost {
  color: #4e5969;
  background: #ffffff;
  border-color: #e5e6eb;
}

/* 停止服务：红色危险操作 */
.svc-btn--danger {
  color: #f53f3f;
  background: #fff7f7;
  border-color: #fbd0d0;
}

.svc-btn--danger:hover:not(.is-disabled) {
  color: #ffffff;
  background: linear-gradient(135deg, #f53f3f 0%, #f76560 100%);
  border-color: transparent;
}

/* ---------------- 一键启动 ---------------- */

.slc-startall {
  display: flex;
  align-items: center;
  gap: 12px;
  border: 1px solid #e8eefc;
  border-radius: 14px;
  background: linear-gradient(100deg, #f2f7ff 0%, #ffffff 55%);
  padding: 13px 16px;
}

.slc-startall__icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 11px;
  color: #ffffff;
  flex-shrink: 0;
  background: linear-gradient(135deg, #2e6bff 0%, #5f8bff 100%);
  box-shadow: 0 5px 14px rgba(46, 107, 255, 0.26);
}

.slc-startall__text {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.slc-startall__title {
  font-size: 14.5px;
  font-weight: 700;
  color: #1d2129;
}

.slc-startall__desc {
  font-size: 12px;
  color: #86909c;
  margin-top: 2px;
}

.slc-startall__btn {
  border-radius: 9px;
  font-weight: 500;
  box-shadow: 0 4px 12px rgba(46, 107, 255, 0.22);
}

/* ---------------- 日志终端 ---------------- */

.slc-logs {
  border: 1px solid #e8eefc;
  border-radius: 14px;
  background: #ffffff;
  overflow: hidden;
}

.slc-logs__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 14px 8px;
}

.slc-logs__title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13.5px;
  font-weight: 700;
  color: #1d2129;
}

.slc-logs__terminal {
  margin: 0 12px 12px;
  height: 255px;
  overflow-y: auto;
  border-radius: 10px;
  background: #f7f9fc;
  border: 1px solid #eef2f8;
  padding: 12px 14px;
  font-family: 'JetBrains Mono', Consolas, 'Courier New', monospace;
}

.log-line {
  margin: 0;
  padding: 2px 0;
  font-size: 12px;
  line-height: 1.6;
  display: flex;
  align-items: baseline;
  gap: 8px;
}

.log-line__time {
  color: #9aa7bd;
  flex-shrink: 0;
}

.log-line__icon {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
  font-size: 13px;
  transform: translateY(2px);
}

.log-line__icon .el-icon {
  font-size: 13px;
}

.log-line__text {
  word-break: break-all;
  white-space: pre-wrap;
  color: #3a4a63;
}

.log-line.is-success .log-line__icon,
.log-line.is-success .log-line__text {
  color: #23a75f;
}

.log-line.is-error .log-line__icon,
.log-line.is-error .log-line__text {
  color: #f53f3f;
}

.log-line.is-step .log-line__icon,
.log-line.is-step .log-line__text {
  color: #1677ff;
}

.log-line.is-warn .log-line__icon,
.log-line.is-warn .log-line__text {
  color: #ff9a2e;
}

.log-line.is-info .log-line__icon {
  color: #9aa7bd;
}

.log-line.is-empty {
  color: #9aa7bd;
}

.log-spin {
  animation: log-rotate 1.2s linear infinite;
}

@keyframes log-rotate {
  to {
    transform: rotate(360deg);
  }
}

/* ---------------- 右侧状态栏 ---------------- */

.slc-side {
  display: flex;
  flex-direction: column;
  gap: 12px;
  min-width: 0;
}

/* =========================================================
   右列：背景图.jpg 即一张完整大卡片设计（顶部插画 + 渐白底部），
   整列以它为背景铺满，标题、服务小卡片、温馨提示均嵌在卡上。
   ========================================================= */

.slc-side {
  position: relative;
  display: flex;
  flex-direction: column;
  justify-content: flex-end;
  /* 文字与卡片贴底，多余空间留给顶部插画 */
  gap: 14px;
  min-width: 0;
  border: 1px solid #e8eefc;
  border-radius: 16px;
  overflow: hidden;
  padding: 20px 14px 14px;
  background:
    url('../../images/背景图.jpg') center top / cover no-repeat,
    linear-gradient(180deg, #eef4ff 0%, #ffffff 62%);
}

/* 轻雾化蒙版：插画自然透出，同时保证下方卡片与文字可读 */
.slc-side::before {
  content: '';
  position: absolute;
  inset: 0;
  background: linear-gradient(180deg,
      rgba(255, 255, 255, 0) 26%,
      rgba(255, 255, 255, 0.34) 44%,
      rgba(255, 255, 255, 0.6) 100%);
  pointer-events: none;
}

.slc-side>* {
  position: relative;
  z-index: 1;
}

.slc-side__head {
  text-align: center;
  padding: 0 6px;
}

.slc-side__headline {
  margin: 0 0 4px;
  font-size: 15px;
  font-weight: 700;
  color: #1d2129;
}

.slc-side__headline.is-ok {
  color: #00b42a;
}

.slc-side__headline.is-fail {
  color: #f53f3f;
}

.slc-side__headline.is-warn {
  color: #ff7d00;
}

.slc-side__subline {
  margin: 0;
  font-size: 12px;
  color: #86909c;
  line-height: 1.5;
}

.slc-side__list {
  list-style: none;
  margin: 0;
  padding: 4px 14px;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 4px 14px rgba(46, 107, 255, 0.08);
}

.slc-side__item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 0;
}

.slc-side__item+.slc-side__item {
  border-top: 1px solid #f2f3f5;
}

.slc-side__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  flex-shrink: 0;
}

.slc-side__dot.is-ok {
  background: #00b42a;
  box-shadow: 0 0 0 3px rgba(0, 180, 42, 0.14);
}

.slc-side__dot.is-idle {
  background: #c9cdd4;
}

.slc-side__dot.is-busy {
  background: #1677ff;
  animation: svc-blink 1s ease-in-out infinite;
}

.slc-side__dot.is-fail {
  background: #f53f3f;
}

@keyframes svc-blink {
  50% {
    opacity: 0.35;
  }
}

.slc-side__item-text {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}

.slc-side__item-name {
  font-size: 13px;
  font-weight: 600;
  color: #1d2129;
}

.slc-side__item-port {
  font-size: 11.5px;
  color: #86909c;
  font-family: 'JetBrains Mono', Consolas, monospace;
}

.slc-side__tips {
  border: 1px solid #d5e3fb;
  border-radius: 12px;
  background: rgba(255, 255, 255, 0.9);
  padding: 12px 14px;
}

.slc-side__tips-title {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  font-size: 12.5px;
  font-weight: 700;
  color: #2e6bff;
  margin-bottom: 6px;
}

.slc-side__tips ul {
  margin: 0;
  padding-left: 16px;
}

.slc-side__tips li {
  font-size: 12px;
  color: #6b7794;
  line-height: 1.8;
}

/* ---------------- 响应式 ---------------- */

@media (max-width: 991px) {
  .slc-body {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 575px) {
  .slc-cards {
    grid-template-columns: 1fr;
  }
}

@media (prefers-reduced-motion: reduce) {

  .svc-badge__spinner,
  .slc-side__dot.is-busy,
  .log-spin {
    animation: none;
  }
}
</style>

<style>
/* 弹窗挂载在 body 下：非 scoped 覆盖 el-dialog 壳样式 */
.service-launcher-dialog {
  border-radius: 16px;
  overflow: hidden;
}

.service-launcher-dialog .el-dialog__header {
  padding: 20px 24px 6px;
  margin-right: 0;
}

.service-launcher-dialog .el-dialog__body {
  padding: 12px 24px 22px;
}
</style>
