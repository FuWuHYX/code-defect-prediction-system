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
          <span class="slc-source" :class="detectSource === 'direct' ? 'is-direct' : 'is-manager'"
            :title="detectSource === 'direct' ? 'Manager 不可用，当前为浏览器直连端口探测（无 PID / 健康细节），操作仍需 Manager' : '状态由 8123 Manager 健康检测提供'">
            <i class="slc-source__dot" />
            {{ detectSource === 'direct' ? '直连兜底 · 仅端口' : 'Manager 检测' }}
          </span>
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
                <span class="svc-metric__label">进程 PID</span>
                <span class="svc-metric__value">{{ pidText(svc.key) }}</span>
              </div>
              <div class="svc-metric">
                <span class="svc-metric__label">运行时长</span>
                <span class="svc-metric__value">{{ uptimeText(svc.key) }}</span>
              </div>
              <div class="svc-metric">
                <span class="svc-metric__label">健康状态</span>
                <span class="svc-metric__value" :class="healthClass(svc.key)">{{ healthText(svc.key) }}</span>
              </div>
            </div>
            <!-- 托管来源 / 最近错误（操作失败、健康检查失败、停止超时等明确提示） -->
            <p v-if="detailText(svc.key)" class="svc-card__detail" :class="{ 'is-error': states[svc.key].lastError }">
              <el-icon v-if="states[svc.key].lastError" :size="12">
                <WarningFilled />
              </el-icon>
              {{ detailText(svc.key) }}
            </p>
            <div class="svc-card__actions">
              <el-button type="primary" class="svc-btn" :class="`svc-btn--${svc.tone}`" :loading="isBusy(svc.key)"
                @click="operate(svc.key)">
                <el-icon v-if="!isBusy(svc.key)" :size="13">
                  <RefreshRight />
                </el-icon>
                {{ stateOf(svc.key) === 'RUNNING' ? '重新启动' : '启动服务' }}
              </el-button>
              <el-button class="svc-btn svc-btn--ghost" :disabled="isBusy(svc.key)" @click="detectAll(true)">
                <el-icon :size="13">
                  <Search />
                </el-icon>
                检测状态
              </el-button>
              <el-button class="svc-btn svc-btn--danger"
                :disabled="!(stateOf(svc.key) === 'RUNNING' || stateOf(svc.key) === 'UNKNOWN') || isBusy(svc.key)"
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
            <span class="slc-startall__desc">Manager 串行执行：Spring Boot → FastAPI（停止→确认→启动→健康检查）</span>
          </div>
          <el-button type="primary" class="slc-startall__btn" :loading="opInFlight" :disabled="detecting"
            @click="startAll">
            <el-icon v-if="!opInFlight" :size="13">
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
              <span class="slc-side__item-port">{{ svc.port }}<template v-if="states[svc.key].pid"> · PID
                  {{ states[svc.key].pid }}</template>
              </span>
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
            <li>状态以 Manager 健康检测为准（端口可达 ≠ 服务就绪）</li>
            <li>停止为优雅停止，超时后才强制结束进程树</li>
            <li>端口占用或健康检查失败可查看日志定位原因</li>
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
  SwitchButton,
  WarningFilled
} from '@element-plus/icons-vue'
import { getOperation, restartServices, startServices, stopServices } from '@/api/manager'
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

/* ---------------- 七态状态机（与 Manager 完全一致）+ 本地检测态 ---------------- */
const STOPPED = 'STOPPED'
const STARTING = 'STARTING'
const HEALTH_CHECKING = 'HEALTH_CHECKING'
const RUNNING = 'RUNNING'
const STOPPING = 'STOPPING'
const FAILED = 'FAILED'
const UNKNOWN = 'UNKNOWN'
const LOCAL_CHECKING = 'checking'
const BUSY_STATES = [STARTING, HEALTH_CHECKING, STOPPING, LOCAL_CHECKING]

