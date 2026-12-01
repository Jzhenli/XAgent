import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useSystemStore, type VisualizationConfig } from '@/stores/system'
import { settingsApi } from '@/api/settings'

const SETTINGS_KEY = 'visualization.polling_interval'
const AUTO_JUMP_PREVIEW_KEY = 'visualization.auto_jump_preview'
const LAST_PREVIEW_URL_KEY = 'visualization.last_preview_url'
const ALERT_POLLING_ENABLED_KEY = 'visualization.alert_polling_enabled'
const DEFAULT_POLLING_INTERVAL = 3000

const createDefaultDraft = (): VisualizationConfig => ({
  pollingInterval: DEFAULT_POLLING_INTERVAL,
  autoJumpPreview: false,
  lastPreviewUrl: '',
  alertPollingEnabled: false,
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
    } catch (err) {
      console.warn('Failed to load visualization config from backend:', err)
      systemStore.visualizationConfig.pollingInterval = DEFAULT_POLLING_INTERVAL
      systemStore.visualizationConfig.autoJumpPreview = false
      systemStore.visualizationConfig.lastPreviewUrl = ''
      systemStore.visualizationConfig.alertPollingEnabled = false
    } finally {
      // 无论成功失败都把 store 当前值同步到草稿，保证表单有可回显的数据
      syncDraftFromStore()
    }
  }

  /** 保存可视化配置到后端：先把草稿写入 store，再提交后端 */
  async function handleSaveVisualization() {
    configLoading.value = true
    try {
      // 1. 草稿 → 全局 store（此时才对其他监听者生效）
      Object.assign(systemStore.visualizationConfig, draft.value)

      // 2. 持久化到后端
      await Promise.all([
        settingsApi.set(SETTINGS_KEY, draft.value.pollingInterval),
        settingsApi.set(AUTO_JUMP_PREVIEW_KEY, draft.value.autoJumpPreview),
        settingsApi.set(LAST_PREVIEW_URL_KEY, draft.value.lastPreviewUrl),
        settingsApi.set(ALERT_POLLING_ENABLED_KEY, draft.value.alertPollingEnabled),
      ])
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
