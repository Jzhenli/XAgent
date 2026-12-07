<template>
  <div
    ref="canvasRef"
    class="scada-canvas"
    :class="{ 'is-editing': isEditing }"
    :style="canvasStyle"
    @mousedown="handleMouseDown"
    @mousemove="handleMouseMove"
    @mouseup="handleMouseUp"
    @mouseleave="handleMouseLeave"
    @dblclick="handleDoubleClick"
    @contextmenu="handleContextMenu"
    @dragover="handleDragOver"
    @dragleave="handleDragLeave"
    @drop="handleDrop"
  >
    <div class="canvas-inner" :style="canvasInnerStyle">
      <div v-if="showGrid" class="grid-overlay" :style="gridStyle" />

      <div v-if="guideLines.length > 0" class="guide-lines">
        <div
          v-for="(line, idx) in guideLines"
          :key="idx"
          class="guide-line"
          :class="{ 'guide-x': line.type === 'x', 'guide-y': line.type === 'y' }"
          :style="getGuideLineStyle(line)"
        />
      </div>

      <div
        v-if="boxSelectState.active"
        class="box-select"
        :style="boxSelectStyle"
      />

      <div
        v-if="groupBBox"
        class="group-bounding-box"
        :style="groupBBox"
      >
        <span class="group-label">{{ $t('scada.groupTag') }}</span>
      </div>

      <div class="components-layer">
        <div
          v-for="comp in currentPanel?.components"
          :key="comp.id"
          class="component-wrapper"
          :class="{
            'component-selected': isSelected(comp.id),
            'component-locked': comp.locked,
            'component-hidden': !comp.visible
          }"
          :style="getComponentStyle(comp)"
          :data-component-id="comp.id"
        >
          <component
            :is="getComponent(comp.type)"
            :component="comp"
            :editing="isEditing"
            @select="$emit('select', comp.id)"
          />

          <div
            v-if="isSelected(comp.id) && isEditing && !comp.locked"
            class="selection-border"
          >
            <div
            v-for="handle in resizeHandles"
            :key="handle"
            class="resize-handle"
            :class="handle"
            @mousedown.stop="startResize(handle, comp.id, $event)"
          />
          </div>
        </div>
      </div>
    </div>

    <Teleport to="body">
      <div
        v-if="contextMenu.visible"
        class="scada-context-menu"
        :style="{ left: contextMenu.position.x + 'px', top: contextMenu.position.y + 'px' }"
        @pointerdown.stop
        @click.stop
        @contextmenu.prevent
      >
        <template v-if="contextMenu.type === 'node'">
          <div class="context-menu-item" @click="handleContextAction('copy')">
            <span>{{ $t('scada.copy') }}</span>
          </div>
          <div class="context-menu-item" @click="handleContextAction('delete')">
            <span>{{ $t('scada.delete') }}</span>
          </div>
          <div
            v-if="targetComponent?.locked"
            class="context-menu-item"
            @click="handleContextAction('unlock')"
          >
            <span>{{ $t('scada.contextMenu.unlock') }}</span>
          </div>
          <div
            v-else
            class="context-menu-item"
            @click="handleContextAction('lock')"
          >
            <span>{{ $t('scada.contextMenu.lock') }}</span>
          </div>
          <div v-if="canGroup || hasSelectedGroup" class="context-menu-divider" />
          <div
            v-if="canGroup"
            class="context-menu-item"
            @click="handleContextAction('group')"
          >
            <span>{{ $t('scada.contextMenu.group') }}</span>
            <span class="context-menu-shortcut">Ctrl+G</span>
          </div>
          <div
            v-if="hasSelectedGroup"
            class="context-menu-item"
            @click="handleContextAction('ungroup')"
          >
            <span>{{ $t('scada.contextMenu.ungroup') }}</span>
            <span class="context-menu-shortcut">Ctrl+Shift+G</span>
          </div>
          <div class="context-menu-divider" />
          <div class="context-menu-item" @click="handleContextAction('bringForward')">
            <span>{{ $t('scada.contextMenu.bringForward') }}</span>
          </div>
          <div class="context-menu-item" @click="handleContextAction('sendBackward')">
            <span>{{ $t('scada.contextMenu.sendBackward') }}</span>
          </div>
          <div class="context-menu-item" @click="handleContextAction('bringToFront')">
            <span>{{ $t('scada.contextMenu.bringToFront') }}</span>
          </div>
          <div class="context-menu-item" @click="handleContextAction('sendToBack')">
            <span>{{ $t('scada.contextMenu.sendToBack') }}</span>
          </div>
        </template>
        <template v-else>
          <div class="context-menu-item" @click="handleContextAction('paste')">
            <span>{{ $t('scada.paste') }}</span>
          </div>
          <div
            v-if="selectedComponentIds.length > 0"
            class="context-menu-item"
            @click="handleContextAction('delete')"
          >
            <span>{{ $t('scada.delete') }}</span>
          </div>
          <div
            v-if="canGroup"
            class="context-menu-item"
            @click="handleContextAction('group')"
          >
            <span>{{ $t('scada.contextMenu.group') }}</span>
            <span class="context-menu-shortcut">Ctrl+G</span>
          </div>
          <div
            v-if="hasSelectedGroup"
            class="context-menu-item"
            @click="handleContextAction('ungroup')"
          >
            <span>{{ $t('scada.contextMenu.ungroup') }}</span>
            <span class="context-menu-shortcut">Ctrl+Shift+G</span>
          </div>
        </template>
      </div>
    </Teleport>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, watch, nextTick } from 'vue'