function freshState() {
  return {
    status: LOCAL_CHECKING,
    pid: null,
    startedAt: null, // epoch 毫秒
    managed: null, // true=Manager 托管 / false=外部进程 / null=未知
    health: null, // UP / DOWN / UNCHECKED / null
    healthUrl: null,
    lastError: null,
    degraded: false // true=直连兜底的端口级粗略态
  }
}

const states = ref({
  'spring-boot': freshState(),
  'fast-api': freshState()
})

/** 本页面发起、尚在执行中的操作涉及的服务（直连粗略态不得覆盖这些服务） */
const localOpKeys = new Set()
const opInFlight = ref(false)
const detecting = ref(false)
const detectSource = ref(null) // 'manager' | 'direct'

function stateOf(key) {
  return states.value[key].status
}

function isBusy(key) {
  // 检测/启动/健康检查/停止期间禁用全部操作按钮，杜绝在途结果互相覆盖与重复点击
  return BUSY_STATES.includes(stateOf(key))
}

const BADGE_TEXT = {
  [LOCAL_CHECKING]: '检测中',
  [STOPPED]: '未启动',
  [STARTING]: '启动中…',
  [HEALTH_CHECKING]: '健康检查中…',
  [RUNNING]: '运行中',
  [STOPPING]: '停止中…',
  [FAILED]: '失败',
  [UNKNOWN]: '状态未知'
}

function badgeText(key) {
  return BADGE_TEXT[stateOf(key)] || '未知'
}

function badgeClass(key) {
  const s = stateOf(key)
  return {
    'is-running': s === RUNNING,
    'is-stopped': s === STOPPED,
    'is-failed': s === FAILED || s === UNKNOWN,
    'is-busy': BUSY_STATES.includes(s)
  }
}

function dotClass(key) {
  const s = stateOf(key)
  if (s === RUNNING) return 'is-ok'
  if (s === FAILED || s === UNKNOWN) return 'is-fail'
  if (BUSY_STATES.includes(s)) return 'is-busy'
  return 'is-idle'
}

/* ---------------- 指标展示 ---------------- */
function pidText(key) {
  return states.value[key].pid ?? '--'
}

function healthText(key) {
  const st = states.value[key]
  if (st.status === HEALTH_CHECKING) return '检查中…'
  if (st.health === 'UP') return '正常'
  if (st.health === 'DOWN') return '异常'
  if (st.degraded && st.status === RUNNING) return '端口可达'
  return '--'
}

function healthClass(key) {
  const st = states.value[key]
  if (st.health === 'UP') return 'is-ok-text'
  if (st.health === 'DOWN') return 'is-fail-text'
  return ''
}

/** 卡片指标下方的来源/错误行 */
function detailText(key) {
  const st = states.value[key]
  if (st.lastError) return st.lastError
  if (st.status === RUNNING && st.managed === true) return 'Manager 托管进程'
  if (st.status === RUNNING && st.managed === false) return '外部启动进程（停止前会校验身份，不会误杀）'
  if (st.degraded) return '直连探测：仅确认端口可连接，无健康结论'
  return ''
}

/* ---------------- 时钟 ---------------- */
const nowText = ref('')
let clockTimer = null

