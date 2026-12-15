export interface PointInfo {
  deviceId: string
  deviceName: string
  service?: string
  /** graphic-editor 自动写入 plugin.name；老项目无此字段 */
  type?: string
  pointId: string
  pointName: string
  unit: string
  description: string
}

export interface TriggerConfig {
  mode: string
  onLabel?: string
  offLabel?: string
  label?: string
}

export interface PopupPointBinding {
  id: string
  displayName: string
  pointInfo: PointInfo
  triggerConfig: TriggerConfig
}

export interface ConfigPopupParam {
  enablePopup: boolean
  popupTitle: string
  popupWidth: number
  popupHeight: number
  popupBgColor: string
  popupFontSize: number
  popupFontColor: string
  popupPointBindings: PopupPointBinding[]
}