import { useScadaCanvas } from '../hooks/useScadaCanvas'
import { getComponent } from '../registry'
import type { GuideLine, ResizeHandle } from '../types'

const resizeHandles: ResizeHandle[] = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w']

defineEmits<{
  (e: 'select', id: string): void
}>()

const {
  canvasRef,
  guideLines,
  boxSelectState,
  currentPanel,
  selectedComponentIds,
  canvasWidth,
  canvasHeight,
  gridSize,
  isEditing,
  zoom,
  showGrid,
  contextMenu,
  panState,
  spacePressed,
  handleMouseDown,
  handleMouseMove,
  handleMouseUp,
  handleMouseLeave,
  handleDoubleClick,
  handleContextMenu,
  closeContextMenu,
  handleContextAction,
  handleDragOver,
  handleDragLeave,
  handleDrop,
  startResize
} = useScadaCanvas()

// 右键菜单目标组件（用于判断锁定状态）
const targetComponent = computed(() => {
  if (!contextMenu.value.targetId || !currentPanel.value) return null
  return currentPanel.value.components.find(c => c.id === contextMenu.value.targetId) || null
})

// 判断选中组件是否有分组
const hasSelectedGroup = computed(() => {
  if (selectedComponentIds.value.length === 0) return false
  if (!currentPanel.value) return false
  return selectedComponentIds.value.some(id => {
    const comp = currentPanel.value?.components.find(c => c.id === id)
    return !!comp?.groupId
  })
})

// 判断是否可创建分组（至少选中2个，且不全在同一组中）
const canGroup = computed(() => {
  if (selectedComponentIds.value.length < 2) return false
  if (!currentPanel.value) return false
  // 检查选中的组件是否已经全部在同一个组
  const groupIds = new Set<string>()
  selectedComponentIds.value.forEach(id => {
    const comp = currentPanel.value?.components.find(c => c.id === id)
    if (comp?.groupId) groupIds.add(comp.groupId)
  })
  // 如果全部已在同一组，不应显示 group 选项
  if (groupIds.size === 1 && selectedComponentIds.value.length > 1) {
    const allInSameGroup = selectedComponentIds.value.every(id => {
      const comp = currentPanel.value?.components.find(c => c.id === id)
      return comp?.groupId === Array.from(groupIds)[0]
    })
    if (allInSameGroup) return false
  }
  return true
})

