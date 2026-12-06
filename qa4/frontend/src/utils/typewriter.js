/**
 * 打字机队列 —— 原样对齐 3.0 front_qa QAPage.vue 1125–1179 / 1627–1636。
 * 每 20ms 出 CHARS_PER_TICK 个字（约 150 字/秒）；积压超过 CATCH_UP_BACKLOG 字时按积压加速追赶；
 * done 时轮询等队列空再 stop。（3.0 为每 20ms 1 字、不加速，qa4 嫌慢已改。）
 */

export const TICK_MS = 20
export const CHARS_PER_TICK = 3
/** 积压超过此数时，每 tick 出 积压/CATCH_UP_DIVISOR 个字（向上取整），约 2 秒内追平 */
export const CATCH_UP_BACKLOG = 300
export const CATCH_UP_DIVISOR = 100

/** 本 tick 出几个字 */
export function charsForTick(backlog) {
  if (backlog > CATCH_UP_BACKLOG) return Math.max(CHARS_PER_TICK, Math.ceil(backlog / CATCH_UP_DIVISOR))
  return CHARS_PER_TICK
}
export const DONE_POLL_MS = 50

/**
 * 打字期间：[n] → 上标，保留原编号（qa4 必要差别；3.0 用引号后数字上标）。
 */
export function citeSupNoRenumber(text) {
  return String(text || '').replace(
    /\[(\d+)\]/g,
    (_, n) => `<sup class="cite" data-n="${n}">[${n}]</sup>`,
  )
}

/**
 * @param {object} [opts]
 * @param {(text: string) => void} [opts.onChar] 每吐出一字后回调（对应 3.0 改 msg.answer）
 * @param {typeof setInterval} [opts.setIntervalFn]
 * @param {typeof clearInterval} [opts.clearIntervalFn]
 */
export function createTypewriter(opts = {}) {
  const setIntervalFn = opts.setIntervalFn || setInterval
  const clearIntervalFn = opts.clearIntervalFn || clearInterval
  const onChar = opts.onChar

  /** @type {string[]} */
  let queue = []
  let displayed = ''
  let timer = null

  function start() {
    // 对齐 3.0 startTypewriter：已有 timer 则不重复开
    if (timer != null) return
    timer = setIntervalFn(() => {
      if (queue.length === 0) return
      const n = charsForTick(queue.length)
      displayed += queue.splice(0, n).join('')
      onChar?.(displayed)
    }, TICK_MS)
  }

  /** 对齐 3.0 stopTypewriter：清 timer + 清空队列 */
  function stop() {
    if (timer != null) {
      clearIntervalFn(timer)
      timer = null
    }
    queue = []
  }

  /** 新问题 / 卸载：停表并清空已显示 */
  function clear() {
    stop()
    displayed = ''
  }

  /** 对齐 3.0：token 文本拆成单字入队后 start */
  function push(text) {
    const s = String(text || '')
    if (!s) return
    for (const char of s) {
      queue.push(char)
    }
    start()
  }

  /**
   * 对齐 3.0 done：每 50ms 看队列是否空。
   * 空后由调用方再 stop()（与 3.0 先 await 再 stopTypewriter 一致）。
   */
  function waitUntilEmpty() {
    if (queue.length === 0) return Promise.resolve(displayed)
    return new Promise((resolve) => {
      const wait = setIntervalFn(() => {
        if (queue.length === 0) {
          clearIntervalFn(wait)
          resolve(displayed)
        }
      }, DONE_POLL_MS)
    })
  }

  /** 测试用 */
  function tickOnce() {
    if (queue.length === 0) return
    const n = charsForTick(queue.length)
    displayed += queue.splice(0, n).join('')
    onChar?.(displayed)
  }

  return {
    push,
    start,
    stop,
    clear,
    waitUntilEmpty,
    tickOnce,
    getDisplayed: () => displayed,
    getQueue: () => queue.slice(),
    getQueueLength: () => queue.length,
    isRunning: () => timer != null,
  }
}
