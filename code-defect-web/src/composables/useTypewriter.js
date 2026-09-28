import { onBeforeUnmount, ref, watch } from 'vue'

/**
 * 打字机效果：文本逐字出现，支持换行；源文本变化时重新播放。
 * 仅用于真实 API 返回的分析文本，禁止传入伪造内容。
 *
 * @param {import('vue').Ref<string>|(() => string)} source 文本来源（ref 或 getter）
 * @param {Object} [options]
 * @param {number} [options.speed=26] 单字间隔（毫秒）
 * @returns {{ displayed: import('vue').Ref<string>, typing: import('vue').Ref<boolean> }}
 */
export function useTypewriter(source, options = {}) {
  const { speed = 26 } = options
  const displayed = ref('')
  const typing = ref(false)
  let timer = null

  function stop() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
    typing.value = false
  }

  function play(text) {
    stop()
    if (!text) {
      displayed.value = ''
      return
    }
    typing.value = true
    let index = 0
    timer = setInterval(() => {
      index += 1
      displayed.value = text.slice(0, index)
      if (index >= text.length) stop()
    }, speed)
  }

  watch(
    source,
    (val) => play(val ? String(val) : ''),
    { immediate: true }
  )

  onBeforeUnmount(stop)

  return { displayed, typing }
}
