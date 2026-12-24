import { ref, computed, watch, inject, type Ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { PointBinding } from '@/types/scada'
import { usePointStore } from '@/stores/points'
import { useScadaEditor } from './useScadaEditor'
import { ScadaPointReaderKey, type ScadaPointReader, type ScadaPointValue } from '@/utils/scadaPointReader'
import { usePolling } from '@/hooks/usePolling'
import type { PointDisplay } from '@/stores/points'
import type { ScadaComponent } from '../types'
import { useUserStore } from '@/stores/users'

// ═══════════════════════════════════════════════════════════════════════════════
// 点位绑定
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 绑定点位结构：预览链路为 reader 的精简点位值，编辑/兜底链路为 store 的完整展示结构
 */
export type BoundPoint = PointDisplay | ScadaPointValue

/**
 * 点位值转换函数签名
 */
export type PointValueTransform = (
  value: any,
  point: BoundPoint | null
) => any

/**
 * useScadaBinding 配置选项
 */
export interface UseScadaBindingOptions {
  /** 点位值转换函数 */
  transform?: PointValueTransform
}

/**
 * useScadaBinding 返回值
 */
export interface UseScadaBindingReturn {
  /** 当前绑定点位的值（已转换） */
  currentValue: Ref<any>
  /** 当前绑定的点位信息 */
  boundPoint: Ref<BoundPoint | null>
  /** 绑定是否有效 */
  isValid: Ref<boolean>
  /** 手动触发一次点位刷新 */
  refresh: () => Promise<void>
  /** 向点位写入值 */
  writeValue: (value: any) => Promise<{ success: boolean; message: string }>
}

/**
 * Scada 点位绑定 Hook
 *
 * 负责组件与设备点位的数据响应：
 * - 监听点位数据变化，自动更新当前显示值
 * - 编辑模式下使用模拟值（fallback）
 * - 不包含主动轮询逻辑，轮询统一由 useScadaPolling 管理
 *
 * @param binding 点位绑定引用
 * @param options 配置选项
 * @param fallbackValue 编辑模式/未绑定点位时的模拟值
 */
export function useScadaBinding(
  binding: Ref<PointBinding | null>,
  options: UseScadaBindingOptions = {},
  fallbackValue?: Ref<number | boolean | string | null | undefined>
): UseScadaBindingReturn {
  const { transform } = options
  const { t } = useI18n()
  const pointStore = usePointStore()
  const userStore = useUserStore()
  const injectedReader = inject(ScadaPointReaderKey, null)
  const scada = useScadaEditor()

  /** 根据绑定信息查找对应的点位：优先走 reader 的 O(1) Map 索引，否则回退全局 store 线性查找 */
  const boundPoint = computed((): BoundPoint | null => {
    if (!binding.value) return null

    if (injectedReader) {
      return injectedReader.resolvePoint(binding.value.deviceId, binding.value.pointName)
    }

    const device = pointStore.devices.find(
      d => d.asset === binding.value!.deviceId || d.name === binding.value!.deviceId
    )
    if (!device) return null

    return device.points.find(p => p.name === binding.value!.pointName) || null
  })

  /** 当前组件应显示的值 */
  const currentValue = ref<any>(null)

  /** 更新当前显示值 */
  const updateCurrentValue = () => {
    if (scada.isEditing.value) {
      const fallback = fallbackValue?.value
      currentValue.value = transform ? transform(fallback, null) : fallback
      return
    }

    if (boundPoint.value) {
      currentValue.value = transform
        ? transform(boundPoint.value.currentValue, boundPoint.value)
        : boundPoint.value.currentValue
      return
    }

    const fallback = fallbackValue?.value
    if (fallback !== undefined && fallback !== null) {
      currentValue.value = transform ? transform(fallback, null) : fallback
    } else {
      currentValue.value = null
    }
  }

  // 监听绑定关系变化（组件绑定的设备/点位标识变了）
  // 改为监听 [deviceId, pointName] 元组，而非 boundPoint 引用：
  // boundPoint 是 resolvePoint 返回的对象引用，在轮询全量重建点位时每轮都是新引用 →
  // 原 watch(boundPoint, ...) 每轮冗余触发 updateCurrentValue；
  // 现在绑定标识不变则不触发，值变化由下一个 watch 精准覆盖（P1-1 优化）
  watch(
    () => [binding.value?.deviceId, binding.value?.pointName],
    updateCurrentValue
  )
  // 监听点位当前值变化（原始值比较，只有值真正变了才触发）
  watch(
    () => boundPoint.value?.currentValue,
    updateCurrentValue
  )
  watch(() => scada.isEditing.value, updateCurrentValue)
  if (fallbackValue) {
    watch(fallbackValue, updateCurrentValue)
  }

  // 初始化一次显示值
  updateCurrentValue()

  /** 刷新绑定设备点位数据 */
  const refreshDevicePoints = async (asset: string) => {
    if (injectedReader) {
      await injectedReader.fetchDevicePoints(asset)
    } else {
      await pointStore.fetchDevicePoints(asset)
    }
  }

  /** 手动触发一次绑定设备的刷新 */
  const refresh = async () => {
    if (scada.isEditing.value || !binding.value) return
    try {
      await refreshDevicePoints(binding.value.deviceId)
    } catch (e) {
      console.error('[useScadaBinding] Failed to refresh device points:', e)
    }
  }

  /** 向点位写入值 */
  const writeValue = async (value: any): Promise<{ success: boolean; message: string }> => {
    if (scada.isEditing.value) {
      return { success: false, message: t('scadaBinding.noBoundPoint') }
    }

    if (!userStore.hasPermission('control', 'update')) {
      return { success: false, message: t('common.noPermission') }
    }

    if (!binding.value) {
      return { success: false, message: t('scadaBinding.noBoundPoint') }
    }
    if (!boundPoint.value) {
      return { success: false, message: t('scadaBinding.boundPointNotFound', {
        deviceId: binding.value.deviceId,
        pointName: binding.value.pointName,
      }) }
    }

    if (!boundPoint.value.writable) {
      return { success: false, message: t('scadaBinding.pointNotWritable', { name: binding.value.pointName }) }
    }

    try {
      if (injectedReader) {
        return injectedReader.writePoint(binding.value.deviceId, binding.value.pointName, value)
      }
      return pointStore.writePoint(binding.value.deviceId, binding.value.pointName, value)
    } catch (e) {
      console.error('[useScadaBinding] Failed to write point value:', e)
      return { success: false, message: t('common.operationFailed') }
    }
  }

  const isValid = computed(() => boundPoint.value !== null)

  return {
    currentValue,
    boundPoint,
    isValid,
    refresh,
    writeValue
  }
}

// ═══════════════════════════════════════════════════════════════════════════════
// 统一轮询
// ═══════════════════════════════════════════════════════════════════════════════

/**
 * 从组件列表中提取 设备 asset → 绑定点位名集合 的映射
 * 供轮询时只查询实际渲染的点位，避免整设备数百点位全量进请求体
 * @param components 面板组件列表
 */
function extractBoundBindings(components: ScadaComponent[]): Map<string, Set<string>> {
  const bindings = new Map<string, Set<string>>()

  const addBinding = (bind: { deviceId?: string; pointName?: string } | null | undefined) => {
    if (!bind?.deviceId) return
    let pointNames = bindings.get(bind.deviceId)
    if (!pointNames) {
      pointNames = new Set<string>()
      bindings.set(bind.deviceId, pointNames)
    }
    if (bind.pointName) pointNames.add(bind.pointName)
  }

  for (const component of components) {
    // 1. 顶层 binding（适用于柱状图、数值组件、指示灯等）
    addBinding(component.binding)
    const cfg = component.config as unknown as Record<string, unknown>
    // 2. 折线图 seriesItems 内部 binding（适用于 chart-line 的多序列绑定）
    const seriesItems = cfg?.seriesItems
    if (Array.isArray(seriesItems)) {
      for (const item of seriesItems) {
        addBinding((item as Record<string, any>)?.binding)
      }
    }
    // 3. slider-bar items 内部 binding（适用于滑块式柱状图的多柱点位绑定）
    const items = cfg?.items
    if (Array.isArray(items)) {
      for (const item of items) {
        addBinding((item as Record<string, any>)?.binding)
      }
    }
    // 4. ac-controller 组件的嵌套 bindings 对象（5 个专用点位）
    const nestedBindings = cfg?.bindings
    if (nestedBindings && typeof nestedBindings === 'object' && !Array.isArray(nestedBindings)) {
      for (const key of Object.keys(nestedBindings)) {
        addBinding((nestedBindings as Record<string, any>)[key])
      }
    }
  }
  return bindings
}

/**
 * useScadaPolling 配置选项
 */
export interface UseScadaPollingOptions {
  /** 轮询间隔（毫秒），默认 5000 */
  interval?: number
  /** 启动时是否立即执行一次，默认 true */
  immediate?: boolean
  /** 自定义要轮询的设备 asset 列表；默认从当前面板组件绑定中提取 */
  assets?: () => string[]
  /** 显式传入的点位读取器，用于在同一组件中使用 provide/inject 的场景 */
  reader?: ScadaPointReader | null
}

/**
 * Scada 统一数据轮询 Hook
 *
 * 根据当前面板中已绑定点位的组件，自动收集涉及的设备 asset，
 * 并周期性地刷新这些设备的最新点位数据。
 *
 * 适用场景：ScadaPreview 页面、vant 轮播页面等纯预览场景。
 * 编辑场景无需调用，避免无效请求。
 *
 * @param options 轮询配置
 */
export function useScadaPolling(options: UseScadaPollingOptions = {}) {
  const { interval = 5000, immediate = false, assets, reader } = options

  const scada = useScadaEditor()
  const pointStore = usePointStore()
  const injectedReader = inject(ScadaPointReaderKey, null)
  const effectiveReader = reader ?? injectedReader

  /** 面板组件绑定：asset → 绑定点位名集合，作为轮询的点位过滤条件 */
  const boundBindings = computed(() => {
    if (assets) return new Map<string, Set<string>>()  // 自定义 assets 无法推断点位 → 走全量
    return extractBoundBindings(scada.currentPanel.value?.components || [])
  })

  /** 当前需要轮询的设备 asset 列表 */
  const boundAssets = computed(() => {
    if (assets) return assets()
    return Array.from(boundBindings.value.keys())
  })

  /** 刷新指定设备列表的最新点位数据 */
  const refreshBoundDevices = async (): Promise<void> => {
    if (scada.isEditing.value) return

    // scada 面板绑定设备 ∪ 订阅者注册需求设备（graphic 链路等）
    const targets = effectiveReader
      ? [...new Set([...boundAssets.value, ...effectiveReader.getDemandedAssets()])]
      : boundAssets.value
    if (targets.length === 0) return

    if (effectiveReader) {
      // pointFilter 合并：scada 面板绑定（scada 链路）∪ reader 点位级需求（graphic 链路）
      // 否则 graphic 页会残留上个 scada 面板的绑定，导致当前 graphic 绑定点不被轮询
      const mergedFilters = new Map<string, Set<string>>()
      for (const [asset, points] of boundBindings.value) {
        mergedFilters.set(asset, new Set(points))
      }
      for (const [asset, points] of effectiveReader.getDemandedBindings()) {
        const exist = mergedFilters.get(asset)
        if (exist) {
          points.forEach(p => exist.add(p))
        } else {
          mergedFilters.set(asset, new Set(points))
        }
      }
      // 跨设备合并为一次 POST /api/data/points/latest，且仅查询面板实际绑定的点位
      await effectiveReader.fetchPointsBatch(targets, mergedFilters)
    } else {
      await Promise.allSettled(targets.map(asset => pointStore.fetchDevicePoints(asset)))
    }

    // 历史增量追加在 fetchPointsBatch 内部完成：仅图表绑定（持有 historyCache）的点位被追加，
    // 内含 timestamp 去重与基线检查，成功追加后 historyVersion 自动递增触发图表增量刷新
  }

  const { start, stop, isRunning, pause, resume } = usePolling(refreshBoundDevices, {
    interval,
    immediate
  })

  // 编辑模式切换时自动暂停/恢复；退出编辑模式时 start() 的 immediate 会自动执行一次刷新
  watch(
    () => scada.isEditing.value,
    (editing) => {
      if (editing) {
        stop()
      } else {
        start()
      }
    }
  )

  // 绑定设备变化时立即刷新一次（computed 返回新数组，引用比较即可，无需 deep）
  watch(
    boundAssets,
    () => {
      if (!scada.isEditing.value) {
        void refreshBoundDevices()
      }
    }
  )

  return {
    boundAssets,
    isRunning,
    start,
    stop,
    /** 暂停轮询（不重置计时器，仅跳过任务执行）：手势/面板切换期间避免数据回包触发重渲染 */
    pause,
    /** 恢复轮询 */
    resume,
    refreshBoundDevices
  }
}
