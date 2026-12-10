<template>
  <Teleport to="body">
    <div v-if="visible" class="pbm-overlay" @click.self="$emit('close')">
      <div class="pbm-container">
        <!-- Header -->
        <div class="pbm-header">
          <div class="pbm-header-title">
            <span class="pbm-header-icon">🔍</span>
            {{ t('componentConfig.bindingModalTitle') }}
          </div>
          <span class="pbm-header-close" @click="$emit('close')">✕</span>
        </div>

        <!-- Body -->
        <div class="pbm-body">
          <!-- 搜索框 -->
          <div class="pbm-search">
            <span class="pbm-search-icon">🔎</span>
            <input
              v-model="searchKeyword"
              type="text"
              class="pbm-search-input"
              :placeholder="t('componentConfig.bindingModalSearchPlaceholder')"
            />
            <span
              v-if="searchKeyword"
              class="pbm-search-clear"
              @click="searchKeyword = ''"
            >✕</span>
          </div>

          <!-- 设备为空 -->
          <div v-if="!pointStore.devices.length" class="pbm-empty">
            <span class="pbm-empty-icon">📡</span>
            <span>{{ t('componentConfig.bindingModalNoDevice') }}</span>
          </div>

          <!-- 搜索无结果 -->
          <div
            v-else-if="!isSearching && !filteredDevices.length"
            class="pbm-empty"
          >
            <span class="pbm-empty-icon">🔍</span>
            <span>{{ t('componentConfig.bindingModalEmpty') }}</span>
          </div>

          <!-- 设备分组列表 -->
          <div v-else class="pbm-list">
            <!-- 非搜索态：按设备分组 -->
            <template v-if="!isSearching">
              <div
                v-for="device in filteredDevices"
                :key="device.asset"
                class="pbm-device-group"
              >
                <div
                  class="pbm-device-header"
                  @click="toggleExpand(device.asset)"
                >
                  <span
                    class="pbm-device-arrow"
                    :class="{ 'pbm-device-arrow--open': expandedDevices.has(device.asset) }"
                  >▶</span>
                  <span class="pbm-device-name">{{ device.name }}</span>
                  <span class="pbm-device-count">
                    {{ t('componentConfig.bindingModalDevicePointCount', { count: device.points.length }) }}
                  </span>
                </div>
                <div
                  v-if="expandedDevices.has(device.asset)"
                  class="pbm-points"
                >
                  <div
                    v-for="point in device.points"
                    :key="point.name"
                    class="pbm-point-item"
                    :class="{ 'pbm-point-item--active': isSelected(device.asset, point.name) }"
                    @click="selectPoint(device.asset, point)"
                  >
                    <span class="pbm-point-radio">
                      {{ isSelected(device.asset, point.name) ? '●' : '○' }}
                    </span>
                    <span class="pbm-point-name">{{ point.name }}</span>
                    <span
                      v-if="point.description"
                      class="pbm-point-desc"
                    >{{ point.description }}</span>
                    <span v-if="point.unit" class="pbm-point-unit">{{ point.unit }}</span>
                    <span
                      v-if="isSelected(device.asset, point.name)"
                      class="pbm-point-check"
                    >✓</span>
                  </div>
                </div>
              </div>
            </template>

            <!-- 搜索态：扁平化展示 -->
            <template v-else>
              <div class="pbm-search-info">
                {{ t('componentConfig.bindingModalMatchedCount', { count: flatMatches.length }) }}
              </div>
              <div v-if="flatMatches.length" class="pbm-points">
                <div
                  v-for="match in flatMatches"
                  :key="match.device.asset + '.' + match.point.name"
                  class="pbm-point-item"
                  :class="{ 'pbm-point-item--active': isSelected(match.device.asset, match.point.name) }"
                  @click="selectPoint(match.device.asset, match.point)"
                >
                  <span class="pbm-point-radio">
                    {{ isSelected(match.device.asset, match.point.name) ? '●' : '○' }}
                  </span>
                  <span class="pbm-point-device">{{ match.device.name }}</span>
                  <span class="pbm-point-sep">/</span>
                  <span class="pbm-point-name">{{ match.point.name }}</span>
                  <span
                    v-if="match.point.description"
                    class="pbm-point-desc"
                  >{{ match.point.description }}</span>
                  <span v-if="match.point.unit" class="pbm-point-unit">{{ match.point.unit }}</span>
                  <span
                    v-if="isSelected(match.device.asset, match.point.name)"
                    class="pbm-point-check"
                  >✓</span>
                </div>
              </div>
              <div v-else class="pbm-empty pbm-empty--inline">
                <span>{{ t('componentConfig.bindingModalEmpty') }}</span>
              </div>
            </template>
          </div>
        </div>

        <!-- Footer -->
        <div class="pbm-footer">
          <span
            v-if="tempBinding"
            class="pbm-footer-clear"
            @click="clearSelection"
          >
            🗑 {{ t('componentConfig.bindingModalClear') }}
          </span>
          <span class="pbm-footer-space"></span>
          <span class="pbm-footer-btn pbm-footer-btn--cancel" @click="$emit('close')">
            {{ t('common.cancel') }}
          </span>
          <span class="pbm-footer-btn pbm-footer-btn--confirm" @click="confirm">
            ✓ {{ t('common.confirm') }}
          </span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import { usePointStore } from '@/stores/points'
