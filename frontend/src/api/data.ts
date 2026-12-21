import api from './index'
import type { AxiosRequestConfig } from 'axios'

export interface Reading {
  asset: string
  timestamp: number
  service_name: string
  data: Record<string, unknown>
  tags: string[]
  standard_points: StandardPoint[]
  device_status: string | null
}

export interface StandardPoint {
  name: string
  point_name?: string
  value: number | boolean | string
  unit?: string
  data_type?: string
  quality?: string
  timestamp?: number
  value_text?: string
}

export interface ReadingsResponse {
  count: number
  readings: Reading[]
}

export interface TrendPoint {
  timestamp: number
  value: number | boolean | string
  quality: string
}

export interface PointTrendResponse {
  count: number
  points: TrendPoint[]
}

export interface PointLatestValue {
  asset: string
  point: string
  found: boolean
  value: number | boolean | string | Record<string, unknown> | unknown[] | null
  quality: string | null
  value_text?: string | null
  timestamp?: number | null
  seen_at?: number | null
  error_code?: number | null
}

export interface PointsLatestResponse {
  count: number
  points: PointLatestValue[]
}

export const dataApi = {
  async getReadings(params?: {
    asset?: string
    start_time?: number
    end_time?: number
    limit?: number
    active_only?: boolean
  }, config?: AxiosRequestConfig): Promise<ReadingsResponse> {
    const res = await api.get('/api/data/readings', { params, ...config })
    return res.data
  },

  async getLatestReadings(asset: string, limit = 1): Promise<ReadingsResponse> {
    return this.getReadings({ asset, limit, active_only: false })
  },

  /**
   * 批量查询点位最新值：传 1 个点位即单点查询，可跨设备。
   * found=false 表示点位不存在，区别于 value=null（点位存在但值为空）。
   */
  async getLatestValues(
    points: Array<{ asset: string; point: string }>,
    config?: AxiosRequestConfig
  ): Promise<PointsLatestResponse> {
    const res = await api.post('/api/data/points/latest', { points }, config)
    return res.data
  },

  async getHistoryReadings(
    asset: string,
    startTime: number,
    endTime: number,
    limit = 1000
  ): Promise<ReadingsResponse> {
    return this.getReadings({
      asset,
      start_time: startTime,
      end_time: endTime,
      limit,
      active_only: false
    })
  },

  /**
   * 单点位历史趋势查询：服务端过滤，仅返回 {timestamp, value, quality}
   * 注意：timestamp 为 Unix 秒级时间戳，按时间倒序返回（由调用方负责单位转换与排序）
   */
  async getPointTrend(
    asset: string,
    point: string,
    startTime?: number,
    endTime?: number,
    limit = 1000,
    config?: AxiosRequestConfig
  ): Promise<PointTrendResponse> {
    const res = await api.get('/api/data/trend', {
      params: { asset, point, start_time: startTime, end_time: endTime, limit },
      ...config
    })
    return res.data
  },

  async deleteReadings(beforeTimestamp: number): Promise<{ success: boolean; deleted: number }> {
    const res = await api.delete('/api/data/readings', { params: { before_timestamp: beforeTimestamp } })
    return res.data
  },

  async getCollectionStats(params?: {
    start_time?: number
    end_time?: number
    interval?: 'hour' | 'day'
  }): Promise<{
    stats: Array<{ time: string; count: number; timestamp: number }>
    total_count: number
    avg_rate: number
  }> {
    const res = await api.get('/api/data/stats', { params })
    return res.data
  },

  async getDataQuality(): Promise<{
    good: number
    bad: number
    uncertain: number
    total: number
    quality_rate: number
  }> {
    const res = await api.get('/api/data/quality')
    return res.data
  }
}
