import { ref, computed, type InjectionKey, type Ref } from 'vue'
import { deviceApi } from '@/api/devices'
import { dataApi } from '@/api/data'
import { controlApi } from '@/api/control'
import { useSystemStore } from '@/stores/system'
import type { PointConfig } from '@/api/types'
import { parseStandardPoints, isPointWritable } from '@/utils/pointMapping'
import type { ReadingData } from '@/utils/pointMapping'
import i18n from '@/i18n'

// ════════════════════════════ 类型定义 ════════════════════════════

/** 趋势数据点：图表组件消费的最小时间序列单元 */
export interface ScadaTrendPoint {
  time: string
  timestamp: number
  value: number
  quality: string
}

/** 点位历史缓存条目：折线图/柱状图绑定点位的时间序列（timestamp 为秒，布尔已归一为 0/1） */
export interface ScadaPointHistoryEntry {
  timestamp: number
  value: number
}

/** 预览链路点位值结构：仅保留读值渲染与写值校验所需的最小字段集 */
export interface ScadaPointValue {
  /** 点位名（绑定键） */
  name: string
  /** 点位类型：bool 点位标记为 digital，用于开关渲染与趋势模拟 */
  type: 'analog' | 'digital'
  /** 标准数据类型（如 'float' / 'bool'） */
  standard_data_type?: string
  /** 是否可写（写值操作的前置校验） */
  writable: boolean
  /** 当前值（写保护期内为保护值） */
  currentValue?: number | boolean | string
  /** BACnet 写值优先级，来自 PointConfig.metadata.priority；非 BACnet 点位无此字段 */
  priority?: number
  /** 历史趋势缓存：仅图表组件绑定的点位存在此属性，随 devices 缓存统一管理 */
  historyCache?: ScadaPointHistoryEntry[]
}

/** 预览链路设备结构：仅保留索引查找、写值接口与点位列表所需字段 */
export interface ScadaDeviceValue {
  asset: string
  name: string
  /** 写值接口所需的插件名 */
  pluginName: string
  points: ScadaPointValue[]
  /** 点位名→点位值的 O(1) 索引，在设备首次创建时构建一次，后续稳定复用；
   *  骨架新增点位时同步 set，clearAll 时随 devices.value = [] 整体丢弃 */
  _pointIndex?: Map<string, ScadaPointValue>
}

/** 历史请求缓存条目：进行中共享 Promise，完成后保留结果与 TTL 过期时间 */
interface HistoryRequestEntry {
  promise?: Promise<ScadaPointHistoryEntry[]>
  entries?: ScadaPointHistoryEntry[]
  expiresAt?: number
}

export interface ScadaPointReader {
  /** 历史缓存版本号：每次成功追加增量读数后递增，图表组件监听此 ref 触发增量刷新 */
  historyVersion: Ref<number>
  fetchDevicePoints: (asset: string) => Promise<void>
  /** 拉取点位历史并写入该点位的 historyCache（仅图表绑定的点位持有历史缓存），返回时间序列 */
  fetchPointHistory: (asset: string, pointName: string, hours?: number, limit?: number) => Promise<ScadaPointHistoryEntry[]>
  /** 该点位是否已有非空历史缓存（图表 hook 用作增量追加的前置条件与失败重试判断） */
  hasPointHistory: (asset: string, pointName: string) => boolean
  getPointTrendData: (pointName: string, asset?: string) => ScadaTrendPoint[]
  /** 生成模拟趋势数据（编辑模式或历史数据为空时使用） */
  generateTrendData: (point: ScadaPointValue, hours?: number) => ScadaTrendPoint[]
  writePoint: (deviceAsset: string, pointName: string, value: number | boolean | string) => Promise<{ success: boolean; message: string }>
  /** O(1) 解析点位：按 deviceId（asset 或设备名）+ pointName 查找 */
  resolvePoint: (deviceId: string, pointName: string) => ScadaPointValue | null
  /** 注册设备需求（replace 语义）：订阅者声明所需资产，全新资产立即拉取一次 */
  registerAssets: (ownerId: string, assets: string[]) => void
  /** 注销订阅者的全部设备需求 */
  unregisterAssets: (ownerId: string) => void
  /** 当前所有订阅者需求的设备 asset 去重列表 */
  getDemandedAssets: () => string[]
  /** 调试用：导出读值中枢保存在内存中的全部缓存结构（原始引用，devtools 可展开查看） */
  getCacheSnapshot: () => Record<string, unknown>
  /** 轻量重置：abort 在途请求 + 清运行时状态，保留数据缓存（跨面板复用） */
  clearDevices: () => void
  /** 彻底清空：clearDevices + 清空所有数据缓存（用户主动退出预览态时调用） */
  clearAll: () => void
}

