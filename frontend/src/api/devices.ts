import api from './index'
import type { AxiosRequestConfig } from 'axios'
import type {
  DeviceConfig,
  DeviceCreateResponse,
  DeviceUpdateResponse,
  PointConfig,
  PointCreateResponse,
  DeviceListResponse,
  BatchOperationResult,
  DeviceReloadResponse,
  DeviceStatus,
  DiscoverPointsRequest,
  DiscoverPointsResponse,
  BatchAddPointsRequest,
  BatchAddPointsResponse,
  BatchDeletePointsRequest,
  BatchDeletePointsResponse,
  // 设备发现相关类型
  DiscoverDevicesRequest,
  DiscoverDevicesResponse,
  NetworkInterfaceResponse
} from './types'

export const deviceApi = {
  async list(params?: {
    status?: DeviceStatus
    plugin_name?: string
    tags?: string[]
    enabled?: boolean
  }): Promise<DeviceListResponse> {
    const res = await api.get('/api/devices/', { params })
    return res.data
  },

  async getLatest(activeOnly = true): Promise<{ count: number; devices: any[] }> {
    const res = await api.get('/api/devices/latest', { params: { active_only: activeOnly } })
    return res.data
  },

  async getConnectionStatus(): Promise<Record<string, string>> {
    const res = await api.get('/api/devices/connection-status')
    return res.data
  },

  async get(asset: string, config?: AxiosRequestConfig): Promise<DeviceConfig> {
    const res = await api.get(`/api/devices/${asset}`, config)
    return res.data
  },

  async create(device: DeviceConfig): Promise<DeviceCreateResponse> {
    const res = await api.post('/api/devices/', device)
    return res.data
  },

  async update(
    asset: string,
    updates: Record<string, unknown>,
    background = false
  ): Promise<DeviceUpdateResponse> {
    const res = await api.put(`/api/devices/${asset}`, updates, {
      params: { background }
    })
    return res.data
  },

  async delete(asset: string, background = false): Promise<void> {
    await api.delete(`/api/devices/${asset}`, { params: { background } })
  },

  async addPoint(asset: string, point: PointConfig): Promise<PointCreateResponse> {
    const res = await api.post(`/api/devices/${asset}/points`, point)
    return res.data
  },

  async listPoints(asset: string, config?: AxiosRequestConfig): Promise<PointConfig[]> {
    const res = await api.get(`/api/devices/${asset}/points`, config)
    return res.data
  },

  async updatePoint(asset: string, pointName: string, updates: Record<string, unknown>): Promise<PointCreateResponse> {
    // 点位名可能含 "#"（URL fragment 分隔符），必须编码为 %23
    const res = await api.put(`/api/devices/${asset}/points/${encodeURIComponent(pointName)}`, updates)
    return res.data
  },

  async removePoint(asset: string, pointName: string): Promise<void> {
    await api.delete(`/api/devices/${asset}/points/${encodeURIComponent(pointName)}`)
  },

  async batchRemovePoints(asset: string, pointNames: string[]): Promise<BatchDeletePointsResponse> {
    const body: BatchDeletePointsRequest = { point_names: pointNames }
    // 批量删除含一次插件重载（可能走网络连接测试），放宽超时
    const res = await api.delete(`/api/devices/${asset}/points/batch`, {
      data: body,
      timeout: 60000
    })
    return res.data
  },

  async batchCreate(devices: DeviceConfig[]): Promise<BatchOperationResult> {
    const res = await api.post('/api/devices/batch', devices)
    return res.data
  },

  async reload(asset: string): Promise<DeviceReloadResponse> {
    const res = await api.post(`/api/devices/${asset}/reload`)
    return res.data
  },

  async reloadAll(assets?: string[]): Promise<DeviceReloadResponse> {
    const res = await api.post('/api/devices/reload', assets)
    return res.data
  },

  async exportDevices(assets?: string[]): Promise<Record<string, unknown>> {
    const res = await api.post('/api/devices/export', assets)
    return res.data
  },

  async importDevices(data: Record<string, unknown>, overwrite = false): Promise<BatchOperationResult> {
    const res = await api.post('/api/devices/import', data, { params: { overwrite } })
    return res.data
  },

  // ========== 设备发现相关API ==========

  async discoverDevices(request: DiscoverDevicesRequest): Promise<DiscoverDevicesResponse> {
    const res = await api.post('/api/devices/discover/bacnet', request, { timeout: 60000 })
    return res.data
  },

  async getNetworkInterfaces(): Promise<NetworkInterfaceResponse[]> {
    const res = await api.get('/api/devices/network-interfaces')
    return res.data
  },

  // ========== 点位发现相关API ==========

  async discoverPoints(asset: string, request: DiscoverPointsRequest): Promise<DiscoverPointsResponse> {
    // 点位发现涉及网络扫描与对象枚举，耗时可能较长，放宽到 120 秒
    const res = await api.post(`/api/devices/${asset}/discover-points`, request, {
      timeout: 120000
    })
    return res.data
  },

  async batchAddPoints(asset: string, request: BatchAddPointsRequest): Promise<BatchAddPointsResponse> {
    // 批量添加含一次插件重载（可能走网络连接测试），放宽超时
    const res = await api.post(`/api/devices/${asset}/points/batch`, request, {
      timeout: 120000
    })
    return res.data
  }
}
