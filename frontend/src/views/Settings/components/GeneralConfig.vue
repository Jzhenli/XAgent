<template>
  <div class="settings-section">
    <div class="settings-header">
      <h3>{{ $t("settings.menu.general") }}</h3>
      <div class="settings-header-actions">
        <span v-if="canUpdate" class="config-hint-inline save-hint">
          {{ $t("settings.general.storage_config_hint") }}
        </span>
        <div
          v-if="canUpdate"
          class="action-btn download"
          :class="{ loading: configLoading }"
          @click="emit('save')"
        >
          <span v-if="configLoading" class="btn-spinner"></span>
          {{ $t("settings.general.save_config") }}
        </div>
        
      </div>
    </div>

    <!-- 日志配置 -->
    <div class="config-group">
      <div class="config-group-title">
        {{ $t("settings.general.log_config_title") }}
      </div>
      <el-form
        label-width="140px"
        label-position="left"
        class="settings-form"
        v-loading="configLoading"
      >
        <!-- 日志级别 -->
        <el-form-item :label="$t('settings.general.log_level')">
          <el-select
            v-model="systemConfig.logging.level"
            class="scada-select"
            popper-class="scada-select-dropdown"
          >
            <el-option
              v-for="level in logLevels"
              :key="level"
              :label="level"
              :value="level"
            />
          </el-select>
          <span class="config-hint-inline">
            {{ $t("settings.general.log_level_hint") }}
          </span>
        </el-form-item>

        <!-- 日志数字配置项 -->
        <el-form-item
          v-for="field in logNumberFields"
          :key="field.key"
          :label="$t(field.labelKey)"
        >
          <el-input-number
            v-model="systemConfig.logging[field.key]"
            class="plain-input-number"
            :min="field.min"
            :max="field.max"
            :step="field.step"
          />
          <span v-if="field.unitKey" class="config-unit">
            {{ $t(field.unitKey) }}
          </span>
        </el-form-item>
      </el-form>
    </div>

    <!-- 存储配置 -->
    <div class="config-group">
      <div class="config-group-title">
        {{ $t("settings.general.storage_config_title") }}
      </div>
      <el-form label-width="140px" label-position="left" class="settings-form storage-form">
        <!-- 存储数字配置项 -->
        <el-form-item
          v-for="field in storageFields"
          :key="field.key"
          :label="$t(field.labelKey)"
        >
          <el-input-number
            v-model="systemConfig.storage[field.key]"
            class="plain-input-number"
            :min="field.min"
            :max="field.max"
            :step="field.step"
          />
          <span v-if="field.unitKey && field.hintKey" class="config-unit">
            {{ $t(field.unitKey) }} ({{ $t(field.hintKey) }})
          </span>
        </el-form-item>
        <!-- 清理间隔：UI 按分钟显示，内部存秒 -->
        <el-form-item :label="$t('settings.general.cleanup_interval')">
          <el-input-number
            v-model="cleanupIntervalMinutes"
            class="plain-input-number"
            :min="1"
            :max="1440"
            :step="1"
          />
          <span class="config-unit">{{ $t("settings.general.unit_minutes") }} ({{ $t("settings.general.cleanup_interval_hint") }})</span>
        </el-form-item>
        <!-- 写库优化开关 -->
        <el-form-item :label="$t('settings.general.write_dedup_enabled')">
          <el-switch v-model="systemConfig.storage.dedup_enabled" :disabled="!canUpdate" />
          <span class="config-unit">{{ $t("settings.general.write_dedup_hint") }}</span>
        </el-form-item>
        <el-form-item :label="$t('settings.general.sparse_write_enabled')">
          <el-switch v-model="sparseWriteEnabled" :disabled="!canUpdate" />
          <span class="config-unit">{{ $t("settings.general.sparse_write_hint") }}</span>
        </el-form-item>
        <el-form-item
          v-if="systemConfig.storage.dedup_enabled || sparseWriteEnabled"
          :label="$t('settings.general.dedup_heartbeat_interval')"
        >
          <el-input-number
            v-model="systemConfig.storage.dedup_heartbeat_interval"
            class="plain-input-number"
            :min="10"
            :max="86400"
            :step="10"
          />
          <span class="config-unit">{{ $t("settings.general.unit_seconds") }} ({{ $t("settings.general.dedup_heartbeat_hint") }})</span>
        </el-form-item>
      </el-form>
    </div>

    <!-- 可视化配置 -->
    <div class="config-group">
      <div class="config-group-title viz-group-header">
        <span>{{ $t("settings.menu.visualization") }}</span>
        <div v-if="canUpdate" class="viz-save-row">
          <div
            class="action-btn download"
            :class="{ loading: vizLoading }"
            @click="handleSaveVisualization"
          >
            <span v-if="vizLoading" class="btn-spinner"></span>
            {{ $t("settings.general.save_config") }}
          </div>
        </div>
      </div>
      <el-form
        label-width="140px"
        label-position="left"
        class="settings-form"
        v-loading="vizLoading"
      >
        <el-form-item :label="$t('settings.visualization.polling_interval')">
          <el-input-number
            v-model="draft.pollingInterval"
            class="plain-input-number"
            :min="1000"
            :max="30000"
            :step="500"
          />
          <span class="config-unit">
            {{ $t("settings.visualization.milliseconds") }}
          </span>
        </el-form-item>
        <el-form-item :label="$t('settings.visualization.auto_jump_preview')">
          <el-switch
            v-model="draft.autoJumpPreview"
          />
          <span class="config-unit">
            {{ $t("settings.visualization.auto_jump_preview_hint") }}
          </span>
        </el-form-item>
        <el-form-item :label="$t('settings.visualization.last_preview_url')">
          <el-input
            v-model="draft.lastPreviewUrl"
            placeholder="/scada/vant"
            class="plain-input"
          />
        </el-form-item>
        <el-form-item :label="$t('settings.visualization.alert_polling_enabled')">
          <el-switch
            v-model="draft.alertPollingEnabled"
          />
          <span class="config-unit">
            {{ $t("settings.visualization.alert_polling_enabled_hint") }}
          </span>
        </el-form-item>
        <el-form-item :label="$t('settings.visualization.write_value_priority')">
          <el-input-number
            v-model="draft.writeValuePriority"
            class="plain-input-number"
            :min="1"
            :max="16"
            :step="1"
          />
        </el-form-item>
        <el-form-item :label="$t('settings.visualization.enable_floating_ball')">
          <el-switch
            v-model="draft.enableFloatingBall"
          />
        </el-form-item>
        <el-form-item :label="$t('settings.visualization.auto_refresh_enabled')">
          <el-switch
            v-model="draft.autoRefreshEnabled"
          />
          <span class="config-unit">
            {{ $t("settings.visualization.auto_refresh_enabled_hint") }}
          </span>
        </el-form-item>
        <el-form-item
          v-if="draft.autoRefreshEnabled"
          :label="$t('settings.visualization.auto_refresh_interval_hours')"
        >
          <el-input-number
            v-model="draft.autoRefreshIntervalHours"
            class="plain-input-number"
            :min="1"
            :max="168"
            :step="1"
          />
          <span class="config-unit">
            {{ $t("settings.visualization.unit_hours") }}
          </span>
        </el-form-item>
      </el-form>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useUserStore } from '@/stores/users'
