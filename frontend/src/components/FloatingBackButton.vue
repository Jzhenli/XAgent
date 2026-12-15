<template>
  <div
    class="floating-back-btn"
    :class="[
      `fbb--${position}`,
      { 'fbb--disabled': disabled },
    ]"
    :style="styleObj"
    role="button"
    tabindex="0"
    :aria-label="ariaLabel"
    @click="handleClick"
    @keydown.enter.prevent="handleClick"
    @keydown.space.prevent="handleClick"
  >
    <el-icon :size="iconSize"><ArrowLeft /></el-icon>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { ArrowLeft } from '@element-plus/icons-vue'

type Position = 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right'

const props = withDefaults(defineProps<{
  /** 按钮位置 */
  position?: Position
  /** 距边缘偏移量 */
  offset?: number
  /** 按钮 z-index */
  zIndex?: number
  /** 按钮尺寸（方形） */
  size?: number
  /** 内部图标尺寸 */
  iconSize?: number
  /** 是否禁用 */
  disabled?: boolean
  /** 无障碍标签 */
  ariaLabel?: string
}>(), {
  position: 'top-left',
  offset: 4,
  zIndex: 100,
  size: 68,
  iconSize: 48,
  disabled: false,
  ariaLabel: 'Back',
})

const emit = defineEmits<{
  (e: 'click'): void
}>()

const styleObj = computed(() => {
  const s: Record<string, string> = {
    width: `${props.size}px`,
    height: `${props.size}px`,
    zIndex: String(props.zIndex),
  }
  const o = `${props.offset}px`
  switch (props.position) {
    case 'top-left':     s.top = o; s.left = o; break
    case 'top-right':    s.top = o; s.right = o; break
    case 'bottom-left':  s.bottom = o; s.left = o; break
    case 'bottom-right': s.bottom = o; s.right = o; break
  }
  return s
})

function handleClick() {
  if (props.disabled) return
  emit('click')
}
</script>

<!-- 非 scoped：全局唯一前缀 fbb-，避免与业务页面样式冲突 -->
<style>
.floating-back-btn {
  /* ===== 触摸优化（移动端点击友好） ===== */
  touch-action: manipulation;
  -webkit-tap-highlight-color: transparent;
  user-select: none;
  -webkit-user-select: none;

  /* ===== 布局 & 外观 ===== */
  position: absolute;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 8px;
  background: rgba(255, 255, 255, 0.12);
  backdrop-filter: blur(8px);
  -webkit-backdrop-filter: blur(8px);
  color: #fff;
  cursor: pointer;

  /* compositor 友好：仅 transform + opacity，不触发重排 */
  transition:
    background 0.2s ease,
    transform 0.12s ease,
    opacity 0.15s ease;

  /* 扩大触摸热区：向外扩 10px，Apple HIG 建议最小触摸目标 76×76 */
  outline: none;
}

/* 伪元素：透明热区层，视觉不变但扩大点击面积 */
.floating-back-btn::before {
  content: '';
  position: absolute;
  inset: -10px;  /* 向外扩 10px → 实际热区 80×80 */
  border-radius: 12px;
  background: transparent;
  pointer-events: auto;
}

/* ===== 交互态 ===== */
.floating-back-btn:hover {
  background: rgba(255, 255, 255, 0.22);
}

/* 触摸态：即时视觉反馈，抵消 300ms 点击延迟的感知 */
.floating-back-btn:active {
  background: rgba(255, 255, 255, 0.32);
  transform: scale(0.92);
}

/* 键盘焦点环（桌面可达性） */
.floating-back-btn:focus-visible {
  box-shadow: 0 0 0 2px rgba(64, 158, 255, 0.6);
}

/* ===== 禁用态 ===== */
.floating-back-btn--disabled {
  opacity: 0.45;
  cursor: not-allowed;
  pointer-events: none;
}
</style>