import type { PointBinding } from '../types'
import type { PointDisplay } from '@/stores/points'

const props = defineProps<{
  visible: boolean
  currentBinding: PointBinding | null
}>()

const emit = defineEmits<{
  close: []
  confirm: [binding: PointBinding | null]
}>()

const { t } = useI18n()
const pointStore = usePointStore()

/** 搜索关键字 */
const searchKeyword = ref('')

/** 临时选中状态 */
const tempBinding = ref<PointBinding | null>(null)

/** 已展开的设备 asset 集合 */
const expandedDevices = ref<Set<string>>(new Set())

/** 搜索中 */
const isSearching = computed(() => searchKeyword.value.trim().length > 0)

/** 初始化 tempBinding */
watch(
  () => props.currentBinding,
  (val) => {
    tempBinding.value = val ? { ...val } : null
  },
  { immediate: true }
)

/** 弹框打开时重置搜索 */
watch(
  () => props.visible,
  (val) => {
    if (val) {
      searchKeyword.value = ''
      // 默认展开所有设备
      expandedDevices.value = new Set(pointStore.devices.map(d => d.asset))
    }
  }
)

/** 搜索时自动展开有匹配的设备 */
watch(
  [searchKeyword, () => props.visible],
  () => {
    if (isSearching.value) {
      expandedDevices.value = new Set(flatMatches.value.map(m => m.device.asset))
    } else {
      expandedDevices.value = new Set(pointStore.devices.map(d => d.asset))
    }
  }
)

/** 过滤后的设备列表（非搜索态直接返回所有；搜索态返回有匹配的） */
const filteredDevices = computed(() => {
  if (!isSearching.value) {
    return pointStore.devices
  }
  const kw = searchKeyword.value.trim().toLowerCase()
  return pointStore.devices.filter(d => {
    // 设备名匹配
    if (d.name.toLowerCase().includes(kw)) return true
    // 有匹配的点位
    return d.points.some(
      p =>
        p.name.toLowerCase().includes(kw) ||
        (p.description && p.description.toLowerCase().includes(kw))
    )
  })
})

/** 搜索态扁平化匹配结果 */
interface FlatMatch {
  device: (typeof pointStore.devices)[number]
  point: PointDisplay
}

const flatMatches = computed<FlatMatch[]>(() => {
  if (!isSearching.value) return []
  const kw = searchKeyword.value.trim().toLowerCase()
  const results: FlatMatch[] = []
  for (const device of pointStore.devices) {
    for (const point of device.points) {
      if (
        point.name.toLowerCase().includes(kw) ||
        (point.description && point.description.toLowerCase().includes(kw))
      ) {
        results.push({ device, point })
      }
    }
  }
  return results
})

/** 折叠/展开设备 */
const toggleExpand = (asset: string) => {
  const next = new Set(expandedDevices.value)
  if (next.has(asset)) {
    next.delete(asset)
  } else {
    next.add(asset)
  }
  expandedDevices.value = next
}

/** 是否选中 */
const isSelected = (deviceId: string, pointName: string) => {
  return (
    tempBinding.value?.deviceId === deviceId &&
    tempBinding.value?.pointName === pointName
  )
}

