import { ref, computed, type InjectionKey, type Ref } from 'vue'
import { deviceApi } from '@/api/devices'
import { dataApi, type PointLatestValue, type PointsLatestResponse } from '@/api/data'
import { controlApi } from '@/api/control'
import { useSystemStore } from '@/stores/system'
import type { PointConfig } from '@/api/types'
import { isPointWritable } from '@/utils/pointMapping'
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
  /** 点位级注册（replace 语义）：ownerId 声明 设备→绑定点集；新需求立即按过滤条件拉取一次 */
  registerPointDemands: (ownerId: string, demands: Map<string, Set<string>>) => void
  /** 注销订阅者的全部设备需求 */
  unregisterAssets: (ownerId: string) => void
  /** 当前所有订阅者需求的设备 asset 去重列表 */
  getDemandedAssets: () => string[]
  /** 当前所有订阅者点位需求的并集：asset → Set<pointName>（轮询 pointFilter 用） */
  getDemandedBindings: () => Map<string, Set<string>>
  /** 批量获取多台设备最新点位值：跨设备合并为一次 POST /api/data/points/latest；
   *  pointFilter 可选，命中时仅查询该设备被绑定的点位，未命中设备查询骨架全量点位 */
  fetchPointsBatch: (assets: string[], pointFilter?: Map<string, Set<string>>) => Promise<void>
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

/** 新设备初始化进行中标记：并发轮询在 deviceApi.get 返回前不会重复 push 同一设备 */
const pendingDeviceInits = new Set<string>()

/** 设备需求注册表：asset → 需要该资产的 ownerId 集合（引用计数），供订阅者（graphic 面板等）声明轮询需求 */
const assetDemand = new Map<string, Set<string>>()

/**
 * 点位级需求注册表：asset → (pointName → Set<ownerId>)
 * 订阅者声明"设备的哪些绑定点"，引用计数语义。轮询的 pointFilter 与 Graphic 图元绑定同源，
 * 不再依赖 scada.currentPanel（避免残留上个面板的绑定，也让缓存按需创建点位）。
 */
const pointDemand = new Map<string, Map<string, Set<string>>>()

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

