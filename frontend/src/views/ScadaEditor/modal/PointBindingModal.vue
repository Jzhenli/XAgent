<template>
  <Teleport to="body">
    <div v-if="visible" class="pbm-overlay" @click.self="$emit('close')">
      <div class="pbm-container">
        <!-- Header -->
        <div class="pbm-header">
          <div class="pbm-header-title">
            <span class="pbm-header-icon">🔍</span>
            {{ t("componentConfig.bindingModalTitle") }}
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
              >✕</span
            >
          </div>

          <!-- 设备为空 -->
          <div v-if="!pointStore.devices.length" class="pbm-empty">
            <span class="pbm-empty-icon">📡</span>
            <span>{{ t("componentConfig.bindingModalNoDevice") }}</span>
          </div>

          <!-- 搜索无结果 -->
          <div
            v-else-if="!isSearching && !filteredDevices.length"
            class="pbm-empty"
          >
            <span class="pbm-empty-icon">🔍</span>
            <span>{{ t("componentConfig.bindingModalEmpty") }}</span>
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
                    :class="{
                      'pbm-device-arrow--open': expandedDevices.has(
                        device.asset,
                      ),
                    }"
                    >▶</span
                  >
                  <span class="pbm-device-name">{{ device.name }}</span>
                  <span class="pbm-device-count">
                    {{
                      t("componentConfig.bindingModalDevicePointCount", {
                        count: device.points.length,
                      })
                    }}
                  </span>
                </div>
                <div
                  v-if="expandedDevices.has(device.asset)"
                  :ref="(el) => { if (el) groupWrappers.set(device.asset, el as HTMLElement); else groupWrappers.delete(device.asset); }"
                  :data-total-points="device.points.length"
                  :class="['pbm-points-wrapper', { 'is-large': device.points.length > VIRTUAL_THRESHOLD }]"
                >
                  <div
                    class="pbm-points-virtual"
                    :style="(() => {
                      const w = groupWindows.get(device.asset);
                      if (!w || device.points.length <= VIRTUAL_THRESHOLD) return {};
                      return { paddingTop: w.paddingTop + 'px', paddingBottom: w.paddingBottom + 'px' };
                    })()"
                  >
                    <div
                      v-for="point in (groupWindows.get(device.asset) ?? { items: device.points }).items"
                      :key="device.asset + ':' + point.name"
                      class="pbm-point-item"
                      :class="{
                        'pbm-point-item--active': matchKey(
                          device.asset,
                          point.name,
                        ),
                      }"
                      @click="selectPoint(device.asset, point)"
                    >
                      <span class="pbm-point-radio">
                        {{ matchKey(device.asset, point.name) ? "●" : "○" }}
                      </span>
                      <span class="pbm-point-name">{{ point.name }}</span>
                      <span v-if="point.description" class="pbm-point-desc">{{
                        point.description
                      }}</span>
                      <span v-if="point.unit" class="pbm-point-unit">{{
                        point.unit
                      }}</span>
                      <span
                        v-if="matchKey(device.asset, point.name)"
                        class="pbm-point-check"
                        >✓</span
                      >
                    </div>
                  </div>
                </div>
              </div>
            </template>

            <!-- 搜索态：扁平化展示 -->
            <template v-else>
              <div class="pbm-search-info">
                {{
                  t("componentConfig.bindingModalMatchedCount", {
                    count: flatMatches.items.length,
                  })
                }}
                <span v-if="flatMatches.truncated" class="pbm-search-truncated">
                  {{ t("componentConfig.bindingModalTruncated") }}
                </span>
              </div>
              <div
                v-if="flatMatches.items.length"
                :ref="(el) => {
                  if (el) {
                    flatWrapperEl = el as HTMLElement;
                    // DOM 渲染完后如果是大组则绑定 scroll 监听
                    nextTick(() => bindFlatScroll());
                  } else {
                    flatWrapperEl = null;
                  }
                }"
                :class="[
                  'pbm-points-wrapper',
                  { 'is-large': flatMatches.items.length > VIRTUAL_THRESHOLD },
                ]"
              >
                <div
                  class="pbm-points-virtual"
                  :style="flatMatches.items.length > VIRTUAL_THRESHOLD
                    ? { paddingTop: flatWindow.paddingTop + 'px', paddingBottom: flatWindow.paddingBottom + 'px' }
                    : {}"
                >
                  <div
                    v-for="match in flatWindow.items"
                    :key="match.device.asset + ':' + match.point.name"
                    class="pbm-point-item"
                    :class="{
                      'pbm-point-item--active': matchKey(
                        match.device.asset,
                        match.point.name,
                      ),
                    }"
                    @click="selectPoint(match.device.asset, match.point)"
                  >
                    <span class="pbm-point-radio">
                      {{
                        matchKey(match.device.asset, match.point.name)
                          ? "●"
                          : "○"
                      }}
                    </span>
                    <span class="pbm-point-device">{{ match.device.name }}</span>
                    <span class="pbm-point-sep">/</span>
                    <span class="pbm-point-name">{{ match.point.name }}</span>
                    <span v-if="match.point.description" class="pbm-point-desc">{{
                      match.point.description
                    }}</span>
                    <span v-if="match.point.unit" class="pbm-point-unit">{{
                      match.point.unit
                    }}</span>
                    <span
                      v-if="matchKey(match.device.asset, match.point.name)"
                      class="pbm-point-check"
                      >✓</span
                    >
                  </div>
                </div>
              </div>
              <div v-else class="pbm-empty pbm-empty--inline">
                <span>{{ t("componentConfig.bindingModalEmpty") }}</span>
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
            🗑 {{ t("componentConfig.bindingModalClear") }}
          </span>
          <span class="pbm-footer-space"></span>
          <span
            class="pbm-footer-btn pbm-footer-btn--cancel"
            @click="$emit('close')"
          >
            {{ t("common.cancel") }}
          </span>
          <span class="pbm-footer-btn pbm-footer-btn--confirm" @click="confirm">
            ✓ {{ t("common.confirm") }}
          </span>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { ref, computed, watch, onUnmounted, nextTick } from "vue";
