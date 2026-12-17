<template>
  <div class="config-section">
    <div class="section-title">{{ t('componentConfig.buttonConfig') }}</div>

    <!-- 数据项：写入值固定为数字类型 -->
    <div class="subsection-title">{{ t('componentConfig.dataSection') }}</div>
    <div class="form-group">
      <label>{{ t('componentConfig.writeValue') }}</label>
      <input
        type="number"
        :value="config.writeValue"
        @change="updateConfig('writeValue', +($event.target as HTMLInputElement).value)"
      />
    </div>

    <div class="subsection-title">{{ t('componentConfig.styleSection') }}</div>
    <div class="form-group">
      <label>{{ t('componentConfig.buttonText') }}</label>
      <input
        type="text"
        :value="config.text"
        @input="updateConfig('text', ($event.target as HTMLInputElement).value)"
      />
    </div>
    <div class="form-row">
      <div class="form-group">
        <label>{{ t('componentConfig.fontSize') }}</label>
        <input
          type="number"
          :value="config.fontSize ?? 14"
          @input="updateConfig('fontSize', +($event.target as HTMLInputElement).value)"
        />
      </div>
      <div class="form-group">
        <label>{{ t('componentConfig.fontColor') }}</label>
        <el-color-picker
          :model-value="config.fontColor"
          show-alpha
          @change="updateConfig('fontColor', $event as string)"
        />
      </div>
    </div>
    <div class="form-group">
      <label>{{ t('componentConfig.buttonColor') }}</label>
      <el-color-picker
        :model-value="config.backgroundColor"
        show-alpha
        @change="updateConfig('backgroundColor', $event as string)"
      />
    </div>
    <div class="form-row">
      <div class="form-group">
        <label>{{ t('componentConfig.borderWidth') }}</label>
        <input
          type="number"
          min="0"
          :value="config.borderWidth ?? 0"
          @input="updateConfig('borderWidth', +($event.target as HTMLInputElement).value)"
        />
      </div>
      <div class="form-group">
        <label>{{ t('componentConfig.borderColor') }}</label>
        <el-color-picker
          :model-value="config.borderColor"
          show-alpha
          @change="updateConfig('borderColor', $event as string)"
        />
      </div>
    </div>

    <!-- 发送中状态配色 -->
    <div class="subsection-title">{{ t('componentConfig.sendingSection') }}</div>
    <div class="form-row">
      <div class="form-group">
        <label>{{ t('componentConfig.sendingBackgroundColor') }}</label>
        <el-color-picker
          :model-value="config.sendingBackgroundColor"
          show-alpha
          @change="updateConfig('sendingBackgroundColor', $event as string)"
        />
      </div>
      <div class="form-group">
        <label>{{ t('componentConfig.sendingFontColor') }}</label>
        <el-color-picker
          :model-value="config.sendingFontColor"
          show-alpha
          @change="updateConfig('sendingFontColor', $event as string)"
        />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { useI18n } from 'vue-i18n'
import { useScadaConfig } from '../../../../hooks/useScadaEditor'
import type { ScadaComponent } from '../../../../types'

const { t } = useI18n()

const props = defineProps<{
  component: ScadaComponent
}>()

// 获取按钮组件配置及更新方法
const { config, updateConfig } = useScadaConfig(
  props.component as ScadaComponent<'button'>,
)
</script>

<style scoped>
.config-section {
  margin-bottom: 16px;
  padding-bottom: 16px;
  border-bottom: 1px solid var(--border-light);
}

.config-section:last-child {
  border-bottom: none;
}

.section-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-secondary);
  text-transform: uppercase;
  margin-bottom: 10px;
}

.subsection-title {
  font-size: 12px;
  font-weight: 500;
  color: var(--text-secondary);
  margin: 12px 0 8px;
  padding-bottom: 4px;
  border-bottom: 1px dashed var(--border-light);
}

.form-group {
  margin-bottom: 10px;
}

.form-group label {
  display: block;
  font-size: 12px;
  color: var(--text-primary);
  margin-bottom: 4px;
}

.form-group input {
  width: 100%;
  padding: 6px 8px;
  border: 1px solid rgba(34, 211, 238, 0.2);
  border-radius: 6px;
  font-size: 13px;
  background-color: var(--scada-bg-elevated);
  color: var(--text-primary);
}

.form-group input::placeholder {
  color: var(--text-placeholder);
}

.form-group input:focus {
  outline: none;
  border-color: var(--color-primary);
}

.form-group :deep(.el-color-picker__trigger) {
  width: 100%;
}

.form-row {
  display: flex;
  gap: 8px;
}

.form-row .form-group {
  flex: 1;
}
</style>