import { useVisualizationConfig } from '../composables/useVisualizationConfig'

const userStore = useUserStore()
const canUpdate = computed(() => userStore.hasPermission('settings', 'update'))

/** 日志配置数据结构 */
interface LoggingConfig {
  level: string;
  max_bytes: number;
  backup_count: number;
}

/** 存储配置数据结构 */
interface StorageConfig {
  retention_days: number;
  cleanup_interval: number;
  flush_interval: number;
  dedup_enabled: boolean;
  dedup_heartbeat_interval: number;
  write_full_snapshot: boolean;
}

/** 通用系统配置数据结构 */
interface SystemConfig {
  logging: LoggingConfig;
  storage: StorageConfig;
}

/** 数字输入框字段元数据 */
interface NumberField<TKey extends string> {
  /** 对应配置对象中的字段名 */
  key: TKey;
  /** i18n 标签键名 */
  labelKey: string;
  /** 最小值 */
  min: number;
  /** 最大值 */
  max: number;
  /** 步长 */
  step: number;
  /** 单位 i18n 键名，可选 */
  unitKey?: string;
  /** 提示文案 i18n 键名，可选 */
  hintKey?: string;
}

const props = defineProps<{
  /** 通用系统配置对象 */
  systemConfig: SystemConfig;
  /** 配置加载/保存状态 */
  configLoading: boolean;
}>();