import { useI18n } from "vue-i18n";
import { usePointStore } from "@/stores/points";
import type { PointBinding } from "../types";
import type { PointDisplay } from "@/stores/points";

const props = defineProps<{
  visible: boolean;
  currentBinding: PointBinding | null;
}>();

const emit = defineEmits<{
  close: [];
  confirm: [binding: PointBinding | null];
}>();

const { t } = useI18n();
const pointStore = usePointStore();

/* ============ 状态 ============ */

/** 原始搜索输入（立即响应） */
const searchKeyword = ref("");

/** 防抖后的搜索关键字（200ms） */
const debouncedKeyword = ref("");

/** 临时选中状态 */
const tempBinding = ref<PointBinding | null>(null);

/** 已展开的设备 asset 集合 */
const expandedDevices = ref<Set<string>>(new Set());

/** 搜索输入防抖定时器 */
let debounceTimer: ReturnType<typeof setTimeout> | null = null;

/** 搜索结果截断上限（Phase 1 优化 #4） */
const MAX_SEARCH_RESULTS = 500;

/* ============ Phase 2: 原生虚拟滚动（设备组内部滚动） ============ */

/** 每条点位的固定高度（与 CSS .pbm-point-item height: 38px 严格一致） */
const ITEM_HEIGHT = 38;

/** 超过该条数启用虚拟滚动 + wrapper 内部滚动 */
const VIRTUAL_THRESHOLD = 100;

/** 大设备组 wrapper 的最大高度（超出部分内部滚动） */
const WRAPPER_MAX_HEIGHT = 400;

/** 滚动窗口前后额外渲染的缓冲区（避免快速滚动白屏） */
const VIRTUAL_BUFFER = 8;

/** 每个设备组的 wrapper DOM */
const groupWrappers = new Map<string, HTMLElement>();

/** 每个设备组的虚拟滚动起始索引（大组才有） */
const groupStartIndex = ref<Map<string, number>>(new Map());

/** 滚动节流 rAF 集合：key = asset（大组各自节流），flat 组用 '__flat__' */
const scrollRafs = new Map<string, number>();

/** 搜索态扁平列表的 wrapper DOM */
let flatWrapperEl: HTMLElement | null = null;
/** 搜索态扁平列表的起始索引 */
const flatStartIndex = ref(0);