/** latest 值归一：仅接受标量（number/boolean/string），对象/数组/null 视为无效值 */
function normalizeLatestValue(value: PointLatestValue['value']): number | boolean | string | undefined {
  if (typeof value === 'number' || typeof value === 'boolean' || typeof value === 'string') return value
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
 * 将本轮 latest 接口响应解析为 设备 → 点位名 → PointLatestValue 的嵌套 Map
 * 仅保留 found=true 的点位；asset 维度分组供批量回包按设备应用
 */
function parseLatestByAsset(resp: PointsLatestResponse): Map<string, Map<string, PointLatestValue>> {
  const byAsset = new Map<string, Map<string, PointLatestValue>>()
  for (const p of resp.points) {
    if (!p.found) continue
    let map = byAsset.get(p.asset)
    if (!map) {
      map = new Map()
      byAsset.set(p.asset, map)
    }
    map.set(p.point, p)
  }
  return byAsset
}

/**
 * 将本轮最新读数追加到该设备所有已持有历史缓存的点位（即图表绑定的点位）
 * 采样时间取客户端当前时间（秒）而非 latest 返回的点位 timestamp ——
 * 后者语义是"该点位最后一次变化时间"，非单调，直接作为时间序列键会导致
 * 追加被下一行的去重判断全部跳过或时间轴乱序；客户端采样时间与原 readings 快照时间语义一致
 */
function appendLatestToBoundPoints(asset: string, latestMap: Map<string, PointLatestValue>): void {
  const device = devices.value.find(d => d.asset === asset || d.name === asset)
  if (!device) return

  const timestamp = Math.floor(Date.now() / 1000)

  let appended = false
  for (const point of device.points) {
    const series = point.historyCache
    // 仅对非图表绑定点位（无 historyCache 属性）跳过；
    // 图表绑定点位即使 historyCache 为空（历史 API 返回空），也将实时读数写入作为初始基线，
    // 既打破"空缓存无法追加 → 图表永远空数据"的功能死锁，
    // 也让 hasPointHistory() 返回 true 停止 30s 兜底轮询的无限重试
    if (!series) continue
    if (series.length > 0 && timestamp <= series[series.length - 1].timestamp) continue

    // 写保护期内追加保护值，让趋势曲线与实时显示对齐，避免"下凹"假象
    const protection = writeProtectionMap.get(`${asset}:${point.name}`)
    const rawValue =
      protection && Date.now() < protection.expiresAt
        ? protection.value
        : latestMap.get(point.name)?.value
    const value = normalizeChartValue(rawValue)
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
function toPointValue(asset: string, point: PointConfig, latestValue: PointLatestValue | undefined): ScadaPointValue {
  const result: ScadaPointValue = {
    name: point.name,
    type: point.standard_data_type === 'bool' ? 'digital' : 'analog',
    standard_data_type: point.standard_data_type,
    writable: isPointWritable(point),
    currentValue: normalizeLatestValue(latestValue?.value)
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
   * 获取指定设备的点位并合并最新读数（单设备入口）
   * 与批量入口共用同一 in-flight 去重表，并发调用会被合并
   * @param asset 设备 asset
   */
  function fetchDevicePoints(asset: string): Promise<void> {
    return fetchPointsBatch([asset])
  }

  /**
   * 批量获取多台设备的最新点位值（唯一公共入口，统一承担 in-flight 去重）
   * - 在途或 1s 复用窗口内的 asset 直接跳过，避免首屏多入口并发重复请求
   * - pointFilter 命中时仅查询被绑定点位，未命中设备查询骨架全量点位
   * @param assets 设备 asset 列表
   * @param pointFilter 设备 asset → 绑定点位名集合（可选）
   */
  async function fetchPointsBatch(
    assets: string[],
    pointFilter?: Map<string, Set<string>>
  ): Promise<void> {
    // P2-1：顺带清理过期条目 —— Map 长期持有过期 Promise 会累积，
    // clearDevices 时才清空；每次进入清理一次，O(n) 极小
    const now = Date.now()
    for (const [key, entry] of inflightDeviceFetches) {
      if (entry.expiresAt <= now) inflightDeviceFetches.delete(key)
    }

    // 过滤在途 / 复用窗口内的 asset：轮询 tick、boundAssets watch、registerAssets
    // 即时拉取等多个入口共享同一批请求，低端平板上避免重复 POST
    const targets = Array.from(new Set(assets)).filter(asset => {
      const entry = inflightDeviceFetches.get(asset)
      return !(entry && Date.now() < entry.expiresAt)
    })
    if (targets.length === 0) return

    // 发请求前先登记在途：同一批 asset 共享同一 Promise
    const promise = executeBatchFetch(targets, pointFilter).finally(() => {
      // 完成后不立即删除：保留 1s 复用窗口，过期条目由下次调用或 clearDevices 清理
      const expiresAt = Date.now() + DEVICE_FETCH_REUSE_MS
      for (const asset of targets) {
        const entry = inflightDeviceFetches.get(asset)
        if (entry && entry.promise === promise) {
          entry.expiresAt = expiresAt
        }
      }
    })
    for (const asset of targets) {
      inflightDeviceFetches.set(asset, { promise, expiresAt: Number.MAX_SAFE_INTEGER })
    }
    return promise
  }

  /**
   * fetchPointsBatch 的实际实现（不含去重）：
   * 骨架缺失设备并行补拉 → 组装点位查询列表 → 单次 POST → 逐设备应用
   */
  async function executeBatchFetch(
    assets: string[],
    pointFilter?: Map<string, Set<string>>
  ): Promise<void> {
    const epoch = devicesEpoch
    const signal = currentAbortController?.signal
    try {
      // 1. 骨架未就绪的设备：并行拉取点位骨架（准静态，会话级缓存）
      const missingSkeletons = assets.filter(a => !skeletonCache.has(a))
      if (missingSkeletons.length > 0) {
        const results = await Promise.allSettled(
          missingSkeletons.map(asset => deviceApi.listPoints(asset, { signal }))
        )
        // clearDevices 已发生：丢弃在途回包
        if (epoch !== devicesEpoch) return
        results.forEach((r, i) => {
          if (r.status === 'fulfilled') {
            skeletonCache.set(missingSkeletons[i], r.value)
          }
        })
      }

      // 2. 组装本轮 latest 查询列表：优先只查绑定点位，未提供过滤的设备查骨架全量
      const queryPoints: Array<{ asset: string; point: string }> = []
      for (const asset of assets) {
        const skeleton = skeletonCache.get(asset)
        if (!skeleton?.length) continue
        const filter = pointFilter?.get(asset)
        if (filter && filter.size > 0) {
          // 仅绑定点位：请求体从"整设备数百点"收敛到"实际渲染的数十点"
          for (const pointName of filter) {
            queryPoints.push({ asset, point: pointName })
          }
        } else {
          for (const p of skeleton) {
            queryPoints.push({ asset, point: p.name })
          }
        }
      }
      if (queryPoints.length === 0) return

      // 3. 一次 POST 合并全部设备点位查询
      const resp = await dataApi.getLatestValues(queryPoints, { signal })
      if (epoch !== devicesEpoch) return
      const latestByAsset = parseLatestByAsset(resp)

      // 4. 逐设备应用读数（原地更新优先，新设备初始化兜底）
      for (const asset of assets) {
        applyLatestToDevice(asset, latestByAsset.get(asset))
      }
    } catch (e: unknown) {
      // abort 取消的请求静默忽略，不打 error 日志
      if ((e as any)?.name === 'CanceledError') return
      console.error(`Failed to fetch latest values for devices [${assets.join(', ')}]:`, e)
    }
  }

  /**
   * 将单设备的 latest Map 应用到 devices 缓存：
   * - 已有设备：原地更新 currentValue（Object.is 比较，未变不触发 watch）
   * - 回包缺失点位（found=false / 查询失败）：保留旧值，避免弱网抖动闪空
   * - 新设备：pendingDeviceInits 串行化初始化，防止并发轮询重复 push
   * - listPoints 失败的设备：本轮跳过，等下轮骨架就绪
   */
  function applyLatestToDevice(asset: string, latestMap: Map<string, PointLatestValue> | undefined): void {
    const skeleton = skeletonCache.get(asset)
    if (!skeleton) return  // 骨架未就绪（如 listPoints 失败）：本轮跳过，下轮重试

    // asset / name 双匹配：兼容历史数据中 deviceId 存设备名的情况
    const existing = devices.value.find(d => d.asset === asset || d.name === asset)

    if (existing) {
      // ── 原地更新已有设备：仅当 currentValue 真正变化时才赋值 ──
      if (!existing._pointIndex) {
        existing._pointIndex = new Map(existing.points.map(p => [p.name, p]))
      }
      const pointIndex = existing._pointIndex

      for (const pointConfig of skeleton) {
        const latest = latestMap?.get(pointConfig.name)
        const oldPoint = pointIndex.get(pointConfig.name)
        if (oldPoint) {
          // 写保护期门禁：跳过本轮覆盖，UI 钉死用户刚写的值（含保护已过期的顺手清理）
          const protectionKey = `${asset}:${pointConfig.name}`
          const protection = writeProtectionMap.get(protectionKey)
          if (protection) {
            if (Date.now() < protection.expiresAt) continue
            writeProtectionMap.delete(protectionKey)
          }
          // 回包未含该点位：保留上一轮值，弱网点位级抖动不应清空显示值
          if (latest === undefined) continue
          const newValue = normalizeLatestValue(latest.value)
          if (!Object.is(oldPoint.currentValue, newValue)) {
            oldPoint.currentValue = newValue
          }
        } else {
          // 骨架新增点位：创建新对象加入 + 同步索引
          const newPoint = toPointValue(asset, pointConfig, latest)
          existing.points.push(newPoint)
          pointIndex.set(newPoint.name, newPoint)
        }
      }
    } else {
      // ── 新设备：pendingDeviceInits 保证同一 asset 只初始化一次 ──
      // 低端平板弱网下 deviceApi.get 可能跨多个轮询周期，期间并发调用若都判定"设备不存在"
      // 会 push 出重复设备项，导致 deviceIndex 被后者覆盖、界面值停止刷新
      if (pendingDeviceInits.has(asset)) return
      pendingDeviceInits.add(asset)
      void (async () => {
        const epoch = devicesEpoch
        const signal = currentAbortController?.signal
        try {
          const device = await deviceApi.get(asset, { signal })
          if (epoch !== devicesEpoch) return
          const newDevice: ScadaDeviceValue = {
            asset: device.asset,
            name: device.name || device.asset,
            pluginName: device.plugin?.name || '',
            points: skeleton.map(point => toPointValue(asset, point, latestMap?.get(point.name))),
          }
          newDevice._pointIndex = new Map(newDevice.points.map(p => [p.name, p]))
          devices.value.push(newDevice)
          // 设备真正就绪后补一轮历史基线，首屏图表不必等下一轮轮询
          if (latestMap) appendLatestToBoundPoints(asset, latestMap)
        } catch (e) {
          if ((e as any)?.name === 'CanceledError') return
          console.error(`Failed to init device ${asset}:`, e)
        } finally {
          pendingDeviceInits.delete(asset)
        }
      })()
      return
    }

    // 图表绑定点位历史增量追加（内部含基线检查与 timestamp 去重）
    if (latestMap) {
      appendLatestToBoundPoints(asset, latestMap)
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

        // 立即将保护值写入实时缓存，避免回读延迟期间显示旧值。
        // device 是 byId 解析出的设备对象引用（与 devices.value 数组内同一对象，
        // 且 byId 兼容 asset/设备名双索引），直接原地更新即可，
        // 保留 device 引用、points 数组引用、其他点位引用不变，
        // 避免 deviceIndex 重建和全组件 watcher 触发
        const pointIndex = device.points.findIndex(p => p.name === pointName)
        if (pointIndex !== -1) {
          device.points[pointIndex].currentValue = value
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

  /**
   * 点位级注册（replace 语义）：ownerId 声明 设备 → 绑定点集
   * - 先撤销该 owner 旧的点位引用（级联清空空集合）
   * - 对"本次新出现的设备"立即按过滤条件拉取一次（fire-and-forget，复用 in-flight 去重）
   * - 同时把设备级 assetDemand 补齐，保证 getDemandedAssets 能覆盖这些设备
   */
  function registerPointDemands(ownerId: string, demands: Map<string, Set<string>>): void {
    // ① 撤销该 owner 旧点位引用
    for (const [asset, pointMap] of pointDemand) {
      for (const [pointName, owners] of pointMap) {
        if (owners.delete(ownerId) && owners.size === 0) pointMap.delete(pointName)
      }
      if (pointMap.size === 0) pointDemand.delete(asset)
    }

    // ② 登记新需求
    for (const [asset, points] of demands) {
      if (!asset || !points?.size) continue
      let pointMap = pointDemand.get(asset)
      if (!pointMap) {
        pointMap = new Map()
        pointDemand.set(asset, pointMap)
      }
      for (const pointName of points) {
        const owners = pointMap.get(pointName)
        if (owners) owners.add(ownerId)
        else pointMap.set(pointName, new Set([ownerId]))
      }
    }

    // ③ 设备级需求同步（供 getDemandedAssets 轮询目标使用）
    const newAssets: string[] = []
    for (const asset of demands.keys()) {
      let owners = assetDemand.get(asset)
      if (!owners) {
        owners = new Set()
        assetDemand.set(asset, owners)
        newAssets.push(asset)
      }
      owners.add(ownerId)
    }

    // ④ 新设备按点位过滤立即拉取一次（首次即为过滤查询，避免全量）
    if (newAssets.length > 0) {
      void fetchPointsBatch(newAssets, demands).catch(() => {})
    }
  }

  /** 注销订阅者的全部设备需求（同时清掉其点位级需求引用） */
  function unregisterAssets(ownerId: string): void {
    for (const [asset, owners] of assetDemand) {
      owners.delete(ownerId)
      if (owners.size === 0) assetDemand.delete(asset)
    }
    // 同步清理点位级需求
    for (const [asset, pointMap] of pointDemand) {
      for (const [pointName, owners] of pointMap) {
        if (owners.delete(ownerId) && owners.size === 0) pointMap.delete(pointName)
      }
      if (pointMap.size === 0) pointDemand.delete(asset)
    }
  }

  /** 当前所有订阅者需求的设备 asset 去重列表 */
  function getDemandedAssets(): string[] {
    return Array.from(assetDemand.keys())
  }

  /** 点位需求并集：asset → Set<pointName>（轮询 pointFilter 用） */
  function getDemandedBindings(): Map<string, Set<string>> {
    const merged = new Map<string, Set<string>>()
    for (const [asset, pointMap] of pointDemand) {
      const set = new Set<string>()
      for (const pointName of pointMap.keys()) set.add(pointName)
      merged.set(asset, set)
    }
    return merged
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
    pendingDeviceInits.clear()
    assetDemand.clear()
    pointDemand.clear()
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
      // 新设备初始化进行中标记：asset 集合（防止并发轮询重复 push）
      pendingDeviceInits,
      // 设备需求注册表：asset → ownerId 集合（引用计数语义）
      assetDemand,
      // 点位级需求注册表：asset → (pointName → ownerId 集合)
      pointDemand,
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
    fetchPointsBatch,
    fetchPointHistory,
    hasPointHistory,
    getPointTrendData,
    generateTrendData,
    writePoint,
    resolvePoint,
    registerAssets,
    registerPointDemands,
    unregisterAssets,
    getDemandedAssets,
    getDemandedBindings,
    getCacheSnapshot,
    clearDevices,
    clearAll
  }
}