export const ScadaPointReaderKey: InjectionKey<ScadaPointReader> = Symbol('scadaPointReader')

// ════════════════════════════ 缓存结构 ════════════════════════════

/** 实时点位值缓存：每台设备仅保留最小点位值结构（含当前值；图表绑定点位额外携带 historyCache） */
const devices = ref<ScadaDeviceValue[]>([])

/**
 * 历史请求缓存：key = asset:pointName:hours:limit
 * - 请求进行中：并发调用共享同一 Promise（in-flight 去重）
 * - 请求成功后：保留结果 5s 复用（TTL 缓存），消除图表挂载加载与设备就绪重载的时序性重复请求
 * - 请求失败：条目删除，保证重试不被 TTL 挡住
 */
const HISTORY_CACHE_TTL = 5000
const historyRequestCache = new Map<string, HistoryRequestEntry>()

/** 历史缓存最大条数 */
const MAX_HISTORY_SIZE = 500

/** 历史缓存版本号：成功追加增量读数后递增 */
const historyVersion = ref(0)

/** 写值保护表：pointKey → { value, expiresAt }（自适应主轮询周期，至少覆盖 2 个轮询周期，保底 5s） */
const writeProtectionMap = new Map<string, { value: any; expiresAt: number }>()

/**
 * 根据主轮询间隔自适应计算写值保护时长：
 * - 至少覆盖 2 个轮询周期，确保写后有足够时间让硬件执行 + 被主轮询/回读同步到新值
 * - 保底 4s 避免极短轮询配置下保护窗口过短（如 pollingInterval=1000 时 2*1000=2s 不够）
 */
function getWriteProtectionDuration(): number {
  const polling = useSystemStore().visualizationConfig.pollingInterval
  return Math.max(polling * 2, 5000)
}

/** 按 asset 去重的延迟回读定时器：连续写值时同一设备只保留最后一次回读，且多设备互不覆盖（clearDevices 时需要清除，避免离开页面后仍触发请求） */
const pendingFollowUpTimers = new Map<string, ReturnType<typeof setTimeout>>()

/**
 * 设备/点位索引：devices 变化时重建一次（O(设备数×点位数)），
 * 供所有取值方 O(1) 解析，替代每个绑定组件每轮询周期的 devices.find 线性扫描
 */
const deviceIndex = computed(() => {
  const byId = new Map<string, ScadaDeviceValue>()
  const pointsById = new Map<string, Map<string, ScadaPointValue>>()
  for (const device of devices.value) {
    const pointMap = new Map<string, ScadaPointValue>()
    for (const point of device.points) {
      pointMap.set(point.name, point)
    }
    pointsById.set(device.asset, pointMap)
    byId.set(device.asset, device)
    // 兼容 deviceId 存设备名的历史数据：name 与 asset 等价可查
    if (device.name && device.name !== device.asset) {
      if (!byId.has(device.name)) byId.set(device.name, device)
      if (!pointsById.has(device.name)) pointsById.set(device.name, pointMap)
    }
  }
  return { byId, pointsById }
})

/** 状态代际号：clearDevices 时递增，在途请求回包后据此丢弃写入，避免离开页面后污染单例状态 */
let devicesEpoch = 0

/**
 * 设备点位请求共享缓存：key = asset
 * - 请求进行中：并发调用共享同一 Promise（in-flight 去重）
 * - 请求完成后：保留 1s 复用窗口，合并进入预览时 immediate tick 与 boundAssets watch 的双刷新
 */
const DEVICE_FETCH_REUSE_MS = 1000
const inflightDeviceFetches = new Map<string, { promise: Promise<void>; expiresAt: number }>()