/** 节流更新大设备组的 startIndex — wrapper 自己滚动，直接读 scrollTop */
function scheduleGroupUpdate(asset: string) {
  if (scrollRafs.has(asset)) return;
  scrollRafs.set(asset, requestAnimationFrame(() => {
    scrollRafs.delete(asset);
    const wrapper = groupWrappers.get(asset);
    if (!wrapper) return;
    const total = wrapper.dataset.totalPoints
      ? parseInt(wrapper.dataset.totalPoints, 10)
      : 0;
    if (!total) return;
    const start = Math.max(
      0,
      Math.floor(wrapper.scrollTop / ITEM_HEIGHT) - VIRTUAL_BUFFER,
    );
    const prev = groupStartIndex.value.get(asset) ?? -1;
    if (start !== prev) {
      const m = new Map(groupStartIndex.value);
      m.set(asset, start);
      groupStartIndex.value = m;
    }
  }));
}

/** 节流更新搜索态 startIndex */
function scheduleFlatUpdate() {
  const key = "__flat__";
  if (scrollRafs.has(key)) return;
  scrollRafs.set(key, requestAnimationFrame(() => {
    scrollRafs.delete(key);
    if (!flatWrapperEl) return;
    flatStartIndex.value = Math.max(
      0,
      Math.floor(flatWrapperEl.scrollTop / ITEM_HEIGHT) - VIRTUAL_BUFFER,
    );
  }));
}

/** 计算大组应渲染的点位切片（padding-top/bottom 法，无 transform） */
function getGroupWindow(deviceAsset: string, points: PointDisplay[]) {
  const total = points.length;
  if (total <= VIRTUAL_THRESHOLD) {
    return { items: points.slice(0), paddingTop: 0, paddingBottom: 0 };
  }
  const start = groupStartIndex.value.get(deviceAsset) ?? 0;
  const visibleCount = Math.ceil(WRAPPER_MAX_HEIGHT / ITEM_HEIGHT) + VIRTUAL_BUFFER * 2;
  const end = Math.min(total, start + visibleCount);
  return {
    items: points.slice(start, end),
    paddingTop: start * ITEM_HEIGHT,
    paddingBottom: Math.max(0, total - end) * ITEM_HEIGHT,
  };
}

/** 计算搜索态应渲染的扁平切片 */
function getFlatWindow() {
  const items = flatMatches.value.items;
  const total = items.length;
  if (total <= VIRTUAL_THRESHOLD) {
    return { items: items.slice(0), paddingTop: 0, paddingBottom: 0 };
  }
  const start = flatStartIndex.value;
  const visibleCount = Math.ceil(WRAPPER_MAX_HEIGHT / ITEM_HEIGHT) + VIRTUAL_BUFFER * 2;
  const end = Math.min(total, start + visibleCount);
  return {
    items: items.slice(start, end),
    paddingTop: start * ITEM_HEIGHT,
    paddingBottom: Math.max(0, total - end) * ITEM_HEIGHT,
  };
}

/** 每个大组的 scroll 监听用 AbortController 统一管理，detach 时一次 abort */
const scrollAbortControllers = new Map<string, AbortController>();
let flatAbortController: AbortController | null = null;

/** 大组 wrapper scroll handler — 注册时绑定 signal */
function bindGroupScroll(asset: string) {
  const wrapper = groupWrappers.get(asset);
  if (!wrapper) return;
  if (scrollAbortControllers.has(asset)) return; // 已绑定
  const controller = new AbortController();
  wrapper.addEventListener(
    "scroll",
    () => scheduleGroupUpdate(asset),
    { passive: true, signal: controller.signal },
  );
  scrollAbortControllers.set(asset, controller);
}

/** 搜索态 wrapper scroll handler 绑定 */
function bindFlatScroll() {
  if (!flatWrapperEl) return;
  if (flatAbortController) return;
  flatAbortController = new AbortController();
  flatWrapperEl.addEventListener("scroll", scheduleFlatUpdate, {
    passive: true,
    signal: flatAbortController.signal,
  });
}

/** 清理所有滚动监听和定时器 */
function detachScrollListener() {
  for (const id of scrollRafs.values()) cancelAnimationFrame(id);
  scrollRafs.clear();
  for (const c of scrollAbortControllers.values()) c.abort();
  scrollAbortControllers.clear();
  if (flatAbortController) {
    flatAbortController.abort();
    flatAbortController = null;
  }
}

/* ============ Phase 1-2: 搜索防抖 ============ */

