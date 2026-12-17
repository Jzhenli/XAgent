<template>
  <div class="button-container">
    <button
      class="scada-button"
      :class="{ sending }"
      :disabled="writing"
      :style="buttonStyle"
      @click="handleClick"
    >
      {{ displayText }}
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import type { ScadaComponent, ButtonComponentConfig } from '@/types/scada'
import { useScadaBinding } from '@/views/ScadaEditor/hooks'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/users'

const { t } = useI18n()
const userStore = useUserStore()

const props = defineProps<{
  component: ScadaComponent
  editing?: boolean
}>()

const buttonConfig = computed(() => props.component.config as ButtonComponentConfig)
const binding = computed(() => props.component.binding)
const fallbackValue = computed(() => props.component.config.value)

const { currentValue, writeValue } = useScadaBinding(
  binding,
  {},
  fallbackValue,
)

/** 请求进行中（async writeValue 生命周期） */
const writing = ref(false)
/** 发送中视觉态（固定 1s，独立于请求） */
const sending = ref(false)
let sendingTimer: ReturnType<typeof setTimeout> | null = null

// 按钮显示文字，直接使用配置值，默认回退为 "Button"
const displayText = computed(() => buttonConfig.value?.text || 'Button')

// 根据配置生成按钮内联样式
const buttonStyle = computed(() => {
  const config = buttonConfig.value
  const borderWidth = config.borderWidth ?? 0
  const normalBg = config.backgroundColor ?? '#409eff'
  const normalFg = config.fontColor ?? '#ffffff'
  // sending 态使用专属配色，未配置时 fallback 到默认
  const bgColor = sending.value
    ? (config.sendingBackgroundColor ?? normalBg)
    : normalBg
  const fontColor = sending.value
    ? (config.sendingFontColor ?? '#1a1a1a')
    : normalFg
  const borderColor = config.borderColor ?? normalBg
  return {
    color: fontColor,
    fontSize: `${config.fontSize ?? 14}px`,
    backgroundColor: bgColor,
    border: borderWidth > 0
      ? `${borderWidth}px ${config.borderStyle ?? 'solid'} ${borderColor}`
      : 'none',
  }
})

// 点击按钮时直接写入配置值
const handleClick = async () => {
  if (props.editing) return
  // 双守卫：请求进行中 OR 视觉态发送中，均忽略点击
  if (writing.value || sending.value) return
  if (!userStore.hasPermission('control', 'update')) {
    ElMessage.warning(t('common.noPermission'))
    return
  }

  // 必须存在绑定目标才能写入
  const target = binding.value || buttonConfig.value?.writePoint || null
  if (!target) {
    ElMessage.error(t('scadaBinding.noBoundPoint'))
    return
  }

  writing.value = true
  // 启动 1s 发送中视觉态（固定时长，独立于请求生命周期）
  sending.value = true
  sendingTimer = setTimeout(() => {
    sending.value = false
    sendingTimer = null
  }, 1000)

  try {
    const result = await writeValue(buttonConfig.value?.writeValue)
    if (result.success) {
      //ElMessage.success(t('scadaComponents.commandSent'))
    } else {
      ElMessage.error(result.message)
    }
  } catch (e: unknown) {
    const detail = (e as any)?.response?.data?.detail || (e instanceof Error ? e.message : t('scadaComponents.operationFailed'))
    ElMessage.error(detail)
  } finally {
    writing.value = false
  }
}

onUnmounted(() => {
  if (sendingTimer) clearTimeout(sendingTimer)
})
</script>

<style scoped>
.button-container {
  width: 100%;
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 4px;
}

.scada-button {
  width: 100%;
  height: 100%;
  border-radius: 4px;
  cursor: pointer;
  transition: opacity 0.2s;
  display: flex;
  align-items: center;
  justify-content: center;
}

.scada-button:hover {
  opacity: 0.9;
}

.scada-button:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.scada-button.sending {
  /* 背景/文字颜色变化由 inline style 驱动，无额外 opacity 覆盖 */
}
</style>