/**
 * UI 用正向开关表达“稀疏写入”；
 * 后端字段保持 write_full_snapshot，二者语义相反。
 */
const sparseWriteEnabled = computed({
  get: () => props.systemConfig.storage.write_full_snapshot === false,
  set: (enabled: boolean) => {
    props.systemConfig.storage.write_full_snapshot = !enabled
  }
});

/**
 * 清理间隔：UI 按分钟显示，后端实际存储秒。
 * 双向 computed 自动完成 秒 ↔ 分钟 的转换，保存下发仍是秒。
 */
const cleanupIntervalMinutes = computed({
  get: () => Math.round(props.systemConfig.storage.cleanup_interval / 60),
  set: (minutes: number) => {
    props.systemConfig.storage.cleanup_interval = Math.max(1, minutes) * 60
  }
});

const emit = defineEmits<{
  /** 保存配置事件 */
  (e: "save"): void;
}>();

/** 可视化配置 composable（独立保存） */
const { draft, configLoading: vizLoading, handleSaveVisualization, loadVisualizationConfig } =
  useVisualizationConfig();

onMounted(() => {
  loadVisualizationConfig();
});

/** 可选日志级别列表 */
const logLevels = ["DEBUG", "INFO", "WARNING", "ERROR"] as const;

/** 日志配置中的数字输入项 */
const logNumberFields: NumberField<keyof LoggingConfig>[] = [
  {
    key: "max_bytes",
    labelKey: "settings.general.log_max_size",
    min: 1,
    max: 100,
    step: 1,
    unitKey: "settings.general.unit_mb",
  },
  {
    key: "backup_count",
    labelKey: "settings.general.log_backup_count",
    min: 1,
    max: 20,
    step: 1,
  },
];

/** 存储配置中的数字输入项 */
const storageFields: NumberField<keyof StorageConfig>[] = [
  {
    key: "retention_days",
    labelKey: "settings.general.data_retention",
    min: 0,
    max: 365,
    step: 1,
    unitKey: "settings.general.unit_days",
    hintKey: "settings.general.data_retention_hint",
  },
  {
    key: "flush_interval",
    labelKey: "settings.general.flush_interval",
    min: 1,
    max: 60,
    step: 1,
    unitKey: "settings.general.unit_seconds",
    hintKey: "settings.general.flush_interval_hint",
  },
];
</script>

<style scoped>
.settings-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 20px;
}

.settings-header h3 {
  margin: 0;
  font-size: 18px;
  color: var(--text-primary);
}

.settings-header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.config-group {
  margin-bottom: 30px;
}

.config-group:last-child {
  margin-bottom: 0;
}

.config-group-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 16px;
  padding-bottom: 8px;
  border-bottom: 2px solid #e4e7ed;
}

.config-hint-inline {
  margin-left: 12px;
  font-size: 12px;
  color: #909399;
}

.config-unit {
  margin-left: 8px;
  color: var(--text-secondary);
  font-size: 14px;
}

