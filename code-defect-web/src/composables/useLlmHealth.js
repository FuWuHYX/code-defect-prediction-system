import { ref } from 'vue'
import { getEngineHealth } from '@/api/system'

/**
 * LLM 可选增强开关（来源：引擎 /health 的 llm_configured，经 Server 透传）。
 *
 * - 仅暴露布尔值，任何页面不得尝试读取 LLM Key / BaseURL；
 * - 状态在模块级共享，预测页 / 解释页并发进入时只发一次请求（inflight 去重）；
 * - 每次组件挂载主动 refresh：管理员配置 Key 并重启引擎后，
 *   用户重新进入页面提示条即消失，无需重启前端；
 * - 引擎 DOWN 或查询异常一律按未配置降级（此时本就无法生成解释）。
 */
const llmConfigured = ref(false)
const llmLoaded = ref(false)
let inflight = null

async function refreshLlmHealth() {
  if (inflight) return inflight
  inflight = getEngineHealth()
    .then((res) => {
      llmConfigured.value =
        res?.data?.status === 'UP' && res?.data?.llmConfigured === true
      llmLoaded.value = true
      return llmConfigured.value
    })
    .catch(() => {
      llmConfigured.value = false
      llmLoaded.value = true
      return false
    })
    .finally(() => {
      inflight = null
    })
  return inflight
}

export function useLlmHealth() {
  return { llmConfigured, llmLoaded, refreshLlmHealth }
}