// 点击菜单外部关闭右键菜单
const handleDocumentPointerDown = () => {
  if (contextMenu.value.visible) {
    closeContextMenu()
  }
}

onMounted(() => {
  document.addEventListener('pointerdown', handleDocumentPointerDown)
})

watch(
  () => currentPanel.value?.components,
  () => {
    const components = currentPanel.value?.components ?? []
    
    // 按类型分组统计 mount 耗时
    const typeStartTimes: Record<string, number> = {}
    components.forEach(c => {
      if (!typeStartTimes[c.type]) typeStartTimes[c.type] = performance.now()
    })
    
    console.time('ScadaCanvas_TOTAL_PATCH')
    nextTick(() => {
      console.timeEnd('ScadaCanvas_TOTAL_PATCH')
      
      // 按类型打印每个组的耗时（近似值）
      const typeCounts: Record<string, { count: number; time: number }> = {}
      components.forEach(c => {
        if (!typeCounts[c.type]) {
          typeCounts[c.type] = { count: 0, time: performance.now() - typeStartTimes[c.type] }
        }
        typeCounts[c.type].count++
      })
      
      console.table(
        Object.entries(typeCounts).map(([type, data]) => ({
          组件类型: type,
          数量: data.count,
          单组件平均耗时: (data.time / data.count).toFixed(2) + ' ms'
        }))
      )
    })
  },
  { deep: true, flush: 'pre' }
)

onUnmounted(() => {
  document.removeEventListener('pointerdown', handleDocumentPointerDown)
})

const isSelected = (id: string) => selectedComponentIds.value.includes(id)

/** 外层画布：硬放大尺寸，用作滚动区域 */
const canvasStyle = computed(() => ({
  width: `${canvasWidth.value * zoom.value}px`,
  height: `${canvasHeight.value * zoom.value}px`,
  backgroundColor: currentPanel.value?.backgroundColor || '#f0f2f5',
  backgroundImage: currentPanel.value?.backgroundImage ? `url(${currentPanel.value.backgroundImage})` : undefined,
  backgroundSize: 'cover',
  backgroundPosition: 'center',
  cursor: spacePressed.value
    ? (panState.value.active ? 'grabbing' : 'grab')
    : 'crosshair'
}))

/** 内层画布：保持逻辑尺寸 + transform scale，整体缩放所有内容 */
const canvasInnerStyle = computed(() => ({
  width: `${canvasWidth.value}px`,
  height: `${canvasHeight.value}px`,
  transform: `scale(${zoom.value})`,
  transformOrigin: 'top left'
}))

const gridStyle = computed(() => ({
  backgroundSize: `${gridSize.value}px ${gridSize.value}px`,
  backgroundImage: `linear-gradient(to right, rgba(34, 211, 238, 0.15) 1px, transparent 1px),
                    linear-gradient(to bottom, rgba(168, 85, 247, 0.15) 1px, transparent 1px)`
}))

const getGuideLineStyle = (line: GuideLine) => {
  if (line.type === 'x') {
    return { left: `${line.pos}px`, height: '100%', width: '1px' }
  }
  return { top: `${line.pos}px`, width: '100%', height: '1px' }
}

const boxSelectStyle = computed(() => {
  const start = boxSelectState.value.start
  const end = boxSelectState.value.end
  return {
    left: `${Math.min(start.x, end.x)}px`,
    top: `${Math.min(start.y, end.y)}px`,
    width: `${Math.abs(end.x - start.x)}px`,
    height: `${Math.abs(end.y - start.y)}px`
  }
})