watch(searchKeyword, (val) => {
  if (debounceTimer) clearTimeout(debounceTimer);
  debounceTimer = setTimeout(() => {
    debouncedKeyword.value = val;
  }, 200);
});

/* ============ 派生计算 ============ */

/** 搜索中（防抖后） */
const isSearching = computed(() => debouncedKeyword.value.trim().length > 0);

/** Phase 1-3: 选中项 key 缓存，\x01 不可见分隔符避免点位名含 | 时冲突 */
const KEY_SEP = "\x01";
const selectedKey = computed(() => {
  const b = tempBinding.value;
  return b ? `${b.deviceId}${KEY_SEP}${b.pointName}` : null;
});

/** 过滤后的设备列表 */
const filteredDevices = computed(() => {
  if (!isSearching.value) return pointStore.devices;
  const kw = debouncedKeyword.value.trim().toLowerCase();
  return pointStore.devices.filter((d) => {
    if (d.name.toLowerCase().includes(kw)) return true;
    return d.points.some(
      (p) =>
        p.name.toLowerCase().includes(kw) ||
        (p.description && p.description.toLowerCase().includes(kw)),
    );
  });
});

/** 搜索态扁平化匹配结果（Bug 3 修复：单次遍历同时返回 items 和 truncated） */
interface FlatMatch {
  device: (typeof pointStore.devices)[number];
  point: PointDisplay;
}
interface FlatMatchResult {
  items: FlatMatch[];
  truncated: boolean;
}

const flatMatches = computed<FlatMatchResult>(() => {
  if (!isSearching.value) return { items: [], truncated: false };
  const kw = debouncedKeyword.value.trim().toLowerCase();
  const results: FlatMatch[] = [];
  let truncated = false;
  for (const device of pointStore.devices) {
    for (const point of device.points) {
      if (
        point.name.toLowerCase().includes(kw) ||
        (point.description && point.description.toLowerCase().includes(kw))
      ) {
        if (results.length < MAX_SEARCH_RESULTS) {
          results.push({ device, point });
        } else {
          truncated = true;
          break;
        }
      }
    }
    if (truncated) break;
  }
  return { items: results, truncated };
});

/** 缓存每个设备组的虚拟滚动切片，避免模板里 getGroupWindow 被重复调用 */
const groupWindows = computed(() => {
  const m = new Map<string, { items: PointDisplay[]; paddingTop: number; paddingBottom: number }>();
  for (const device of filteredDevices.value) {
    m.set(device.asset, getGroupWindow(device.asset, device.points));
  }
  return m;
});

/** 缓存搜索态虚拟滚动切片 */
const flatWindow = computed(() => getFlatWindow());

/* ============ Watchers ============ */

/** 隐患 1 修复：统一 reset 函数，避免两处初始化逻辑漂移 */
function resetTempBinding() {
  tempBinding.value = props.currentBinding
    ? { ...props.currentBinding }
    : null;
}

/** currentBinding 变化时同步（父组件换绑定时生效） */
watch(
  () => props.currentBinding,
  () => resetTempBinding(),
  { immediate: true },
);

/** visible=true 时，自动展开已绑定点位的设备组并定位到该点位 */
function autoLocateBoundPoint() {
  const b = tempBinding.value;
  if (!b) return;

  const device = pointStore.devices.find((d) => d.asset === b.deviceId);
  if (!device) return;

  // 确保设备组已展开
  if (!expandedDevices.value.has(b.deviceId)) {
    expandedDevices.value = new Set([...expandedDevices.value, b.deviceId]);
  }

  // 两次 nextTick：第一次展开组 DOM，第二次 wrapper 元素就绪后计算 index 并滚动
  nextTick(() => {
    nextTick(() => {
      const idx = device.points.findIndex((p) => p.name === b.pointName);
      if (idx < 0) return;
      const wrapper = groupWrappers.get(b.deviceId);
      if (!wrapper) return;

      // 让点位居中出现在视口：target = idx*H - 半屏高 + 半条高
      const targetScroll = Math.max(
        0,
        idx * ITEM_HEIGHT - wrapper.clientHeight / 2 + ITEM_HEIGHT / 2,
      );
      wrapper.scrollTop = targetScroll;
    });
  });
}

