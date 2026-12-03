<template>
  <el-dialog
    v-model="dialogVisible"
    :title="t('devices.writePointValue')"
    width="min(520px, 92vw)"
    :close-on-click-modal="false"
    align-center
    class="x-dialog write-value-dialog"
  >
    <!-- 科技感装饰线 -->
    <div class="deco-line" />
    
    <!-- 核心展示区：当前值高亮面板 -->
    <div class="cyber-panel">
      <div class="cyber-panel-label">
        <span class="dot" />
        {{ t('devices.currentValue') }}
      </div>
      <div class="cyber-panel-value">
        <span class="value-text">
          {{ currentValueDisplay }}
          <span v-if="form.unit && form.pointType === 'analog'" class="value-unit">{{ form.unit }}</span>
        </span>
        <div class="scan-line" />
      </div>
    </div>

    <!-- 设备/点位信息卡片区 -->
    <div class="info-grid">
      <div class="info-cell">
        <div class="info-cell-label">{{ t('devices.device') }}</div>
        <div class="info-cell-value">{{ deviceName }}</div>
      </div>
      <div class="info-cell">
        <div class="info-cell-label">{{ t('devices.point') }}</div>
        <div class="info-cell-value">{{ form.pointName }}</div>
      </div>
    </div>

    <!-- 写值输入区：值输入与优先级并列 (各占一半) -->
    <div class="write-form write-row">
      <!-- 左列：目标值 -->
      <div class="write-col">
        <div class="target-label">
          <span class="dot-pulse" />
          {{ t('devices.targetValue') }}
        </div>

        <!-- 状态量：el-select（state_text 下拉） -->
        <template v-if="form.pointType === 'state'">
          <div class="input-glow-wrapper">
            <el-select
              v-model="form.stateValue"
              size="large"
              class="scada-select"
              style="width: 100%"
              popper-class="scada-select-dropdown"
            >
              <el-option
                v-for="opt in form.stateOptions"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
          </div>
        </template>

        <!-- 开关量：el-select（true/false 下拉） -->
        <template v-else-if="form.pointType === 'binary'">
          <div class="input-glow-wrapper">
            <el-select
              v-model="form.selectedBool"
              size="large"
              class="scada-select"
              style="width: 100%"
              popper-class="scada-select-dropdown"
            >
              <el-option label="true" :value="true" />
              <el-option label="false" :value="false" />
            </el-select>
          </div>
        </template>

        <!-- 模拟量 / 其他全部：el-input -->
        <template v-else>
          <div class="input-glow-wrapper">
            <el-input
              v-model="form.value"
              :placeholder="t('devices.writePlaceholderEmpty')"
              clearable
              size="large"
            >
              <template v-if="form.unit" #append>
                <span class="input-unit">{{ form.unit }}</span>
              </template>
            </el-input>
          </div>
        </template>
      </div>

      <!-- 右列：BACnet 优先级 (仅 BACnet 协议显示，占一半宽度) -->
      <div v-if="form.pluginName === 'bacnet'" class="write-col">
        <div class="target-label">
          <span class="dot-pulse" />
          {{ t('devices.priority') }}
        </div>
        <div class="input-glow-wrapper">
          <el-select
            v-model="form.priority"
            clearable
            size="large"
            class="scada-select"
            popper-class="scada-select-dropdown"
            style="width: 100%"
          >
            <el-option
              v-for="n in priorityOptions"
              :key="n"
              :label="String(n)"
              :value="n"
            />
          </el-select>
        </div>
      </div>
    </div>

    <!-- 模拟量单位提示文字 (仅 analog 类型显示) -->
    <div v-if="form.pointType === 'analog' && form.unit" class="write-hint">
      {{ t('devices.writeHint') }}
    </div>

    <!-- 底部按钮区：使用 div.action-btn 统一项目弹框按钮风格 -->
    <template #footer>
      <div class="dialog-footer">
        <div
          class="action-btn"
          @click="dialogVisible = false"
        >
          {{ t('common.cancel') }}
        </div>
        <div
          class="action-btn btn-primary"
          :class="{ 'is-loading': writing, 'is-disabled': isSubmitDisabled || writing }"
          @click="!isSubmitDisabled && !writing && emit('submit')"
        >
          <span v-if="writing" class="btn-spinner" />
          <span>{{ t('devices.confirmWrite') }}</span>
        </div>
      </div>
    </template>
  </el-dialog>
</template>


