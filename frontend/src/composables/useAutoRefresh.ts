import { watch } from 'vue'
import { useSystemStore } from '@/stores/system'

/**
 * 定时整页刷新（WebView CPU 治理）
 *
 * 背景：低端平板 WebView 长时间运行 SCADA/Graphic 预览页后，WebView 进程 CPU 持续升高。
 * 解决：按配置间隔 window.location.reload()，原地刷新当前页面（保留当前 URL），
 *       让 WebView 内核回收 DOM / 监听器 / Canvas 图层 / IndexedDB 缓存等长驻资源。
 *
 * 避让策略（避免打断用户操作 / 后台无谓刷新）：
 *  - 开关关闭：不挂计时器。
 *  - document.hidden：跳过本次检查（页面切后台 / 锁屏）。
 *  - 最近 30s 内有 pointerdown / touchstart / keydown：把目标刷新时刻顺延 30s，
 *    直到用户停止操作 30s 后才真正 reload。
 *
 * 幂等：模块级 started 标志保证 main.ts 多次调用不会重复挂 timer。
 */

const INTERACTION_SKIP_MS = 30_000
const TICK_MS = 30_000
const HOUR_TO_MS = 3600_000

let started = false

export function useAutoRefresh() {
  if (started) return
  started = true

  const systemStore = useSystemStore()
  let timer: number | null = null
  let nextRefreshAt = 0
  let lastInteractionAt = Date.now()

  function markInteraction() {
    lastInteractionAt = Date.now()
  }

  function attachGlobalListeners() {
    window.addEventListener('pointerdown', markInteraction, { passive: true })
    window.addEventListener('touchstart', markInteraction, { passive: true })
    window.addEventListener('keydown', markInteraction)
  }

  function resetSchedule() {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
    const cfg = systemStore.visualizationConfig
    if (!cfg.autoRefreshEnabled || cfg.autoRefreshIntervalHours < 1) return

    // 以当前时刻为起点，间隔小时数后首次刷新；reload 后重新进入此函数，起点被重置
    nextRefreshAt = Date.now() + cfg.autoRefreshIntervalHours * HOUR_TO_MS

    timer = window.setInterval(() => {
      // 后台 / 锁屏：跳过本次检查，等到下次 tick 再判断
      if (document.hidden) return

      // 用户刚交互过：把目标时刻向后顺延 30s，避免正在写值/点击时被打断
      if (Date.now() - lastInteractionAt < INTERACTION_SKIP_MS) {
        nextRefreshAt = Date.now() + INTERACTION_SKIP_MS
        return
      }

      if (Date.now() >= nextRefreshAt) {
        window.location.reload()
      }
    }, TICK_MS)
  }

  watch(
    () => [
      systemStore.visualizationConfig.autoRefreshEnabled,
      systemStore.visualizationConfig.autoRefreshIntervalHours,
    ],
    resetSchedule,
  )

  attachGlobalListeners()
  resetSchedule()
}