.save-hint {
  margin-left: 12px;
}

.settings-form {
  max-width: 600px;
}

/* 存储配置组：刷盘间隔等提示文案较长，放宽表单宽度并强制同行显示，避免换行 */
.storage-form {
  max-width: 920px;
}

.storage-form :deep(.el-form-item__content) {
  flex-wrap: nowrap;
}

.storage-form .config-unit {
  white-space: nowrap;
}

.settings-form :deep(.el-loading-mask) {
  background-color: transparent !important;
}

:deep(.el-input-number.plain-input-number) {
  width: 180px;
}

:deep(.el-input-number.plain-input-number .el-input__wrapper) {
  box-shadow: none !important;
  border: none !important;
  border-bottom: 1px solid var(--border-base, #dcdfe6) !important;
  border-radius: 0 !important;
  background: transparent !important;
  padding: 0 8px;
}

:deep(.el-input-number.plain-input-number .el-input__wrapper.is-focus) {
  border-bottom-color: var(--color-primary, #409eff) !important;
}

:deep(.el-input-number.plain-input-number .el-input__inner) {
  background: transparent !important;
  color: var(--text-primary);
  height: 32px;
  line-height: 32px;
  text-align: center;
}

:deep(.el-input-number.plain-input-number .el-input-number__decrease),
:deep(.el-input-number.plain-input-number .el-input-number__increase) {
  border: none;
  background: transparent;
  color: var(--text-secondary);
  font-size: 18px;
  width: 28px;
  height: auto;
}

:deep(.el-input-number.plain-input-number .el-input-number__decrease:hover),
:deep(.el-input-number.plain-input-number .el-input-number__increase:hover) {
  color: var(--color-primary);
}

:deep(.el-input-number.plain-input-number .el-input-number__decrease:focus-visible),
:deep(.el-input-number.plain-input-number .el-input-number__increase:focus-visible),
:deep(.el-input-number.plain-input-number .el-input-number__decrease:active),
:deep(.el-input-number.plain-input-number .el-input-number__increase:active) {
  outline: none;
  box-shadow: none;
}

.settings-header-actions :deep(.el-form-item__label) {
  padding-right: 0;
}

@media (min-width: 1025px) and (max-width: 1366px) {
  .settings-header h3 {
    font-size: 16px;
  }

  .settings-form {
    max-width: 100%;
  }

  :deep(.el-form-item) {
    margin-bottom: 16px;
  }

  :deep(.el-form-item__label) {
    font-size: 13px;
  }
}

.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 80px;
  height: 32px;
  padding: 0 15px;
  font-size: 14px;
  line-height: 1;
  color: var(--text-primary);
  background: var(--bg-color);
  border: 1px solid var(--border-base);
  border-radius: 4px;
  cursor: pointer;
  user-select: none;
}

.action-btn:hover,
.action-btn:active {
  color: var(--text-primary);
  background: var(--bg-color);
  border-color: var(--border-base);
}

.action-btn.download {
  color: #fff;
  background: rgba(102, 102, 255, 1);
  border-color: rgba(102, 102, 255, 1);
}

.action-btn.download:hover,
.action-btn.download:active {
  color: #fff;
  background: rgba(102, 102, 255, 1);
  border-color: rgba(102, 102, 255, 1);
}

.action-btn.loading {
  cursor: not-allowed;
  opacity: 0.6;
}

.btn-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

.viz-group-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.viz-save-row {
  margin-top: 0;
}

:deep(.el-input.plain-input) {
  max-width: 320px;
}

:deep(.el-input.plain-input .el-input__wrapper) {
  box-shadow: none !important;
  border: 1px solid var(--border-base, #dcdfe6) !important;
  border-radius: 4px !important;
  background: var(--bg-card, #fff) !important;
}

:deep(.el-input.plain-input .el-input__wrapper.is-focus) {
  border-color: var(--color-primary, #409eff) !important;
}
</style>