/** 选择点位 */
const selectPoint = (deviceAsset: string, point: PointDisplay) => {
  tempBinding.value = {
    deviceId: deviceAsset,
    pointName: point.name,
    pointDescription: point.description,
    unit: point.unit
  }
}

/** 清空选中 */
const clearSelection = () => {
  tempBinding.value = null
}

/** 确认 */
const confirm = () => {
  emit('confirm', tempBinding.value)
}

onMounted(() => {
  expandedDevices.value = new Set(pointStore.devices.map(d => d.asset))
})
</script>

<style>
/* ============================================================
   PointBindingModal — Apple HIG 风格
   毛玻璃 + 克制配色 + 系统蓝强调色 + 无霓虹发光
   ============================================================ */

/* ---- 主题变量（Light / Dark 各自一套） ---- */
:root {
  --pbm-bg: rgba(242, 242, 247, 0.88);
  --pbm-bg-solid: #ffffff;
  --pbm-text: #1d1d1f;
  --pbm-text-secondary: #6e6e73;
  --pbm-text-tertiary: #8e8e93;
  --pbm-border: rgba(0, 0, 0, 0.08);
  --pbm-hover: rgba(0, 0, 0, 0.04);
  --pbm-hover-strong: rgba(0, 0, 0, 0.06);
  --pbm-accent: #007aff;
  --pbm-accent-hover: #0066d6;
  --pbm-accent-light: rgba(0, 122, 255, 0.12);
  --pbm-accent-contrast: #ffffff;
  --pbm-search-bg: rgba(120, 120, 128, 0.12);
  --pbm-search-bg-focus: rgba(120, 120, 128, 0.18);
  --pbm-group-header-bg: rgba(120, 120, 128, 0.08);
  --pbm-list-row-alt: rgba(0, 0, 0, 0.02);
  --pbm-danger: #ff3b30;
  --pbm-danger-light: rgba(255, 59, 48, 0.1);
  --pbm-shadow: 0 20px 60px rgba(0, 0, 0, 0.18), 0 2px 8px rgba(0, 0, 0, 0.06);
  --pbm-shadow-inset: inset 0 0 0 0.5px rgba(0, 0, 0, 0.12);
  --pbm-overlay-bg: rgba(0, 0, 0, 0.24);
  --pbm-overlay-blur: 8px;
}

[data-theme='dark'] {
  --pbm-bg: rgba(28, 28, 30, 0.88);
  --pbm-bg-solid: #1c1c1e;
  --pbm-text: #f5f5f7;
  --pbm-text-secondary: #86868b;
  --pbm-text-tertiary: #636366;
  --pbm-border: rgba(255, 255, 255, 0.08);
  --pbm-hover: rgba(255, 255, 255, 0.05);
  --pbm-hover-strong: rgba(255, 255, 255, 0.08);
  --pbm-accent: #0a84ff;
  --pbm-accent-hover: #409cff;
  --pbm-accent-light: rgba(10, 132, 255, 0.22);
  --pbm-accent-contrast: #ffffff;
  --pbm-search-bg: rgba(120, 120, 128, 0.24);
  --pbm-search-bg-focus: rgba(120, 120, 128, 0.32);
  --pbm-group-header-bg: rgba(120, 120, 128, 0.18);
  --pbm-list-row-alt: rgba(255, 255, 255, 0.02);
  --pbm-danger: #ff453a;
  --pbm-danger-light: rgba(255, 69, 58, 0.14);
  --pbm-shadow: 0 20px 60px rgba(0, 0, 0, 0.6), 0 2px 8px rgba(0, 0, 0, 0.3);
  --pbm-shadow-inset: inset 0 0 0 0.5px rgba(255, 255, 255, 0.12);
  --pbm-overlay-bg: rgba(0, 0, 0, 0.56);
  --pbm-overlay-blur: 12px;
}

/* ---- 遮罩层 ---- */
.pbm-overlay {
  position: fixed;
  inset: 0;
  background: var(--pbm-overlay-bg);
  backdrop-filter: blur(var(--pbm-overlay-blur)) saturate(150%);
  -webkit-backdrop-filter: blur(var(--pbm-overlay-blur)) saturate(150%);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  animation: pbm-fade-in 0.2s ease-out;
}