/** 设备需求注册表：asset → 需要该资产的 ownerId 集合（引用计数），供订阅者（graphic 面板等）声明轮询需求 */
const assetDemand = new Map<string, Set<string>>()

/** 点位骨架缓存：asset → 点位定义（准静态数据，会话级缓存，clearDevices 清空），避免每轮重拉 listPoints */
const skeletonCache = new Map<string, PointConfig[]>()

/**
 * 当前活跃请求的 AbortController：clearDevices 时 abort() 取消所有在途 HTTP 请求，
 * 避免退出预览页面后浏览器 HTTP 连接池被占满，阻塞新页面的接口调用
 */
let currentAbortController: AbortController | null = null

// ════════════════════════════ 转换工具 ════════════════════════════

/** 将读数值归一为可图表化的数值：布尔 → 0/1，数值原样，其余（字符串/null/undefined）不可图表化返回 undefined */
function normalizeChartValue(value: unknown): number | undefined {
  if (typeof value === 'boolean') return value ? 1 : 0
  if (typeof value === 'number') return value
  return undefined
}

/** 将提取的时间序列写入 devices 中对应点位的 historyCache（设备/点位不存在时静默跳过，待就绪后重载） */
function applyPointHistory(asset: string, pointName: string, series: ScadaPointHistoryEntry[]): void {
  const device = devices.value.find(d => d.asset === asset || d.name === asset)
  if (!device) return
  const point = device._pointIndex?.get(pointName)
    ?? device.points.find(p => p.name === pointName)
  if (!point) return
  // 原地赋值：保留点位对象引用不变，避免 _pointIndex 索引失效 + 消除一次临时对象分配
  point.historyCache = series
}

/**
 * 将本轮最新读数追加到该设备所有已持有历史缓存的点位（即图表绑定的点位）
 * 按 timestamp 去重（仅追加更新时间）、截断至 MAX_HISTORY_SIZE；有新增时递增 historyVersion
 */
function appendLatestToBoundPoints(asset: string, timestamp: number, readingData: ReadingData): void {
  const device = devices.value.find(d => d.asset === asset)
  if (!device) return

  let appended = false
  for (const point of device.points) {
    const series = point.historyCache
    // 仅对非图表绑定点位（无 historyCache 属性）跳过；
    // 图表绑定点位即使 historyCache 为空（历史 API 返回空），也将实时读数写入作为初始基线，
    // 既打破"空缓存无法追加 → 图表永远空数据"的功能死锁，
    // 也让 hasPointHistory() 返回 true 停止 30s 兜底轮询的无限重试
    if (!series) continue
    if (series.length > 0 && timestamp <= series[series.length - 1].timestamp) continue

    const value = normalizeChartValue(
      readingData.standardPoints.get(point.name)?.value ?? readingData.data[point.name]
    )
    if (value === undefined) continue

    series.push({ timestamp, value })
    if (series.length > MAX_HISTORY_SIZE) {
      series.splice(0, series.length - MAX_HISTORY_SIZE)
    }
    appended = true
  }
  if (appended) historyVersion.value++
}

/** 将点位配置映射为预览最小点位值结构，并应用写保护值覆盖 */
function toPointValue(asset: string, point: PointConfig, readingData: ReadingData | undefined): ScadaPointValue {
  const standardPoint = readingData?.standardPoints.get(point.name)
  const rawValue = readingData?.data[point.name]
  const result: ScadaPointValue = {
    name: point.name,
    type: point.standard_data_type === 'bool' ? 'digital' : 'analog',
    standard_data_type: point.standard_data_type,
    writable: isPointWritable(point),
    currentValue: standardPoint?.value ?? (rawValue as number | boolean | string | undefined)
  }

  // 从 metadata 提取 BACnet 写值优先级（可选，非 BACnet 点位无此字段）
  const metaPriority = point.metadata?.priority as number | undefined
  if (metaPriority !== undefined) {
    result.priority = metaPriority
  }

  // 写保护期内优先使用保护值，过期则清除保护
  const protectionKey = `${asset}:${point.name}`
  const protection = writeProtectionMap.get(protectionKey)
  if (protection) {
    if (Date.now() < protection.expiresAt) {
      result.currentValue = protection.value
    } else {
      writeProtectionMap.delete(protectionKey)
    }
  }

  return result
}