/** Phase 1-1: 弹框打开时，默认全部折叠（空 Set），秒开 */
watch(
  () => props.visible,
  (val) => {
    if (val) {
      resetTempBinding();
      searchKeyword.value = "";
      debouncedKeyword.value = "";
      expandedDevices.value = new Set();
      groupStartIndex.value = new Map();
      flatStartIndex.value = 0;
      nextTick(() => {
        // 绑定点位自动定位（设备组展开 + 滚动到目标）
        autoLocateBoundPoint();
      });
    } else {
      detachScrollListener();
      groupWrappers.clear();
    }
  },
);

/** 展开/折叠设备后，大组注册内部 scroll 监听 */
watch(expandedDevices, (next, prev) => {
  if (!prev) return;
  // 新展开的组重置 startIndex
  for (const asset of next) {
    if (!prev.has(asset)) {
      const m = new Map(groupStartIndex.value);
      m.set(asset, 0);
      groupStartIndex.value = m;
      // DOM 渲染完后，如果是大组则绑定 scroll 监听
      nextTick(() => bindGroupScroll(asset));
    }
  }
}, { deep: false });

/** 清空搜索时也要重置 flatStartIndex */
watch(
  debouncedKeyword,
  () => {
    flatStartIndex.value = 0;
    if (isSearching.value) {
      expandedDevices.value = new Set(flatMatches.value.items.map((m) => m.device.asset));
    }
  },
);

onUnmounted(() => {
  detachScrollListener();
  if (debounceTimer) clearTimeout(debounceTimer);
});

/* ============ 操作方法 ============ */

/** 折叠/展开设备 */
const toggleExpand = (asset: string) => {
  const next = new Set(expandedDevices.value);
  if (next.has(asset)) next.delete(asset);
  else next.add(asset);
  expandedDevices.value = next;
};

/** Phase 1-3: 用 key 比较替代多次函数调用 */
const matchKey = (deviceId: string, pointName: string) =>
  selectedKey.value === `${deviceId}${KEY_SEP}${pointName}`;

/** 选择点位 */
const selectPoint = (deviceAsset: string, point: PointDisplay) => {
  tempBinding.value = {
    deviceId: deviceAsset,
    pointName: point.name,
    pointDescription: point.description,
    unit: point.unit,
  };
};

/** 清空选中 */
const clearSelection = () => {
  tempBinding.value = null;
};

/** 确认 */
const confirm = () => {
  emit("confirm", tempBinding.value);
};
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

[data-theme="dark"] {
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
  from {
    opacity: 0;
  }
  to {
    opacity: 1;
  }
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
  from {
    transform: scale(0.96) translateY(8px);
    opacity: 0;
  }
  to {
    transform: scale(1) translateY(0);
    opacity: 1;
  }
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
  transition:
    background-color 0.18s ease,
    color 0.18s ease;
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
  transition:
    background-color 0.18s ease,
    color 0.18s ease;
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

/* ---- Points list（wrapper 内部滚动架构） ---- */
.pbm-points-wrapper {
  position: relative;
  padding: 0 0 0 14px;
  box-sizing: border-box;
  /* 默认：小组，无 max-height，全部渲染在 body 滚动流 */
}

/* 大组（>100 点）：内部滚动，max-height + overflow-y */
.pbm-points-wrapper.is-large {
  max-height: 400px;
  overflow-y: auto;
  margin-top: 2px;
  margin-bottom: 2px;
  border-radius: 6px;
}

.pbm-points-wrapper.is-large::-webkit-scrollbar {
  width: 6px;
}

.pbm-points-wrapper.is-large::-webkit-scrollbar-thumb {
  background: rgba(128, 128, 128, 0.3);
  border-radius: 3px;
}

.pbm-points-wrapper.is-large::-webkit-scrollbar-thumb:hover {
  background: rgba(128, 128, 128, 0.5);
}

.pbm-points-virtual {
  will-change: transform;
}

.pbm-point-item {
  display: flex;
  align-items: center;
  gap: 8px;
  height: 38px;
  padding: 0 12px;
  cursor: pointer;
  border-radius: 7px;
  transition: background-color 0.15s ease;
  border: none;
  box-sizing: border-box;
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

.pbm-search-truncated {
  margin-left: 8px;
  color: var(--pbm-danger);
  font-weight: 500;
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
  transition:
    background-color 0.15s ease,
    color 0.15s ease;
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
  transition:
    background-color 0.15s ease,
    transform 0.1s ease;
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