/** 选中组件所属组的包围盒（用于显示组的整体范围） */
const groupBBox = computed(() => {
  if (!currentPanel.value || selectedComponentIds.value.length === 0) return null

  const panel = currentPanel.value
  const selectedComps = panel.components.filter(c =>
    selectedComponentIds.value.includes(c.id)
  )
  if (selectedComps.length === 0) return null

  // 检查是否有分组组件
  const hasGrouped = selectedComps.some(c => c.groupId)
  if (!hasGrouped) return null

  // 获取所有涉及的 groupId
  const groupIds = new Set<string>()
  selectedComps.forEach(c => {
    if (c.groupId) groupIds.add(c.groupId)
  })

  // 找到所有同组的组件
  const allGroupComps = panel.components.filter(c =>
    c.groupId && groupIds.has(c.groupId)
  )
  if (allGroupComps.length === 0) return null

  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity
  allGroupComps.forEach(comp => {
    minX = Math.min(minX, comp.x)
    maxX = Math.max(maxX, comp.x + comp.config.width)
    minY = Math.min(minY, comp.y)
    maxY = Math.max(maxY, comp.y + comp.config.height)
  })

  return {
    left: `${minX - 4}px`,
    top: `${minY - 4}px`,
    width: `${maxX - minX + 8}px`,
    height: `${maxY - minY + 8}px`
  }
})

const getComponentStyle = (comp: { x: number; y: number; config: { width: number; height: number } }) => ({
  left: `${comp.x}px`,
  top: `${comp.y}px`,
  width: `${comp.config.width}px`,
  height: `${comp.config.height}px`
})
</script>

<style scoped>
.scada-canvas {
  position: relative;
  overflow: hidden;
  cursor: crosshair;
  border-radius: 8px;
  border: 1px solid rgba(34, 211, 238, 0.15);
}

.canvas-inner {
  position: absolute;
  top: 0;
  left: 0;
}