export function useScadaPointReader(): ScadaPointReader {
  /**
   * 获取指定设备的点位并合并最新读数
   * 同一 asset 的并发调用共享同一个网络请求（in-flight 去重）
   * @param asset 设备 asset
   */
  async function fetchDevicePoints(asset: string): Promise<void> {
    // P2-1：顺带清理过期条目 —— Map 长期持有过期 Promise 会累积，
    // clearDevices 时才清空；每次进入清理一次，O(n) 极小
    const now = Date.now()
    for (const [key, entry] of inflightDeviceFetches) {
      if (entry.expiresAt <= now) inflightDeviceFetches.delete(key)
    }

    // 进行中或 1s 复用窗口内的相同请求 → 直接共享，不发新请求
    const existing = inflightDeviceFetches.get(asset)
    if (existing && Date.now() < existing.expiresAt) return existing.promise

    const promise = doFetchDevicePoints(asset).finally(() => {
      // 完成后不立即删除：保留 1s 复用窗口，过期条目由下次调用或 clearDevices 清理
      const entry = inflightDeviceFetches.get(asset)
      if (entry && entry.promise === promise) {
        entry.expiresAt = Date.now() + DEVICE_FETCH_REUSE_MS
      }
    })
    inflightDeviceFetches.set(asset, { promise, expiresAt: Number.MAX_SAFE_INTEGER })
    return promise
  }

  /** fetchDevicePoints 的实际实现（不含去重逻辑） */
  async function doFetchDevicePoints(asset: string): Promise<void> {
    const epoch = devicesEpoch
    const signal = currentAbortController?.signal
    try {
      // 骨架命中缓存：只拉读数；未命中：并行拉骨架 + 读数
      const cachedSkeleton = skeletonCache.get(asset)
      const tasks: Promise<any>[] = [
        dataApi.getReadings({ asset, limit: 1, active_only: false }, { signal })
      ]
      if (!cachedSkeleton) {
        tasks.push(deviceApi.listPoints(asset, { signal }))
      }

      const [readingsResult, pointsResult] = await Promise.allSettled(tasks)

      // clearDevices 已发生：丢弃在途回包，避免离开页面后污染单例状态
      if (epoch !== devicesEpoch) return

      // 如果请求是被 abort 取消的，静默返回（不打 console.error）
      const isAborted = (r: PromiseSettledResult<any> | undefined) =>
        r?.status === 'rejected' && (r.reason as any)?.name === 'CanceledError'
      if (isAborted(readingsResult) || isAborted(pointsResult)) return

      const readings = readingsResult.status === 'fulfilled' ? readingsResult.value.readings : []
      const reading = readings[0]

      // 解析最新读数：点位值映射与历史增量追加共用一份解析结果
      let readingData: ReadingData | undefined
      if (reading) {
        const { standardPoints } = parseStandardPoints(reading.standard_points)
        readingData = { data: reading.data || {}, standardPoints, timestamp: reading.timestamp }
      }

      // 骨架来源：缓存 > 本次拉取成功 > 已有设备旧点位（保留不清空，网络抖动防护）> 空（下轮重试）
      let points: PointConfig[]
      if (cachedSkeleton) {
        points = cachedSkeleton
      } else if (pointsResult?.status === 'fulfilled') {
        points = pointsResult.value
        skeletonCache.set(asset, points)
      } else {
        const existing = devices.value.find(d => d.asset === asset)
        if (existing) {
          // listPoints 失败但有旧点位：原地刷新 currentValue，其余字段全部保留（含 historyCache）
          // 同样遵循 P0-2 原地更新策略，不重建对象
          for (const p of existing.points) {
            const newValue = readingData?.standardPoints.get(p.name)?.value
            if (newValue !== undefined && !Object.is(p.currentValue, newValue)) {
              p.currentValue = newValue
            }
          }
          if (readingData) appendLatestToBoundPoints(asset, readingData.timestamp, readingData)
          return
        }
        // 设备首次出现且 listPoints 失败：本轮放弃，不缓存空骨架，下轮重试
        points = []
      }

      const existingIndex = devices.value.findIndex(d => d.asset === asset)

      if (existingIndex !== -1) {
        // ── 原地更新已有设备：仅当 currentValue 真正变化时才赋值 ──
        // 保留点位对象引用、device 对象引用、points 数组引用不变，
        // 使下游 boundPoint computed 与 watch 在值未变时不触发，
        // 直接削减 GC 抖动与整屏重栅格化次数（P0-2 优化）
        const device = devices.value[existingIndex]
        // 复用设备自带的 _pointIndex：每轮零分配；旧设备首次命中时兜底构建一次
        if (!device._pointIndex) {
          device._pointIndex = new Map(device.points.map(p => [p.name, p]))
        }
        const oldPointMap = device._pointIndex

        for (const pointConfig of points) {
          const newValue = toPointValue(asset, pointConfig, readingData).currentValue
          const oldPoint = oldPointMap.get(pointConfig.name)
          if (oldPoint) {
            // 点位存在：Object.is 比较新旧值，不同才原地更新 currentValue
            // 原地赋值不影响 historyCache 等其他属性
            if (!Object.is(oldPoint.currentValue, newValue)) {
              oldPoint.currentValue = newValue
            }
          } else {
            // 骨架新增点位：创建新对象加入 + 同步索引
            const newPoint = toPointValue(asset, pointConfig, readingData)
            device.points.push(newPoint)
            oldPointMap.set(newPoint.name, newPoint)
          }
        }
        // 注意：旧点位中存在但骨架中已删除的点位暂保留不动（兼容处理）
      } else {
        // ── 新设备：首次出现，拉取设备元信息后初始化 ──
        const device = await deviceApi.get(asset, { signal })
        // 二次守卫：deviceApi.get 期间可能已发生 clearDevices
        if (epoch !== devicesEpoch) return
        const newDevice: ScadaDeviceValue = {
          asset: device.asset,
          name: device.name || device.asset,
          pluginName: device.plugin?.name || '',
          points: points.map(point => toPointValue(asset, point, readingData)),
        }
        // 首次构建 _pointIndex（O(N)，设备生命周期内只做这一次）
        newDevice._pointIndex = new Map(newDevice.points.map(p => [p.name, p]))
        devices.value.push(newDevice)
      }

      // 将本轮最新读数追加到图表绑定点位的历史缓存（内部含基线检查与 timestamp 去重）
      if (readingData) {
        appendLatestToBoundPoints(asset, readingData.timestamp, readingData)
      }
    } catch (e: unknown) {
      // abort 取消的请求静默忽略，不打 error 日志
      if ((e as any)?.name === 'CanceledError') return
      console.error(`Failed to fetch points for device ${asset}:`, e)
    }
  }

  /**
   * 拉取指定点位的历史趋势并写入该点位的 historyCache
   * 调用 /api/data/trend 按 point 级别查询（服务端过滤），比 asset 级全量拉取数据量减 10-50×
   * 同一 asset + pointName + hours + limit 的并发调用共享同一个网络请求（in-flight 去重），
   * 成功结果保留 5s 复用（TTL 缓存），消除图表挂载加载与设备就绪重载的时序性重复请求
   * @param asset 设备 asset
   * @param pointName 点位名
   * @param hours 查询小时数，默认 24
   * @param limit 返回条数上限，默认 100
   */
  async function fetchPointHistory(
    asset: string,
    pointName: string,
    hours: number = 24,
    limit: number = 100
  ): Promise<ScadaPointHistoryEntry[]> {
    // 顺带清理过期历史缓存条目 —— 与 inflightDeviceFetches 的清理逻辑对齐
    const now = Date.now()
    for (const [key, entry] of historyRequestCache) {
      if (entry.expiresAt && entry.expiresAt <= now) historyRequestCache.delete(key)
    }

    const cacheKey = `${asset}:${pointName}:${hours}:${limit}`
    const cached = historyRequestCache.get(cacheKey)

    // TTL 内的相同查询直接复用上一次结果（不发网络请求）
    if (cached?.entries && Date.now() < (cached.expiresAt ?? 0)) {
      applyPointHistory(asset, pointName, cached.entries)
      return cached.entries
    }
    // 正在进行中的相同请求 → 直接共享
    if (cached?.promise) return cached.promise

    const promise = (async () => {
      const epoch = devicesEpoch
      const signal = currentAbortController?.signal
      try {
        const endTime = Date.now() / 1000
        const startTime = endTime - hours * 3600
        const response = await dataApi.getPointTrend(
          asset, pointName, startTime, endTime, limit, { signal }
        )
        // clearDevices 已发生：丢弃在途回包，避免离开页面后污染单例状态
        if (epoch !== devicesEpoch) return []

        // TrendPoint.value 可能是 boolean | number | string，归一为可图表化的 number
        // 后端返回按时间倒序（data.ts 注释），需升序排序
        const entries = response.points
          .map(p => {
            const normalized = normalizeChartValue(p.value)
            if (normalized === undefined) return null
            return { timestamp: p.timestamp, value: normalized }
          })
          .filter((e): e is ScadaPointHistoryEntry => e !== null)
          .sort((a, b) => a.timestamp - b.timestamp)
          .slice(-MAX_HISTORY_SIZE)

        historyRequestCache.set(cacheKey, { entries, expiresAt: Date.now() + HISTORY_CACHE_TTL })
        applyPointHistory(asset, pointName, entries)
        return entries
      } catch (e: unknown) {
        // abort 取消的请求静默忽略，不打 error 日志
        if ((e as any)?.name === 'CanceledError') return []
        console.error(`Failed to fetch point history for ${asset}:${pointName}:`, e)
        return []
      }
    })().finally(() => {
      // 成功时已用「结果条目」整体覆盖本条目（promise 字段消失）；
      // 仍残留 promise 的条目对应失败请求，删除以保证可重试
      const entry = historyRequestCache.get(cacheKey)
      if (entry?.promise === promise) historyRequestCache.delete(cacheKey)
    })

    historyRequestCache.set(cacheKey, { promise })
    return promise
  }

  /**
   * 判断指定点位是否已有非空历史缓存
   * @param asset 设备 asset
   * @param pointName 点位名
   */
  function hasPointHistory(asset: string, pointName: string): boolean {
    return (deviceIndex.value.pointsById.get(asset)?.get(pointName)?.historyCache?.length ?? 0) > 0
  }

  /**
   * 从点位历史缓存中提取趋势数据
   * @param pointName 点位名
   * @param asset 设备 asset；传入时从对应设备读取，否则合并所有设备
   */
  function getPointTrendData(pointName: string, asset?: string): ScadaTrendPoint[] {
    const scanDevices = asset
      ? [deviceIndex.value.byId.get(asset)].filter((d): d is ScadaDeviceValue => !!d)
      : devices.value

    const series: ScadaPointHistoryEntry[] = []
    for (const device of scanDevices) {
      for (const point of device.points) {
        if (point.name === pointName && point.historyCache) {
          series.push(...point.historyCache)
        }
      }
    }

    return series
      .sort((a, b) => a.timestamp - b.timestamp)
      .map(({ timestamp, value }) => ({
        time: new Date(timestamp * 1000).toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' }),
        timestamp: timestamp * 1000,
        value,
        quality: 'good'
      }))
  }

  /**
   * 生成模拟趋势数据（编辑模式或历史数据为空时使用）
   * @param point 点位值对象
   * @param hours 小时数，默认 24
   */
  function generateTrendData(point: ScadaPointValue, hours: number = 24): ScadaTrendPoint[] {
    const now = Date.now()
    const data: ScadaTrendPoint[] = []

    const interval = 60000
    const count = (hours * 3600000) / interval
    const isDigital = point.type === 'digital' || point.standard_data_type === 'bool'

    for (let i = count; i >= 0; i--) {
      const timestamp = now - i * interval
      const time = new Date(timestamp)
      const hour = time.getHours().toString().padStart(2, '0')
      const minute = time.getMinutes().toString().padStart(2, '0')

      let value: number
      if (isDigital) {
        value = Math.random() > 0.5 ? 1 : 0
      } else {
        value = Math.random() * 20
      }

      data.push({
        time: `${hour}:${minute}`,
        timestamp,
        value: isDigital ? value : Math.round(value * 100) / 100,
        quality: Math.random() > 0.05 ? 'good' : 'uncertain'
      })
    }

    return data
  }

  /**
   * 向指定点位写入值
   * @param deviceAsset 设备 asset
   * @param pointName 点位名
   * @param value 要写入的值
   */
  async function writePoint(
    deviceAsset: string,
    pointName: string,
    value: number | boolean | string
  ): Promise<{ success: boolean; message: string }> {
    const device = deviceIndex.value.byId.get(deviceAsset)
    if (!device) {
      return { success: false, message: i18n.global.t('writePoint.deviceNotFound', { asset: deviceAsset }) }
    }

    const point = device.points.find(p => p.name === pointName)
    if (!point) {
      return { success: false, message: i18n.global.t('writePoint.pointNotFound', { name: pointName }) }
    }

    if (!point.writable) {
      return { success: false, message: i18n.global.t('writePoint.pointNotWritable', { name: pointName }) }
    }

    try {
      // 自动组装 BACnet 优先级：metadata 存储值优先 → 系统全局默认 → 不带
      let extraParams: Record<string, unknown> | undefined
      if (device.pluginName === 'bacnet') {
        const systemStore = useSystemStore()
        const priority = point.priority ?? systemStore.visualizationConfig.writeValuePriority
        if (priority !== undefined && priority !== null) {
          extraParams = { priority: Number(priority) }
        }
      }

      const response = await controlApi.writeSetpoint(
        device.pluginName,
        deviceAsset,
        pointName,
        value,
        extraParams
      )

      if (response.status === 'ACCEPTED') {
        const protectionKey = `${deviceAsset}:${pointName}`
        writeProtectionMap.set(protectionKey, {
          value,
          expiresAt: Date.now() + getWriteProtectionDuration()
        })

        // 立即将保护值写入实时缓存，避免回读延迟期间显示旧值
        const existingIndex = devices.value.findIndex(d => d.asset === deviceAsset)
        if (existingIndex !== -1) {
          // 原地更新：与 doFetchDevicePoints 的 P0-2 策略保持一致，
          // 保留 device 引用、points 数组引用、其他点位引用不变，
          // 避免 deviceIndex 重建和全组件 watcher 触发
          const device = devices.value[existingIndex]
          const pointIndex = device.points.findIndex(p => p.name === pointName)
          if (pointIndex !== -1) {
            device.points[pointIndex].currentValue = value
          }
        }

        // 复用同一 asset 的回读定时器：连续写值时只保留最后一次回读
        const existing = pendingFollowUpTimers.get(deviceAsset)
        if (existing) clearTimeout(existing)
        const timer = setTimeout(() => {
          pendingFollowUpTimers.delete(deviceAsset)
          void fetchDevicePoints(deviceAsset)
        }, 2000)
        pendingFollowUpTimers.set(deviceAsset, timer)
        return {
          success: true,
          message: i18n.global.t('writePoint.cmdSent', { id: response.command_id.slice(0, 8) })
        }
      }

      return { success: false, message: i18n.global.t('writePoint.statusAbnormal', { status: response.status }) }
    } catch (e: unknown) {
      const detail = (e as any)?.response?.data?.detail || (e instanceof Error ? e.message : i18n.global.t('writePoint.failed'))
      return { success: false, message: detail }
    }
  }

  /** O(1) 解析点位：按 deviceId（asset 或设备名）+ pointName 查找 */
  function resolvePoint(deviceId: string, pointName: string): ScadaPointValue | null {
    return deviceIndex.value.pointsById.get(deviceId)?.get(pointName) ?? null
  }

  /**
   * 注册设备需求（replace 语义）：以 ownerId 为单位设置其完整需求集合
   * 全新资产立即拉取一次（fire-and-forget，复用 in-flight 去重）
   */
  function registerAssets(ownerId: string, assets: string[]): void {
    for (const [asset, owners] of assetDemand) {
      if (owners.has(ownerId) && !assets.includes(asset)) {
        owners.delete(ownerId)
        if (owners.size === 0) assetDemand.delete(asset)
      }
    }
    for (const asset of assets) {
      if (!asset) continue
      const owners = assetDemand.get(asset)
      if (owners) {
        owners.add(ownerId)
      } else {
        assetDemand.set(asset, new Set([ownerId]))
        void fetchDevicePoints(asset).catch(() => {})
      }
    }
  }

  /** 注销订阅者的全部设备需求（引用计数减一，归零资产从需求表移除） */
  function unregisterAssets(ownerId: string): void {
    for (const [asset, owners] of assetDemand) {
      owners.delete(ownerId)
      if (owners.size === 0) assetDemand.delete(asset)
    }
  }

  /** 当前所有订阅者需求的设备 asset 去重列表 */
  function getDemandedAssets(): string[] {
    return Array.from(assetDemand.keys())
  }

  /**
   * 轻量重置：abort 在途请求 + 清运行时状态，保留数据缓存（跨面板/跨类型预览复用）
   * 调用时机: 面板间 nav-button 跳转（留在预览态，不是彻底退出）
   */
  function clearDevices(): void {
    // 1. abort 所有在途 HTTP 请求：释放浏览器连接池，避免阻塞后续页面
    currentAbortController?.abort()
    currentAbortController = new AbortController()

    // 2. 代际号递增：防止 abort 期间漏网的在途回包污染单例状态
    devicesEpoch++

    // 3. 重置轮询相关运行时状态
    inflightDeviceFetches.clear()
    assetDemand.clear()
    historyVersion.value = 0

    // 4. 清除延迟定时器（旧面板的写值回读不应触发）
    for (const timer of pendingFollowUpTimers.values()) {
      clearTimeout(timer)
    }
    pendingFollowUpTimers.clear()

    // ── 以下全部保留，跨面板复用 ──
    // devices.value                    ← 保留！同设备已加载的实时点位数据
    // skeletonCache                    ← 保留！准静态点位骨架，省 listPoints 请求
    // historyRequestCache              ← 保留！历史查询结果 5s TTL 自然过期
    // writeProtectionMap               ← 保留！全局写值保护
  }

  /**
   * 彻底清空：先执行 clearDevices 轻量重置，再清空所有数据缓存释放内存
   * 调用时机: 用户主动退出预览态（返回按钮）
   */
  function clearAll(): void {
    clearDevices()               // 先 abort + 清运行时
    devices.value = []           // 彻底清空所有设备实时点位
    skeletonCache.clear()        // 彻底清空骨架
    historyRequestCache.clear()  // 彻底清空历史查询缓存
    writeProtectionMap.clear()   // 彻底清空写值保护
  }

  /**
   * 调试用：导出读值中枢保存在内存中的全部缓存结构（返回原始引用，devtools 中可逐层展开）
   */
  function getCacheSnapshot(): Record<string, unknown> {
    return {
      // 实时点位值缓存（最小点位值结构，含当前值；图表绑定点位额外携带 historyCache 历史序列）
      devices: devices.value,
      // O(1) 设备/点位索引：byId（asset/设备名 → 设备）、pointsById（deviceId → 点位名 → 点位值）
      deviceIndex: deviceIndex.value,
      // 历史请求缓存：asset:pointName:hours:limit → { promise?（进行中）, entries? + expiresAt（TTL 结果） }
      historyRequestCache,
      // 点位骨架缓存：asset → 点位定义列表（会话级，避免每轮重拉 listPoints）
      skeletonCache,
      // 设备请求 in-flight 去重表：asset → { promise, expiresAt }（完成后保留 1s 复用窗口）
      inflightDeviceFetches,
      // 设备需求注册表：asset → ownerId 集合（引用计数语义）
      assetDemand,
      // 写值保护表：pointKey → { value, expiresAt }（写后 10s 内优先使用保护值）
      writeProtectionMap,
      // 延迟回读定时器表：asset → setTimeout 句柄（连续写值仅保留最后一次回读）
      pendingFollowUpTimers,
      // 状态代际号：clearDevices 时递增，在途回包据此丢弃
      devicesEpoch
    }
  }

  return {
    historyVersion,
    fetchDevicePoints,
    fetchPointHistory,
    hasPointHistory,
    getPointTrendData,
    generateTrendData,
    writePoint,
    resolvePoint,
    registerAssets,
    unregisterAssets,
    getDemandedAssets,
    getCacheSnapshot,
    clearDevices,
    clearAll
  }
}