function tick() {
  const d = new Date()
  const p = (n) => String(n).padStart(2, '0')
  nowText.value = `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

/** 运行时长：Manager 按监听进程 create_time 计时（托管/外部进程均可） */
function uptimeText(key) {
  const st = states.value[key]
  if (st.status !== RUNNING || !st.startedAt) return '--'
  const seconds = Math.max(0, Math.floor((Date.now() - st.startedAt) / 1000))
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

function addLog(type, text, time) {
  logs.value.push({ time: time || shortTime(), type, text })
  if (logs.value.length > 400) {
    logs.value.splice(0, logs.value.length - 400)
  }
  requestAnimationFrame(() => {
    logsEl.value?.scrollTo({ top: logsEl.value.scrollHeight })
  })
}

/** Manager 日志行自带 "HH:MM:SS " 时间戳：解析复用，并保留其真实时序 */
function appendLogs(lines) {
  for (const raw of lines || []) {
    const m = String(raw).match(/^(\d{2}:\d{2}:\d{2})\s+(.*)$/)
    const time = m ? m[1] : ''
    const text = m ? m[2] : String(raw)
    let type = 'info'
    if (/失败|错误|error|超时|异常|占用|未完成|未释放|拒绝|不健康|不存在/i.test(text)) type = 'error'
    else if (/成功|已运行|已在运行|已释放|已停止|完成|UP|跳过/i.test(text)) type = 'success'
    else if (/正在|开始|准备|请稍候|等待|检查|优雅|强制|→|提示/i.test(text)) type = 'step'
    addLog(type, text, time)
  }
}

function clearLogs() {
  logs.value = []
}

/* ---------------- 状态检测：Manager 为主，直连仅兜底，不互相覆盖 ---------------- */

function applyRuntime(key, rt, source) {
  // 本页面操作在途时：直连的粗略态（无健康/PID 细节）禁止覆盖操作态；
  // Manager 返回在途 operationId 时也保持本页乐观态，避免抖动。
  if (localOpKeys.has(key) && (source === 'direct' || rt.operationId)) return
  const cur = states.value[key]
  cur.status = rt.status
  cur.pid = rt.pid ?? null
  cur.startedAt = rt.startedAt ? rt.startedAt * 1000 : null
  cur.managed = rt.managed ?? null
  cur.health = rt.health ?? null
  cur.healthUrl = rt.healthUrl ?? null
  cur.lastError = rt.lastError ?? null
  cur.degraded = !!rt.degraded
}

async function detectAll(withLog = false, auto = false) {
  if (detecting.value) return
  if (auto && (opInFlight.value || localOpKeys.size > 0)) return // 操作轮询期间不插检
  if (!auto && (opInFlight.value || localOpKeys.size > 0)) return // 操作中手动刷新也锁定
  detecting.value = true
  if (withLog) {
    addLog('step', '开始检测服务状态 ...')
    states.value['spring-boot'].status = LOCAL_CHECKING
    states.value['fast-api'].status = LOCAL_CHECKING
  }
  try {
    const result = await probeServices()
    detectSource.value = result.source
    applyRuntime('spring-boot', result.data['spring-boot'], result.source)
    applyRuntime('fast-api', result.data['fast-api'], result.source)
    if (withLog) {
      const sourceText = result.source === 'manager' ? 'Manager 健康检测' : '浏览器直连端口探测（Manager 不可用）'
      addLog('info', `检测来源：${sourceText}`)
      for (const key of ['spring-boot', 'fast-api']) {
        const rt = result.data[key]
        const name = key === 'spring-boot' ? 'Spring Boot (8080)' : 'FastAPI (8000)'
        if (rt.status === RUNNING) {
          addLog('success', `${name} 运行中${rt.health === 'UP' ? '，健康检查 UP' : result.source === 'direct' ? '（仅端口可达）' : ''}${rt.pid ? `，PID ${rt.pid}` : ''}`)
        } else if (rt.status === STOPPED) {
          addLog('info', `${name} 未运行`)
        } else if (rt.status === UNKNOWN) {
          addLog('error', `${name} 端口在监听但健康检查未通过${rt.lastError ? `：${rt.lastError}` : ''}`)
        } else {
          addLog('info', `${name} 状态：${badgeText(key)}`)
        }
      }
    }
  } catch (e) {
    if (withLog) addLog('error', e?.message || '状态检测失败')
  } finally {
    detecting.value = false
  }
}

/* ---------------- 异步操作：提交 -> 轮询 operationId -> 完成后复检 ---------------- */

/**
 * 轮询一个异步操作，增量渲染 Manager 日志。
 * @returns {Promise<boolean>} 操作是否成功
 */
function pollOperation(opId, onUpdate) {
  return new Promise((resolve) => {
    const intervalMs = 1000
    const maxAttempts = 240 // 4 分钟兜底（Manager 侧启动超时 180s）
    let attempts = 0
    let stopped = false
    const timer = setInterval(async () => {
      attempts += 1
      if (stopped) return
      try {
        const res = await getOperation(opId)
        const d = res?.data
        if (!d) throw new Error('操作进度响应格式异常')
        onUpdate?.(d)
        if (d.status === 'success' || d.status === 'failed') {
          stopped = true
          clearInterval(timer)
          if (d.message) addLog(d.success ? 'success' : 'error', d.message)
          resolve(!!d.success)
        } else if (attempts >= maxAttempts) {
          stopped = true
          clearInterval(timer)
          addLog('error', '操作超时（超过 4 分钟未完成），请查看 Manager 日志')
          resolve(false)
        }
      } catch (e) {
        // 单次轮询失败先容忍（Manager 可能正忙），连续失败由最大次数兜底
        if (attempts >= 5) {
          stopped = true
          clearInterval(timer)
          addLog('error', e?.message || '无法获取操作进度，Manager 可能已停止')
          resolve(false)
        }
      }
    }, intervalMs)
  })
}

/**
 * 通用操作执行器。
 * @param {() => Promise} submitFn 调 Manager 提交接口
 * @param {string[]} keys 涉及服务
 * @param {string} optimistic 本地乐观态（STARTING / STOPPING）
 */
async function runOperation(submitFn, keys, optimistic, stepText) {
  if (keys.some((k) => isBusy(k))) return
  addLog('step', stepText)
  for (const k of keys) states.value[k].status = optimistic
  let opId = null
  try {
    const res = await submitFn()
    opId = res?.data?.operationId
    if (!opId) throw new Error(res?.message || 'Manager 未返回操作编号')
    if (res?.data?.deduplicated) addLog('info', '该服务已有相同操作在执行，已自动复用，不会重复启动')
  } catch (e) {
    addLog('error', e?.message || '提交操作失败')
    await detectAll(false)
    return
  }
  keys.forEach((k) => localOpKeys.add(k))
  opInFlight.value = true
  let lastLen = 0
  try {
    await pollOperation(opId, (d) => {
      const lines = d.logs || []
      appendLogs(lines.slice(lastLen))
      lastLen = lines.length
    })
  } finally {
    keys.forEach((k) => localOpKeys.delete(k))
    opInFlight.value = localOpKeys.size > 0
  }
  // 操作结束后必须重新做真实状态检测（不直接采信操作返回）
  await detectAll(true)
}

/** 单个服务主按钮：运行中→重启（stop→start）；未启动/失败/未知→启动。Manager 保证幂等 */
function operate(key) {
  if (isBusy(key)) return
  const name = serviceCards.find((s) => s.key === key).name
  if (stateOf(key) === RUNNING) {
    return runOperation(() => restartServices(key), [key], STARTING, `正在重启 ${name}（先停止，再启动并健康检查）...`)
  }
  return runOperation(() => startServices(key), [key], STARTING, `正在启动 ${name} ...`)
}

/** 停止单个服务：优雅停止 -> 超时强杀进程树；仅信任 Manager 台账/身份校验，不按端口 PID 误杀 */
async function stop(key) {
  if (isBusy(key)) return
  const name = serviceCards.find((s) => s.key === key).name
  try {
    await ElMessageBox.confirm(
      `确认停止 ${name}？停止期间相关功能将不可用，可随时在本页面重新启动。`,
      '停止服务',
      { type: 'warning', confirmButtonText: '确认停止', cancelButtonText: '取消', autofocus: false }
    )
  } catch {
    return
  }
  await runOperation(() => stopServices(key), [key], STOPPING, `正在停止 ${name}（优先优雅停止，超时后强制结束进程树）...`)
}

/** 一键重启全部：由 Manager 串行严格执行 stop→确认→start→健康检查 */
function startAll() {
  if (opInFlight.value) return
  return runOperation(
    () => restartServices(),
    ['spring-boot', 'fast-api'],
    STARTING,
    '开始按顺序重启全部服务（Spring Boot → FastAPI）...'
  )
}

/* ---------------- 侧栏汇总 ---------------- */
const overallOk = computed(
  () => stateOf('spring-boot') === RUNNING && stateOf('fast-api') === RUNNING
)
const overallFail = computed(
  () =>
    [FAILED, UNKNOWN].includes(stateOf('spring-boot')) ||
    [FAILED, UNKNOWN].includes(stateOf('fast-api'))
)
const overallClass = computed(() =>
  overallOk.value ? 'is-ok' : overallFail.value ? 'is-fail' : 'is-warn'
)
const overallTitle = computed(() =>
  overallOk.value ? '服务运行正常' : overallFail.value ? '服务存在异常' : '部分服务未运行'
)
const overallDesc = computed(() =>
  overallOk.value
    ? '系统核心服务已全部启动并通过健康检查'
    : overallFail.value
      ? '存在健康异常或失败的服务，请查看日志排查'
      : '部分核心服务未运行，可一键重启全部服务'
)

/* ---------------- 打开 / 关闭：自动检测 + 定时复检（Manager 恢复后状态自动切回） ---------------- */
let autoTimer = null

watch(
  () => props.modelValue,
  (open) => {
    if (open) {
      tick()
      clockTimer = setInterval(tick, 1000)
      clearLogs()
      detectAll(true)
      // 每 10 秒轻量复检：Manager 从宕机恢复后，来源与七态自动恢复
      autoTimer = setInterval(() => detectAll(false, true), 10000)
    } else {
      if (clockTimer) clearInterval(clockTimer)
      if (autoTimer) clearInterval(autoTimer)
      clockTimer = autoTimer = null
    }
  }
)

function handleClosed() {
  emit('closed')
}

onBeforeUnmount(() => {
  if (clockTimer) clearInterval(clockTimer)
  if (autoTimer) clearInterval(autoTimer)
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

/* 检测来源徽标 */
.slc-source {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 22px;
  padding: 0 9px;
  border-radius: 999px;
  font-size: 11.5px;
  white-space: nowrap;
}

.slc-source__dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
}

.slc-source.is-manager {
  color: #165dcb;
  background: #e8f1ff;
}

.slc-source.is-manager .slc-source__dot {
  background: #1677ff;
  box-shadow: 0 0 0 3px rgba(22, 119, 255, 0.16);
}

.slc-source.is-direct {
  color: #b25b00;
  background: #fff3e0;
}

.slc-source.is-direct .slc-source__dot {
  background: #ff9a2e;
  box-shadow: 0 0 0 3px rgba(255, 154, 46, 0.18);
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

/* 指标（2×2 四格：端口 / PID / 时长 / 健康） */
.svc-card__metrics {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px 12px;
}

.svc-metric {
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
  font-size: 15px;
  font-weight: 700;
  color: #1d2129;
  font-family: 'JetBrains Mono', Consolas, monospace;
}

.svc-metric__value.is-ok-text {
  color: #00b42a;
}

.svc-metric__value.is-fail-text {
  color: #f53f3f;
}

/* 卡片详情行：托管来源 / 错误提示 */
.svc-card__detail {
  margin: -2px 0 0;
  display: flex;
  align-items: flex-start;
  gap: 4px;
  font-size: 11.5px;
  line-height: 1.5;
  color: #86909c;
}

.svc-card__detail .el-icon {
  margin-top: 2px;
  flex-shrink: 0;
}

.svc-card__detail.is-error {
  color: #f53f3f;
  word-break: break-all;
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