<script setup lang="ts">
/**
 * WriteValueDialog — 点位写值弹窗
 *
 * 支持两种点位类型的写值交互：
 * - 数字量 (digital)  → el-switch 开关 (布尔值)
 * - 模拟量 (analog)  → el-input 输入框 (数值/字符串)
 *
 * 父组件通过 v-model 控制弹框显隐，通过 form 传入当前点位信息，
 * 通过 @submit 事件触发写值提交。
 */
import { computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useDeviceStore } from '@/stores/devices'
import type { WriteFormData } from '../types'

/** 组件 Props */
const props = defineProps<{
  /** 弹框显隐 (v-model 双向绑定) */
  modelValue: boolean
  /** 写值表单数据 */
  form: WriteFormData
  /** 写值进行中状态 (控制确认按钮 loading) */
  writing: boolean
}>()

/** 组件 Emits */
const emit = defineEmits<{
  /** 更新 modelValue (v-model 双向绑定) */
  (e: 'update:modelValue', val: boolean): void
  /** 提交写值请求 */
  (e: 'submit'): void
}>()

const { t } = useI18n()
const deviceStore = useDeviceStore()

// ==================== 双向绑定 ====================

/** v-model 桥接：将 modelValue prop 映射为 dialogVisible 计算属性 */
const dialogVisible = computed({
  get: () => props.modelValue,
  set: (val: boolean) => emit('update:modelValue', val)
})

// ==================== 业务计算 ====================

/** 当前值展示：根据 pointType 翻译显示文本 */
const currentValueDisplay = computed(() => {
  const f = props.form
  const raw = f.currentValue
  if (raw === undefined || raw === null || raw === '') return '—'

  if (f.pointType === 'state') {
    // state 类型：用 stateOptions 把数字翻译回文本
    const num = Number(raw)
    if (!isNaN(num)) {
      const opt = f.stateOptions.find(o => o.value === num)
      if (opt) return opt.label
    }
    return raw
  }

  if (f.pointType === 'binary') {
    // binary 类型：直接显示 true/false
    if (raw === 'true' || raw === '1') return 'true'
    if (raw === 'false' || raw === '0') return 'false'
    return raw
  }

  // analog 或空：直接显示原始值 + 单位
  return raw
})

/** 当前设备名称 (优先显示设备名，降级显示 asset 标识) */
const deviceName = computed(() => {
  return deviceStore.getDeviceByAsset(props.form.deviceAsset)?.name || props.form.deviceAsset
})

/** BACnet 优先级下拉选项 1-16 */
const priorityOptions = computed(() => Array.from({ length: 16 }, (_, i) => i + 1))

/**
 * 提交按钮禁用条件：
 * - binary 类型需选中 true/false
 * - state 类型需选中枚举值
 * - analog 类型需输入值非空
 */
const isSubmitDisabled = computed(() => {
  if (props.form.pointType === 'binary') return props.form.selectedBool === null
  if (props.form.pointType === 'state') return props.form.stateValue === null || props.form.stateValue === undefined
  // analog 或空
  return !props.form.value?.trim?.()
})

watch(() => props.form, (newForm) => {
  console.log('isDigital', newForm)
}, {deep: true})
</script>

<style>
/* 引入 Devices 模块通用弹框样式 (unscoped: 弹框内容 teleport 到 body) */
@import './DialogCommon.css';

/* ========== 酷炫写值弹框全局样式 ========== */
.write-value-dialog {
  background: linear-gradient(145deg, var(--bg-modal) 0%, rgba(10, 15, 30, 0.98) 100%) !important;
  border: 1px solid rgba(102, 102, 255, 0.3) !important;
  box-shadow:
    0 0 0 1px rgba(102, 102, 255, 0.15),
    0 8px 32px rgba(0, 0, 0, 0.5),
    0 0 60px rgba(102, 102, 255, 0.15) !important;
}

.write-value-dialog .el-dialog__header {
  background: transparent !important;
  border-bottom: 1px solid rgba(102, 102, 255, 0.15);
  padding: 16px 20px !important;
}

