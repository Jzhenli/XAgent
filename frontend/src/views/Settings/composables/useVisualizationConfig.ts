import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useSystemStore, type VisualizationConfig } from '@/stores/system'
import { settingsApi } from '@/api/settings'

const SETTINGS_KEY = 'visualization.polling_interval'
const AUTO_JUMP_PREVIEW_KEY = 'visualization.auto_jump_preview'
const LAST_PREVIEW_URL_KEY = 'visualization.last_preview_url'
const ALERT_POLLING_ENABLED_KEY = 'visualization.alert_polling_enabled'
const WRITE_VALUE_PRIORITY_KEY = 'visualization.write_value_priority'
const ENABLE_FLOATING_BALL_KEY = 'visualization.enable_floating_ball'
const DEFAULT_POLLING_INTERVAL = 3000
const DEFAULT_WRITE_VALUE_PRIORITY = 16

const createDefaultDraft = (): VisualizationConfig => ({
  pollingInterval: DEFAULT_POLLING_INTERVAL,
  autoJumpPreview: false,
  lastPreviewUrl: '',
  alertPollingEnabled: false,
  writeValuePriority: DEFAULT_WRITE_VALUE_PRIORITY,
  enableFloatingBall: false,
})

export function useVisualizationConfig() {
  const { t } = useI18n()
  const systemStore = useSystemStore()
  const configLoading = ref(false)

  /** 编辑草稿：表单绑定此对象，修改不会立即写入全局 store */
  const draft = ref<VisualizationConfig>(createDefaultDraft())

  /** 将 store 中的当前值同步到草稿（供表单回显 / 保存后重置） */
  function syncDraftFromStore() {
    draft.value = { ...systemStore.visualizationConfig }
  }

  /** 从后端批量加载可视化配置，读不到则使用默认值 */
  async function loadVisualizationConfig() {
    try {
      const { settings } = await settingsApi.list()

      const value = settings[SETTINGS_KEY]
      systemStore.visualizationConfig.pollingInterval =
        value !== null && typeof value === 'number' ? value : DEFAULT_POLLING_INTERVAL

      const autoJumpValue = settings[AUTO_JUMP_PREVIEW_KEY]
      systemStore.visualizationConfig.autoJumpPreview =
        autoJumpValue !== null && typeof autoJumpValue === 'boolean' ? autoJumpValue : false

      const savedUrl = settings[LAST_PREVIEW_URL_KEY]
      systemStore.visualizationConfig.lastPreviewUrl = savedUrl ?? ''

      const alertPollingValue = settings[ALERT_POLLING_ENABLED_KEY]
      systemStore.visualizationConfig.alertPollingEnabled =
        alertPollingValue !== null && typeof alertPollingValue === 'boolean' ? alertPollingValue : false

      const priorityValue = settings[WRITE_VALUE_PRIORITY_KEY]
      systemStore.visualizationConfig.writeValuePriority =
        priorityValue !== null && typeof priorityValue === 'number' ? priorityValue : DEFAULT_WRITE_VALUE_PRIORITY

      const floatingBallValue = settings[ENABLE_FLOATING_BALL_KEY]
      systemStore.visualizationConfig.enableFloatingBall =
        floatingBallValue !== null && typeof floatingBallValue === 'boolean' ? floatingBallValue : false
    } catch (err) {
      console.warn('Failed to load visualization config from backend:', err)
      systemStore.visualizationConfig.pollingInterval = DEFAULT_POLLING_INTERVAL
      systemStore.visualizationConfig.autoJumpPreview = false
      systemStore.visualizationConfig.lastPreviewUrl = ''
      systemStore.visualizationConfig.alertPollingEnabled = false
      systemStore.visualizationConfig.writeValuePriority = DEFAULT_WRITE_VALUE_PRIORITY
      systemStore.visualizationConfig.enableFloatingBall = false
    } finally {
      // 无论成功失败都把 store 当前值同步到草稿，保证表单有可回显的数据
      syncDraftFromStore()
    }
  }

  /** 保存可视化配置到后端：只提交被修改的字段 */
  async function handleSaveVisualization() {
    configLoading.value = true
    try {
      // 1. 对比 draft 与 store，收集需要提交的字段
      const changedEntries: Array<[key: string, value: any]> = []
      const d = draft.value
      const s = systemStore.visualizationConfig

      if (d.pollingInterval !== s.pollingInterval)
        changedEntries.push([SETTINGS_KEY, d.pollingInterval])
      if (d.autoJumpPreview !== s.autoJumpPreview)
        changedEntries.push([AUTO_JUMP_PREVIEW_KEY, d.autoJumpPreview])
      if (d.lastPreviewUrl !== s.lastPreviewUrl)
        changedEntries.push([LAST_PREVIEW_URL_KEY, d.lastPreviewUrl])
      if (d.alertPollingEnabled !== s.alertPollingEnabled)
        changedEntries.push([ALERT_POLLING_ENABLED_KEY, d.alertPollingEnabled])
      if (d.writeValuePriority !== s.writeValuePriority)
        changedEntries.push([WRITE_VALUE_PRIORITY_KEY, d.writeValuePriority])
      if (d.enableFloatingBall !== s.enableFloatingBall)
        changedEntries.push([ENABLE_FLOATING_BALL_KEY, d.enableFloatingBall])

      // 2. 全部没变化 → 直接返回，不发请求也不弹 toast
      if (changedEntries.length === 0) return

      // 3. 草稿 → 全局 store（全量赋值，Vue 浅比较会跳过值未变的字段）
      Object.assign(s, d)

      // 4. 只对变化的字段调用后端
      await Promise.all(changedEntries.map(([key, value]) => settingsApi.set(key, value)))
      ElMessage.success(t('settings.config_saved'))
    } catch (err) {
      ElMessage.error(t('settings.config_save_failed'))
    } finally {
      configLoading.value = false
    }
  }

  return {
    /** 全局生效的可视化配置（其他业务代码读这个） */
    systemStore,
    /** 表单草稿（GeneralConfig.vue 绑定这个） */
    draft,
    configLoading,
    handleSaveVisualization,
    loadVisualizationConfig,
    syncDraftFromStore,
  }
}