@keyframes pbm-fade-in {
  from { opacity: 0; }
  to { opacity: 1; }
}

/* ---- 弹框容器（毛玻璃） ---- */
.pbm-container {
  width: 640px;
  max-width: 92vw;
  max-height: 82vh;
  background: var(--pbm-bg);
  backdrop-filter: blur(40px) saturate(180%);
  -webkit-backdrop-filter: blur(40px) saturate(180%);
  border-radius: 14px;
  box-shadow: var(--pbm-shadow), var(--pbm-shadow-inset);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  animation: pbm-pop-in 0.28s cubic-bezier(0.34, 1.56, 0.64, 1);
}

@keyframes pbm-pop-in {
  from { transform: scale(0.96) translateY(8px); opacity: 0; }
  to { transform: scale(1) translateY(0); opacity: 1; }
}

/* ---- Header ---- */
.pbm-header {
  height: 48px;
  padding: 0 20px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-shrink: 0;
  border-bottom: 0.5px solid var(--pbm-border);
}

.pbm-header-title {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 15px;
  font-weight: 600;
  color: var(--pbm-text);
}

.pbm-header-icon {
  font-size: 15px;
}

.pbm-header-close {
  width: 28px;
  height: 28px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  cursor: pointer;
  color: var(--pbm-text-tertiary);
  font-size: 11px;
  font-weight: 600;
  transition: background-color 0.18s ease, color 0.18s ease;
}

.pbm-header-close:hover {
  background: var(--pbm-hover);
  color: var(--pbm-text);
}

.pbm-header-close:active {
  background: var(--pbm-hover-strong);
}

/* ---- Body ---- */
.pbm-body {
  flex: 1;
  padding: 16px 20px;
  overflow-y: auto;
}

.pbm-body::-webkit-scrollbar {
  width: 6px;
}

.pbm-body::-webkit-scrollbar-thumb {
  background: rgba(128, 128, 128, 0.3);
  border-radius: 3px;
}

.pbm-body::-webkit-scrollbar-thumb:hover {
  background: rgba(128, 128, 128, 0.5);
}

/* ---- Search ---- */
.pbm-search {
  position: relative;
  display: flex;
  align-items: center;
  margin-bottom: 16px;
}

.pbm-search-icon {
  position: absolute;
  left: 12px;
  font-size: 13px;
  color: var(--pbm-text-tertiary);
  pointer-events: none;
}

.pbm-search-input {
  width: 100%;
  height: 36px;
  padding: 0 30px 0 34px;
  border: none;
  border-radius: 10px;
  background: var(--pbm-search-bg);
  color: var(--pbm-text);
  font-size: 13px;
  transition: background-color 0.18s ease;
  box-sizing: border-box;
  outline: none;
}

.pbm-search-input::placeholder {
  color: var(--pbm-text-tertiary);
}

.pbm-search-input:focus {
  background: var(--pbm-search-bg-focus);
}

.pbm-search-clear {
  position: absolute;
  right: 8px;
  width: 18px;
  height: 18px;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 50%;
  cursor: pointer;
  font-size: 9px;
  font-weight: 600;
  color: var(--pbm-text-tertiary);
  transition: background-color 0.18s ease, color 0.18s ease;
}

.pbm-search-clear:hover {
  background: var(--pbm-hover-strong);
  color: var(--pbm-text);
}

/* ---- Empty ---- */
.pbm-empty {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  padding: 48px 20px;
  color: var(--pbm-text-tertiary);
  font-size: 13px;
}

.pbm-empty--inline {
  padding: 24px;
}

.pbm-empty-icon {
  font-size: 36px;
  opacity: 0.4;
}

/* ---- Device group ---- */
.pbm-device-group {
  margin-bottom: 2px;
}

.pbm-device-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 12px;
  cursor: pointer;
  border-radius: 8px;
  transition: background-color 0.15s ease;
}

.pbm-device-header:hover {
  background: var(--pbm-hover);
}

.pbm-device-arrow {
  font-size: 9px;
  color: var(--pbm-text-tertiary);
  transition: transform 0.2s ease;
  width: 14px;
  text-align: center;
  flex-shrink: 0;
}

.pbm-device-arrow--open {
  transform: rotate(90deg);
}