.write-value-dialog .el-dialog__title {
  color: var(--text-primary) !important;
  font-size: 18px !important;
  font-weight: 700 !important;
  letter-spacing: 1px;
  background: linear-gradient(90deg, #6666ff 0%, #00d4ff 100%);
  -webkit-background-clip: text;
  background-clip: text;
  -webkit-text-fill-color: transparent;
}

.write-value-dialog .el-dialog__body {
  background: transparent !important;
  padding: 24px 20px !important;
  position: relative;
  overflow: hidden;
}

.write-value-dialog .el-dialog__footer {
  background: transparent !important;
  border-top: 1px solid rgba(102, 102, 255, 0.15);
  padding: 16px 20px !important;
}

/* ========== 浅色主题样式覆盖 ========== */
[data-theme='light'] .write-value-dialog {
  background: #ffffff !important;
  border: 1px solid #e0e0e0 !important;
  box-shadow:
    0 4px 20px rgba(0, 0, 0, 0.08),
    0 2px 8px rgba(0, 0, 0, 0.04) !important;
}

[data-theme='light'] .write-value-dialog .el-dialog__header {
  background: #ffffff !important;
  border-bottom: 1px solid #ebeef5;
}

[data-theme='light'] .write-value-dialog .el-dialog__title {
  color: #2c3e50 !important;
  background: none;
  -webkit-text-fill-color: #2c3e50;
}

[data-theme='light'] .write-value-dialog .el-dialog__body {
  background: #ffffff !important;
}

[data-theme='light'] .write-value-dialog .el-dialog__footer {
  background: #ffffff !important;
  border-top: 1px solid #ebeef5;
}

/* ========== 浅色主题 - 装饰线 ========== */
[data-theme='light'] .write-value-dialog .deco-line {
  background: linear-gradient(90deg, transparent 0%, #3498db 50%, transparent 100%) !important;
  opacity: 0.6 !important;
}

/* ========== 浅色主题 - 核心展示面板 ========== */
[data-theme='light'] .write-value-dialog .cyber-panel {
  background: linear-gradient(145deg, #f8fafc 0%, #ffffff 100%) !important;
  border: 1px solid #e8ecf1 !important;
  box-shadow: inset 0 0 16px rgba(52, 152, 219, 0.05) !important;
}

[data-theme='light'] .write-value-dialog .cyber-panel-label {
  color: #3498db !important;
}

[data-theme='light'] .write-value-dialog .cyber-panel-label .dot {
  background: #3498db !important;
  box-shadow: 0 0 6px rgba(52, 152, 219, 0.5) !important;
}

[data-theme='light'] .write-value-dialog .cyber-panel-value {
  background: #f5f7fa !important;
  border-left: 3px solid #3498db !important;
}

[data-theme='light'] .write-value-dialog .value-text {
  color: #2c3e50 !important;
  text-shadow: none !important;
}

[data-theme='light'] .write-value-dialog .value-unit {
  color: #7f8c8d !important;
}

[data-theme='light'] .write-value-dialog .scan-line {
  background: linear-gradient(90deg, transparent 0%, rgba(52, 152, 219, 0.6) 50%, transparent 100%) !important;
  opacity: 0.4 !important;
}

/* ========== 浅色主题 - 信息网格 ========== */
[data-theme='light'] .write-value-dialog .info-cell {
  background: #f8fafc !important;
  border: 1px solid #e8ecf1 !important;
}

[data-theme='light'] .write-value-dialog .info-cell:hover {
  border-color: #3498db !important;
  background: rgba(52, 152, 219, 0.05) !important;
}

[data-theme='light'] .write-value-dialog .info-cell-label {
  color: #95a5a6 !important;
}

[data-theme='light'] .write-value-dialog .info-cell-value {
  color: #2c3e50 !important;
}

/* ========== 浅色主题 - 写值输入区 ========== */
[data-theme='light'] .write-value-dialog .target-label {
  color: #2c3e50 !important;
}

[data-theme='light'] .write-value-dialog .dot-pulse {
  background: #3498db !important;
  box-shadow: 0 0 0 0 rgba(52, 152, 219, 0.5) !important;
}

[data-theme='light'] .write-value-dialog .input-glow-wrapper:focus-within {
  box-shadow: 0 0 0 2px rgba(52, 152, 219, 0.2) !important;
}

[data-theme='light'] .write-value-dialog .input-unit {
  color: #7f8c8d !important;
}

[data-theme='light'] .write-value-dialog .write-bool-control {
  background: #f8fafc !important;
  border: 1px solid #e8ecf1 !important;
}

[data-theme='light'] .write-value-dialog .write-hint {
  color: #95a5a6 !important;
}

/* ========== 浅色主题 - 底部按钮区 ========== */
[data-theme='light'] .write-value-dialog .action-btn {
  color: #606266 !important;
  background-color: #ffffff !important;
  border: 1px solid #dcdfe6 !important;
}

[data-theme='light'] .write-value-dialog .action-btn:hover {
  background-color: #f5f7fa !important;
  border-color: #c0c4cc !important;
}

[data-theme='light'] .write-value-dialog .action-btn.btn-primary {
  color: #fff !important;
  background: linear-gradient(135deg, #3498db 0%, #2980b9 100%) !important;
  border: none !important;
  box-shadow: 0 4px 12px rgba(52, 152, 219, 0.3) !important;
}

[data-theme='light'] .write-value-dialog .action-btn.btn-primary::before {
  background: linear-gradient(90deg, transparent, rgba(255, 255, 255, 0.4), transparent) !important;
}

[data-theme='light'] .write-value-dialog .action-btn.btn-primary:hover:not(.is-disabled) {
  box-shadow: 0 6px 16px rgba(52, 152, 219, 0.4) !important;
}

[data-theme='light'] .write-value-dialog .action-btn.btn-primary:active:not(.is-disabled) {
  box-shadow: 0 2px 8px rgba(52, 152, 219, 0.3) !important;
}

[data-theme='light'] .write-value-dialog .action-btn.is-disabled {
  opacity: 0.5 !important;
  filter: grayscale(0.3) !important;
}
</style>

<style scoped>
/* ========== 科技感装饰线 ========== */
.deco-line {
  position: absolute;
  top: 0;
  left: 0;
  right: 0;
  height: 2px;
  background: linear-gradient(
    90deg,
    transparent 0%,
    #6666ff 50%,
    transparent 100%
  );
  animation: decoGlow 3s ease-in-out infinite;
  z-index: 1;
}

@keyframes decoGlow {
  0%, 100% { opacity: 0.4; }
  50% { opacity: 1; }
}

/* ========== 核心展示面板 (Cyber Panel) ========== */
.cyber-panel {
  background: linear-gradient(145deg, rgba(102, 102, 255, 0.08) 0%, rgba(0, 212, 255, 0.05) 100%);
  border: 1px solid rgba(102, 102, 255, 0.25);
  border-radius: 8px;
  padding: 16px;
  margin-bottom: 20px;
  position: relative;
  overflow: hidden;
  box-shadow:
    inset 0 0 20px rgba(102, 102, 255, 0.08),
    0 0 30px rgba(102, 102, 255, 0.1);
}

.cyber-panel-label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
  font-weight: 600;
  color: #00d4ff;
  text-transform: uppercase;
  letter-spacing: 2px;
  margin-bottom: 12px;
}

.cyber-panel-label .dot {
  width: 8px;
  height: 8px;
  background: #00d4ff;
  border-radius: 50%;
  box-shadow: 0 0 8px #00d4ff;
  animation: pulse 2s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: 0.5; transform: scale(1.2); }
}

.cyber-panel-value {
  position: relative;
  padding: 12px 16px;
  background: rgba(0, 0, 0, 0.3);
  border-radius: 4px;
  border-left: 3px solid #6666ff;
  overflow: hidden;
}

.value-text {
  font-family: 'Courier New', 'Consolas', monospace;
  font-size: 32px;
  font-weight: 700;
  color: #ffffff;
  text-shadow: 0 0 10px rgba(102, 102, 255, 0.8);
  display: flex;
  align-items: baseline;
  gap: 6px;
}

.value-unit {
  font-size: 16px;
  color: #a3a6ad;
  font-weight: 400;
}

.scan-line {
  position: absolute;
  top: 0;
  left: 0;
  width: 100%;
  height: 2px;
  background: linear-gradient(
    90deg,
    transparent 0%,
    #6666ff 50%,
    transparent 100%
  );
  opacity: 0.6;
  animation: scanAnim 2s linear infinite;
}

@keyframes scanAnim {
  0% { top: 0; }
  100% { top: 100%; }
}

/* ========== 信息网格 (Info Grid) ========== */
.info-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
  margin-bottom: 24px;
}

.info-cell {
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 6px;
  padding: 10px 12px;
  transition: all 0.3s ease;
}

.info-cell:hover {
  border-color: rgba(102, 102, 255, 0.4);
  background: rgba(102, 102, 255, 0.05);
}

.info-cell-label {
  font-size: 11px;
  color: var(--text-tertiary);
  margin-bottom: 4px;
  text-transform: uppercase;
  letter-spacing: 1px;
}

.info-cell-value {
  font-size: 14px;
  color: var(--text-primary);
  font-weight: 500;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* ========== 写值输入区 ========== */
.write-form {
  padding: 0;
}

/* 并列布局：值输入 + 优先级选择 */
.write-form.write-row {
  display: flex;
  gap: 16px;
  align-items: flex-start;
}

.write-col {
  flex: 1;
  min-width: 0;
}

.write-col :deep(.scada-select .el-select__wrapper) {
  min-height: 41px;
  padding: 5px 11px;
  font-size: 14px;
}

/* 非 BACnet 时单列撑满 */
.write-form.write-row > .write-col:only-child {
  flex: 1 1 100%;
}

.target-label {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-regular);
  margin-bottom: 12px;
}

.dot-pulse {
  width: 6px;
  height: 6px;
  background: #6666ff;
  border-radius: 50%;
  box-shadow: 0 0 0 0 rgba(102, 102, 255, 0.7);
  animation: dotPulse 2s infinite;
}

@keyframes dotPulse {
  0% { box-shadow: 0 0 0 0 rgba(102, 102, 255, 0.7); }
  70% { box-shadow: 0 0 0 8px rgba(102, 102, 255, 0); }
  100% { box-shadow: 0 0 0 0 rgba(102, 102, 255, 0); }
}

.input-glow-wrapper {
  position: relative;
  transition: all 0.3s ease;
}

.input-glow-wrapper:focus-within {
  box-shadow: 0 0 0 2px rgba(102, 102, 255, 0.3), 0 0 20px rgba(102, 102, 255, 0.15);
  border-radius: 4px;
}

.input-unit {
  font-size: 14px;
  color: var(--text-secondary);
}

.write-bool-control {
  display: flex;
  align-items: center;
  padding: 12px 16px;
  background: rgba(255, 255, 255, 0.03);
  border: 1px solid rgba(255, 255, 255, 0.08);
  border-radius: 6px;
}

/* 单位提示文字 */
.write-hint {
  font-size: 12px;
  color: var(--text-tertiary);
  margin-top: 10px;
  line-height: 1.5;
}

/* ========== 底部按钮区 ========== */
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 12px;
}

