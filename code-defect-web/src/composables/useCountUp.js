import { onBeforeUnmount, ref, watch } from 'vue'

/**
 * 数字滚动（CountUp）：基于 requestAnimationFrame 的轻量实现，无第三方依赖。
 *
 * @param {import('vue').Ref<number|null|undefined>|(() => number|null|undefined)} source
 *        真实业务数字的来源（ref 或 getter）；null/undefined/NaN 时显示 fallback。
 * @param {Object} [options]
 * @param {number} [options.duration=900] 动画时长（毫秒）
 * @param {number} [options.decimals=0]   保留小数位
 * @param {string} [options.fallback='--'] 非数字时的兜底文案
 * @returns {{ display: import('vue').Ref<string> }} 已格式化的展示文本
 */
export function useCountUp(source, options = {}) {
  const { duration = 900, decimals = 0, fallback = '--' } = options
  const display = ref(fallback)
  let rafId = null

  function cancel() {
    if (rafId !== null) {
      cancelAnimationFrame(rafId)
      rafId = null
    }
  }

  function animate(target) {
    cancel()
    const startTs = performance.now()
    const from = 0

    const tick = (now) => {
      const progress = Math.min((now - startTs) / duration, 1)
      // easeOutCubic：起步快、收尾稳
      const eased = 1 - Math.pow(1 - progress, 3)
      const current = from + (target - from) * eased
      display.value = current.toFixed(decimals)
      if (progress < 1) {
        rafId = requestAnimationFrame(tick)
      } else {
        display.value = target.toFixed(decimals)
        rafId = null
      }
    }
    rafId = requestAnimationFrame(tick)
  }

  watch(
    source,
    (val) => {
      const num = Number(val)
      if (val === null || val === undefined || val === '' || Number.isNaN(num)) {
        cancel()
        display.value = fallback
        return
      }
      animate(num)
    },
    { immediate: true }
  )

  onBeforeUnmount(cancel)

  return { display }
}