.pbm-device-name {
  font-size: 13px;
  font-weight: 600;
  color: var(--pbm-text);
  flex: 1;
}

.pbm-device-count {
  font-size: 11px;
  color: var(--pbm-text-tertiary);
  padding: 2px 8px;
  border-radius: 10px;
  background: var(--pbm-group-header-bg);
}

/* ---- Points list ---- */
.pbm-points {
  padding: 2px 0 4px 14px;
}

.pbm-point-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 12px;
  cursor: pointer;
  border-radius: 7px;
  transition: background-color 0.15s ease;
  border: none;
}

.pbm-point-item:hover {
  background: var(--pbm-hover);
}

.pbm-point-item:active {
  background: var(--pbm-hover-strong);
}

.pbm-point-item--active {
  background: var(--pbm-accent);
  color: var(--pbm-accent-contrast);
}

.pbm-point-item--active:hover {
  background: var(--pbm-accent-hover);
}

.pbm-point-radio {
  font-size: 11px;
  color: var(--pbm-text-tertiary);
  width: 14px;
  text-align: center;
  flex-shrink: 0;
}

.pbm-point-item--active .pbm-point-radio {
  color: var(--pbm-accent-contrast);
}

.pbm-point-name {
  font-size: 13px;
  color: var(--pbm-text);
  font-family: ui-monospace, "SF Mono", "Consolas", monospace;
}

.pbm-point-item--active .pbm-point-name {
  color: var(--pbm-accent-contrast);
}

.pbm-point-device {
  font-size: 12px;
  color: var(--pbm-text-secondary);
  flex-shrink: 0;
}

.pbm-point-item--active .pbm-point-device {
  color: rgba(255, 255, 255, 0.85);
}

.pbm-point-sep {
  font-size: 11px;
  color: var(--pbm-text-tertiary);
  flex-shrink: 0;
}

.pbm-point-item--active .pbm-point-sep {
  color: rgba(255, 255, 255, 0.6);
}

.pbm-point-desc {
  font-size: 12px;
  color: var(--pbm-text-secondary);
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.pbm-point-item--active .pbm-point-desc {
  color: rgba(255, 255, 255, 0.85);
}

.pbm-point-unit {
  font-size: 11px;
  color: var(--pbm-text-tertiary);
  padding: 1px 7px;
  border-radius: 4px;
  background: var(--pbm-group-header-bg);
  flex-shrink: 0;
}

.pbm-point-item--active .pbm-point-unit {
  background: rgba(255, 255, 255, 0.2);
  color: rgba(255, 255, 255, 0.9);
}

.pbm-point-check {
  font-size: 13px;
  color: var(--pbm-accent);
  font-weight: 600;
  flex-shrink: 0;
}

.pbm-point-item--active .pbm-point-check {
  color: var(--pbm-accent-contrast);
}

/* ---- Search state info ---- */
.pbm-search-info {
  font-size: 12px;
  color: var(--pbm-text-tertiary);
  padding: 2px 8px 10px;
}

/* ---- Footer ---- */
.pbm-footer {
  height: 52px;
  padding: 0 20px;
  display: flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
  border-top: 0.5px solid var(--pbm-border);
}

.pbm-footer-clear {
  padding: 7px 14px;
  border-radius: 8px;
  cursor: pointer;
  font-size: 12px;
  color: var(--pbm-text-secondary);
  transition: background-color 0.15s ease, color 0.15s ease;
}

.pbm-footer-clear:hover {
  background: var(--pbm-danger-light);
  color: var(--pbm-danger);
}

.pbm-footer-space {
  flex: 1;
}

.pbm-footer-btn {
  padding: 8px 20px;
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
  font-weight: 500;
  transition: background-color 0.15s ease, transform 0.1s ease;
  user-select: none;
}

.pbm-footer-btn--cancel {
  color: var(--pbm-text);
  background: var(--pbm-group-header-bg);
}

.pbm-footer-btn--cancel:hover {
  background: var(--pbm-hover-strong);
}

.pbm-footer-btn--confirm {
  color: var(--pbm-accent-contrast);
  background: var(--pbm-accent);
}

.pbm-footer-btn--confirm:hover {
  background: var(--pbm-accent-hover);
}

.pbm-footer-btn--confirm:active {
  transform: scale(0.97);
}
</style>