.action-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 6px;
  min-width: 90px;
  height: 36px;
  padding: 0 18px;
  font-size: 14px;
  font-weight: 500;
  line-height: 1;
  border-radius: 6px;
  cursor: pointer;
  user-select: none;
  transition: all 0.3s ease;
  color: var(--text-regular);
  background-color: rgba(255, 255, 255, 0.05);
  border: 1px solid rgba(255, 255, 255, 0.15);
  backdrop-filter: blur(10px);
}

.action-btn:hover {
  background-color: rgba(255, 255, 255, 0.1);
  border-color: rgba(255, 255, 255, 0.25);
  transform: translateY(-1px);
}

/* 主色确认按钮 */
.action-btn.btn-primary {
  color: #fff;
  background: linear-gradient(135deg, #6666ff 0%, #00d4ff 100%);
  border: none;
  box-shadow: 0 4px 15px rgba(102, 102, 255, 0.4);
  position: relative;
  overflow: hidden;
}

.action-btn.btn-primary::before {
  content: '';
  position: absolute;
  top: 0;
  left: -100%;
  width: 100%;
  height: 100%;
  background: linear-gradient(
    90deg,
    transparent,
    rgba(255, 255, 255, 0.3),
    transparent
  );
  transition: left 0.5s ease;
}

.action-btn.btn-primary:hover:not(.is-disabled)::before {
  left: 100%;
}

.action-btn.btn-primary:hover:not(.is-disabled) {
  transform: translateY(-1px);
  box-shadow: 0 6px 20px rgba(102, 102, 255, 0.5);
}

.action-btn.btn-primary:active:not(.is-disabled) {
  transform: translateY(0);
  box-shadow: 0 2px 10px rgba(102, 102, 255, 0.4);
}

/* 禁用 / 加载状态 */
.action-btn.is-disabled {
  cursor: not-allowed;
  opacity: 0.5;
  filter: grayscale(0.5);
}

.action-btn.is-disabled:hover {
  transform: none;
}

.action-btn.is-loading {
  cursor: not-allowed;
}

.btn-spinner {
  width: 14px;
  height: 14px;
  border: 2px solid currentColor;
  border-right-color: transparent;
  border-radius: 50%;
  animation: spin 0.8s linear infinite;
}

@keyframes spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}
</style>