.grid-overlay {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.guide-lines {
  position: absolute;
  inset: 0;
  pointer-events: none;
}

.guide-line {
  position: absolute;
  background: linear-gradient(90deg, transparent, var(--scada-cyan), transparent);
  z-index: 100;
  box-shadow: 0 0 8px rgba(34, 211, 238, 0.6);
}

.guide-line.guide-y {
  background: linear-gradient(180deg, transparent, var(--scada-cyan), transparent);
  box-shadow: 0 0 8px rgba(34, 211, 238, 0.6);
}

.box-select {
  position: absolute;
  border: 1.5px dashed var(--scada-cyan);
  background: linear-gradient(135deg, rgba(34, 211, 238, 0.1) 0%, rgba(168, 85, 247, 0.08) 100%);
  z-index: 200;
  pointer-events: none;
  box-shadow: 0 0 20px rgba(34, 211, 238, 0.3);
  border-radius: 4px;
}

.components-layer {
  position: absolute;
  inset: 0;
}

.component-wrapper {
  position: absolute;
  cursor: move;
  user-select: none;
  box-sizing: border-box;
  transition: transform 0.2s ease;
}

.component-wrapper.component-hidden {
  opacity: 0.3;
  filter: grayscale(0.5);
}

.component-wrapper.component-locked {
  cursor: not-allowed;
}

.selection-border {
  position: absolute;
  inset: -5px;
  border: 2px solid transparent;
  border-radius: 6px;
  pointer-events: none;
  background:
    linear-gradient(90deg, var(--scada-cyan) 0%, var(--scada-purple) 100%) border-box,
    transparent padding-box;
  -webkit-mask: linear-gradient(#fff 0 0) padding-box, linear-gradient(#fff 0 0);
  -webkit-mask-composite: xor;
  mask: linear-gradient(#fff 0 0) padding-box, linear-gradient(#fff 0 0);
  mask-composite: exclude;
  box-shadow: 0 0 20px var(--scada-cyan-glow), 0 0 40px var(--scada-purple-glow);
  animation: border-flow 3s ease infinite;
  background-size: 200% 200%;
}

@keyframes border-flow {
  0%, 100% { background-position: 0% 50%; }
  50% { background-position: 100% 50%; }
}

.resize-handle {
  position: absolute;
  width: 14px;
  height: 14px;
  background: var(--scada-cyan);
  border: 2px solid #ffffff;
  border-radius: 50%;
  cursor: pointer;
  pointer-events: auto;
  box-shadow: 0 0 6px var(--scada-cyan-glow), 0 0 12px rgba(34, 211, 238, 0.4);
  transition:
    transform 0.15s ease,
    box-shadow 0.15s ease,
    background 0.15s ease;
}

.resize-handle::before {
  content: '';
  position: absolute;
  inset: -6px;
  border-radius: 50%;
  pointer-events: none;
}

.resize-handle:hover {
  background: var(--scada-cyan-glow);
  border-color: #ffffff;
  box-shadow: 0 0 10px var(--scada-cyan-glow), 0 0 20px rgba(34, 211, 238, 0.6);
  z-index: 10;
}

.resize-handle.nw { top: -7px; left: -7px; cursor: nw-resize; }
.resize-handle.n { top: -8px; left: 50%; transform: translateX(-50%); cursor: n-resize; }
.resize-handle.ne { top: -7px; right: -7px; cursor: ne-resize; }
.resize-handle.e { top: 50%; right: -8px; transform: translateY(-50%); cursor: e-resize; }
.resize-handle.se { bottom: -7px; right: -7px; cursor: se-resize; }
.resize-handle.s { bottom: -8px; left: 50%; transform: translateX(-50%); cursor: s-resize; }
.resize-handle.sw { bottom: -7px; left: -7px; cursor: sw-resize; }
.resize-handle.w { top: 50%; left: -8px; transform: translateY(-50%); cursor: w-resize; }

.resize-handle.n:hover { transform: translateX(-50%) scale(1.25); }
.resize-handle.s:hover { transform: translateX(-50%) scale(1.25); }
.resize-handle.e:hover { transform: translateY(-50%) scale(1.25); }
.resize-handle.w:hover { transform: translateY(-50%) scale(1.25); }
.resize-handle.nw:hover,
.resize-handle.ne:hover,
.resize-handle.se:hover,
.resize-handle.sw:hover {
  transform: scale(1.25);
}

.scada-context-menu {
  position: fixed;
  z-index: 9999;
  min-width: 160px;
  padding: 6px 0;
  background: var(--scada-menu-bg);
  border: 1px solid var(--scada-menu-border);
  border-radius: 8px;
  box-shadow: 0 8px 32px var(--bg-mask), 0 0 16px var(--scada-cyan-glow);
  backdrop-filter: blur(12px);
  user-select: none;
}

.context-menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 16px;
  font-size: 13px;
  color: var(--text-primary);
  cursor: pointer;
  transition: background 0.15s ease, color 0.15s ease;
}

.context-menu-item:hover {
  background: var(--scada-bg-hover);
  color: var(--scada-cyan);
}

.context-menu-divider {
  height: 1px;
  margin: 4px 8px;
  background: linear-gradient(90deg, transparent, var(--scada-cyan), transparent);
  opacity: 0.3;
}

.context-menu-shortcut {
  margin-left: auto;
  font-size: 11px;
  color: var(--text-tertiary);
  opacity: 0.7;
}

.group-bounding-box {
  position: absolute;
  border: 2px dashed var(--scada-purple);
  border-radius: 8px;
  background: rgba(168, 85, 247, 0.05);
  pointer-events: none;
  z-index: 5;
  box-shadow: 0 0 12px rgba(168, 85, 247, 0.15);
  transition: box-shadow 0.2s ease;
}

.group-label {
  position: absolute;
  top: -22px;
  left: -2px;
  padding: 2px 8px;
  font-size: 11px;
  font-weight: 600;
  color: #fff;
  background: var(--scada-purple);
  border-radius: 4px 4px 0 0;
  letter-spacing: 0.5px;
  white-space: nowrap;
}

/* 编辑模式下禁用所有组件内部 pointer 交互，让事件穿透到 wrapper 层 */
.scada-canvas.is-editing .component-wrapper > * {
  pointer-events: none;
}
</style>