import { watch } from 'vue'
import { useSystemStore } from '@/stores/system'

/**
 * 定时整页刷新（WebView CPU 治理）
 *
 * 背景：低端平板 WebView 长时间运行 SCADA/Graphic 预览页后，WebView 进程 CPU 持续升高。
 * 解决：按配置间隔 window.location.reload()，原地刷新当前页面（保留当前 URL），
 *       让 WebView 内核回收 DOM / 监听器 / Canvas 图层 / IndexedDB 缓存等长驻资源。
 *
 * 策略（固定按配置间隔刷新）：
 *  - 开关关闭：不挂计时器。
 *  - document.hidden：跳过本次检查（页面切后台 / 锁屏时不 reload，
 *    恢复前台后下一个 tick 若已到点则立即刷新，刷新时刻仍按配置间隔）。
 *
 * 幂等：模块级 started 标志保证 main.ts 多次调用不会重复挂 timer。
 */

const TICK_MS = 30_000
const HOUR_TO_MS = 3600_000

let started = false

export function useAutoRefresh() {
  if (started) return
  started = true

  const systemStore = useSystemStore()
  let timer: number | null = null
  let nextRefreshAt = 0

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
      // 后台 / 锁屏：跳过本次检查，等到下次 tick 再判断（deadline 为绝对时间，不受影响）
      if (document.hidden) return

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

  resetSchedule()
}
