<template>
  <!-- 悬浮球入口按钮（固定定位可拖动，支持侧边半隐藏） -->
  <div
    v-if="visible"
    ref="ballRef"
    class="fb-button"
    role="button"
    tabindex="0"
    :class="[
      { 'fb-button--active': menuOpen },
      { 'fb-button--hidden': ballPos.hidden },
      { 'fb-button--left': ballPos.side === 'left' },
      { 'fb-button--right': ballPos.side === 'right' },
      { 'fb-button--dragging': isDragging },
    ]"
    :style="ballButtonStyle"
    :aria-expanded="menuOpen"
    aria-haspopup="menu"
    @mousedown.stop.prevent="onPointerDown"
    @touchstart="onTouchStart"
  >
    <!-- 外层动态光环（伪元素 fb-ring） -->
    <!-- 内层发光光球本体 -->
    <span class="fb-button-core">
      <el-icon class="fb-button-icon" :size="22">
        <User v-if="!currentUser" />
        <span v-else class="fb-button-avatar">{{ avatarText }}</span>
      </el-icon>
    </span>
    <!-- 顶部高光点 -->
    <span class="fb-button-spec" />
  </div>

  <!-- 弹出层（Teleport to body，非 scoped 样式用 .fb- 前缀） -->
  <Teleport to="body">
    <!-- 点击遮罩：捕获点击关闭菜单，透明不阻挡画面 -->
    <div
      v-if="menuOpen"
      class="fb-overlay"
      @click="handleOverlayClick"
    />

    <!-- 菜单面板 -->
    <div
      v-if="menuOpen"
      ref="panelRef"
      class="fb-panel"
      :style="panelPosition"
      role="menu"
    >
      <!-- 当前用户卡片 -->
      <div class="fb-user-card">
        <div class="fb-user-avatar">
          {{ avatarText }}
        </div>
        <div class="fb-user-info">
          <div class="fb-user-name">
            {{ currentUser?.username ?? t('fb.currentUser') }}
          </div>
          <div class="fb-user-role">
            {{ roleLabel }}
          </div>
        </div>
        <el-tag
          v-if="currentUser"
          size="small"
          :type="roleTagType"
          effect="dark"
          round
        >
          {{ roleLabel }}
        </el-tag>
      </div>

      <!-- 菜单按钮：只保留切换用户 -->
      <div class="fb-menu-list">
        <button
          class="fb-menu-item"
          role="menuitem"
          @click="toggleLoginForm"
        >
          <el-icon :size="18"><SwitchButton /></el-icon>
          <span>{{ t('fb.switchUser') }}</span>
          <el-icon
            class="fb-menu-chevron"
            :class="{ 'fb-menu-chevron--open': loginFormOpen }"
            :size="14"
          >
            <ArrowRight />
          </el-icon>
        </button>
      </div>

      <!-- 内联登录表单 -->
      <div
        v-if="loginFormOpen"
        class="fb-login-form"
      >
        <div class="fb-login-row">
          <el-input
            v-model="loginForm.username"
            :placeholder="t('fb.username')"
            size="small"
            :prefix-icon="User"
            @keyup.enter="handleLogin"
          />
        </div>
        <div class="fb-login-row">
          <el-input
            v-model="loginForm.password"
            type="password"
            :placeholder="t('fb.password')"
            size="small"
            :prefix-icon="Lock"
            show-password
            @keyup.enter="handleLogin"
          />
        </div>
        <div class="fb-login-actions">
          <el-button
            type="primary"
            size="small"
            class="fb-login-btn"
            :loading="loginLoading"
            @click="handleLogin"
          >
            {{ t('fb.switchUser') }}
          </el-button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import {
  User,
  Lock,
  SwitchButton,
  ArrowRight,
} from '@element-plus/icons-vue'
import { useSystemStore } from '@/stores/system'
import { useUserStore } from '@/stores/users'

const { t } = useI18n()
const systemStore = useSystemStore()
const userStore = useUserStore()

/** ======= 常量 ======= */
const BALL_SIZE = 56              // 按钮完整尺寸（圆形直径）
const HIDDEN_X_OFFSET = 32        // 隐藏态水平偏移量（BALL_SIZE 56 - CSS hidden 尺寸 24）
const SAFE_MARGIN = 8             // 视口边缘安全边距
const MIN_DRAG_DIST = 5           // 拖拽/点击区分阈值（px）
const STORAGE_KEY = 'fb_ball_pos'  // 位置持久化 key

/** ======= 悬浮球总开关 ======= */
const visible = computed(() => systemStore.visualizationConfig.enableFloatingBall)

/** ======= 当前登录用户（直接从 localStorage 读取，避免依赖 store 初始化时序） ======= */
const currentUser = computed(() => {
  const raw = localStorage.getItem('xagent_user')
  if (!raw) return null
  try { return JSON.parse(raw) } catch { return null }
})

/** ======= 位置状态（唯一权威源，供非拖拽态使用） ======= */
interface BallPos {
  x: number
  y: number
  side: 'left' | 'right'
  hidden: boolean
}

const ballPos = reactive<BallPos>({
  x: 0,
  y: 0,
  side: 'right',
  hidden: true,  // 默认缩小贴边
})

/** 悬浮球 DOM ref */
const ballRef = ref<HTMLElement | null>(null)
/** 菜单面板 DOM ref（Teleport to body，需单独声明） */
const panelRef = ref<HTMLElement | null>(null)
/** 菜单面板实际高度（动态测量） */
const panelHeight = ref(130)  // 默认估算值，测量后更新

/** ======= 拖拽状态 ======= */
const isDragging = ref(false)
let pointerStartX = 0
let pointerStartY = 0
let dragStartX = 0
let dragStartY = 0
let totalDragDist = 0
let dragRafId = 0        // requestAnimationFrame ID
let dragPending = false  // rAF 调度中标记
let lastPointerCx = 0
let lastPointerCy = 0

/** ======= 菜单状态 ======= */
const menuOpen = ref(false)
const loginFormOpen = ref(false)
const loginLoading = ref(false)
let wasHiddenBeforeOpen = false  // 打开菜单前是否为边缘半隐藏态
/**
 * 兜底守卫：极端 WebView 仍会合成 click 时，用时间戳窗口吃掉首个 overlay click。
 * 主修复是 startDrag 里的 preventDefault（从源头阻止合成 click），
 * 这个 500ms 窗口作为 fallback 覆盖 300ms 点击延迟 + 200ms 余量。
 */
let suppressNextOverlayUntil = 0

/** ======= 登录表单 ======= */
const loginForm = ref({
  username: '',
  password: '',
})

/** ======= 派生计算 ======= */
const avatarText = computed(() => {
  const uname = currentUser.value?.username?.trim()
  return uname ? uname.charAt(0).toUpperCase() : '?'
})

const roleLabel = computed(() => {
  switch (currentUser.value?.role_name) {
    case 'admin':   return t('fb.roleAdmin')
    case 'operator':return t('fb.roleOperator')
    case 'viewer':  return t('fb.roleViewer')
    default:        return currentUser.value?.role_name ?? ''
  }
})

const roleTagType = computed<'primary' | 'success' | 'warning' | 'info'>(() => {
  switch (currentUser.value?.role_name) {
    case 'admin':   return 'primary'
    case 'operator':return 'success'
    case 'viewer':  return 'info'
    default:        return 'info'
  }
})

/**
 * 按钮内联样式：非拖拽态通过 reactive ballPos 驱动
 * 拖拽期间 onDragMove 会直接写 DOM style，覆盖此样式（transition none 确保无过渡）
 */
const ballButtonStyle = computed(() => {
  let actualX = ballPos.x
  if (ballPos.hidden) {
    actualX = ballPos.side === 'right'
      ? window.innerWidth - BALL_SIZE - SAFE_MARGIN + HIDDEN_X_OFFSET
      : SAFE_MARGIN - HIDDEN_X_OFFSET
  }
  return {
    left: `${actualX}px`,
    top: `${ballPos.y}px`,
  }
})

/** 弹出层面板位置：紧贴悬浮球上方，智能水平对齐 */
const panelPosition = computed(() => {
  const panelW = 280
  const h = panelHeight.value  // 使用实际测量高度
  const gap = 8  // 球与菜单的间距，紧贴

  // 悬浮球的实际绘制位置（hidden 态下按钮会偏移显示）
  let btnLeft = ballPos.x
  if (ballPos.hidden) {
    btnLeft = ballPos.side === 'right'
      ? window.innerWidth - BALL_SIZE - SAFE_MARGIN + HIDDEN_X_OFFSET
      : SAFE_MARGIN - HIDDEN_X_OFFSET
  }
  const btnTop = ballPos.y

  // 菜单紧贴悬浮球上方
  let top = btnTop - h - gap
  top = Math.max(SAFE_MARGIN, top)
  // 底部溢出保护
  top = Math.min(top, window.innerHeight - h - SAFE_MARGIN)

  // 水平对齐：按悬浮球在屏幕的位置智能选择
  const centerX = btnLeft + BALL_SIZE / 2
  const leftDist = centerX
  const rightDist = window.innerWidth - centerX

  let left: number
  if (leftDist < rightDist) {
    // 悬浮球在左侧 → 菜单左边缘对齐球左边缘
    left = btnLeft
  } else {
    // 悬浮球在右侧 → 菜单右边缘对齐球右边缘
    left = btnLeft + BALL_SIZE - panelW
  }

  // 边界保护
  left = Math.max(SAFE_MARGIN, Math.min(left, window.innerWidth - panelW - SAFE_MARGIN))

  return { top: `${top}px`, left: `${left}px` }
})

/** 测量面板实际高度并更新（触发 panelPosition 重新计算） */
function measurePanelHeight() {
  const el = panelRef.value
  if (el) panelHeight.value = el.offsetHeight
}

/** ======= 初始化与持久化 ======= */
function initBallPos() {
  const saved = localStorage.getItem(STORAGE_KEY)
  if (saved) {
    try {
      const parsed = JSON.parse(saved)
      ballPos.x = parsed.x ?? defaultX()
      ballPos.y = parsed.y ?? defaultY()
      ballPos.side = parsed.side ?? 'right'
      ballPos.hidden = parsed.hidden ?? true  // 默认缩小贴边
      return
    } catch { /* 解析失败回退默认 */ }
  }
  // 默认初始位置：右下角（缩小贴边态）
  ballPos.x = defaultX()
  ballPos.y = defaultY()
  ballPos.side = 'right'
  ballPos.hidden = true  // 默认缩小贴边
}

function defaultX() {
  return window.innerWidth - BALL_SIZE - SAFE_MARGIN
}
function defaultY() {
  return window.innerHeight - BALL_SIZE - SAFE_MARGIN
}

function persistPos() {
  localStorage.setItem(STORAGE_KEY, JSON.stringify({
    x: ballPos.x,
    y: ballPos.y,
    side: ballPos.side,
    hidden: ballPos.hidden,
  }))
}

/** ======= 拖拽事件（鼠标+触摸统一处理，rAF + 直接 DOM = 丝滑） ======= */
function getPoint(e: MouseEvent | TouchEvent): { cx: number; cy: number } {
  if ('touches' in e) {
    if (e.touches.length > 0) {
      return { cx: e.touches[0].clientX, cy: e.touches[0].clientY }
    }
    if ((e as TouchEvent).changedTouches.length > 0) {
      const t = (e as TouchEvent).changedTouches[0]
      return { cx: t.clientX, cy: t.clientY }
    }
  }
  return { cx: (e as MouseEvent).clientX, cy: (e as MouseEvent).clientY }
}

function onPointerDown(e: MouseEvent) {
  e.preventDefault()
  startDrag(e)
}

function onTouchStart(e: TouchEvent) {
  startDrag(e)
}

function startDrag(e: MouseEvent | TouchEvent) {
  if (isDragging.value) return  // 防重入：触摸兼容层可能补发 mousedown，避免重复注册 window 监听器

  // touch 端阻止浏览器合成 click，与 mouse 端 mousedown.prevent 对称
  if ('touches' in e) e.preventDefault()

  const { cx, cy } = getPoint(e)
  pointerStartX = cx
  pointerStartY = cy
  dragStartX = ballPos.x
  dragStartY = ballPos.y
  totalDragDist = 0
  dragPending = false
  isDragging.value = true
  ballPos.hidden = false  // 拖拽开始时展开按钮

  // 全局监听：鼠标
  window.addEventListener('mousemove', onDragMove)
  window.addEventListener('mouseup', onDragEnd)
  // 全局监听：触摸
  window.addEventListener('touchmove', onTouchDragMove, { passive: false })
  window.addEventListener('touchend', onTouchDragEnd)
  window.addEventListener('touchcancel', onTouchDragEnd)
}

function onTouchDragMove(e: TouchEvent) {
  onDragMove(e)
}

/**
 * mousemove 处理：只记录最新指针位置 → rAF 里统一应用
 * 这样 1 帧内多次 move 只触发 1 次实际位置更新 = 跟手丝滑
 */
function onDragMove(e: MouseEvent | TouchEvent) {
  const { cx, cy } = getPoint(e)

  // 先记录总位移（拖拽 vs 点击判定用）
  const dx = cx - pointerStartX
  const dy = cy - pointerStartY
  totalDragDist = Math.max(totalDragDist, Math.hypot(dx, dy))

  // 缓存最新指针坐标，rAF 调度中跳过
  lastPointerCx = cx
  lastPointerCy = cy
  if (dragPending) return
  dragPending = true
  dragRafId = requestAnimationFrame(applyDrag)
}

/** rAF 回调：直接写 DOM style（绕过 Vue reactive，零 patch 延迟） */
function applyDrag() {
  dragPending = false

  const dx = lastPointerCx - pointerStartX
  const dy = lastPointerCy - pointerStartY

  const newX = clampX(dragStartX + dx)
  const newY = clampY(dragStartY + dy)

  const el = ballRef.value
  if (el) {
    el.style.left = `${newX}px`
    el.style.top = `${newY}px`
    el.style.transition = 'none'  // 拖拽期间彻底禁用 CSS transition
  }
}

function clampX(rawX: number): number {
  const min = SAFE_MARGIN - HIDDEN_X_OFFSET
  const max = window.innerWidth - BALL_SIZE - SAFE_MARGIN
  return Math.max(min, Math.min(rawX, max))
}

function clampY(rawY: number): number {
  const min = SAFE_MARGIN
  const max = window.innerHeight - BALL_SIZE - SAFE_MARGIN
  return Math.max(min, Math.min(rawY, max))
}

function endDrag() {
  // 清 rAF 调度
  if (dragRafId) {
    cancelAnimationFrame(dragRafId)
    dragRafId = 0
  }
  dragPending = false

  window.removeEventListener('mousemove', onDragMove)
  window.removeEventListener('mouseup', onDragEnd)
  window.removeEventListener('touchmove', onTouchDragMove)
  window.removeEventListener('touchend', onTouchDragEnd)
  window.removeEventListener('touchcancel', onTouchDragEnd)

  // 强制把最后一帧位置应用完（防止 endDrag 时 rAF 还有一帧没跑）
  applyDrag()
}

function onDragEnd(_e?: MouseEvent) {
  endDrag()
  isDragging.value = false

  // 恢复 CSS transition（让后续 hidden 切换/吸附有平滑过渡）
  const el = ballRef.value
  if (el) el.style.transition = ''

  // 位移不足阈值：视为点击，打开菜单
  if (totalDragDist < MIN_DRAG_DIST) {
    handleClickAfterDrag()
    return
  }

  // 拖拽结束：同步 reactive 状态
  if (el) {
    ballPos.x = parseFloat(el.style.left)
    ballPos.y = parseFloat(el.style.top)
  }

  // 拖到边缘区域 → 自动贴边并收缩半隐藏；拖到页面中间 → 原地停留
  snapToEdgeIfNeeded()
  persistPos()
}

/**
 * 判断悬浮球是否靠近左/右边缘，是则贴边收缩，否则保持原位
 * 边缘判定阈值：球心距同侧视口边缘 < BALL_SIZE 即视为在边缘区
 */
function snapToEdgeIfNeeded() {
  const centerX = ballPos.x + BALL_SIZE / 2
  const edgeThreshold = BALL_SIZE  // 一个球身宽度内视为"贴边"

  const leftDist = centerX
  const rightDist = window.innerWidth - centerX

  if (leftDist < rightDist && leftDist < edgeThreshold) {
    // 贴近左边 → 贴左边缘 + 半隐藏
    ballPos.side = 'left'
    ballPos.x = SAFE_MARGIN
    ballPos.hidden = true
  } else if (rightDist < leftDist && rightDist < edgeThreshold) {
    // 贴近右边 → 贴右边缘 + 半隐藏
    ballPos.side = 'right'
    ballPos.x = window.innerWidth - BALL_SIZE - SAFE_MARGIN
    ballPos.hidden = true
  } else {
    // 在页面中间 → 展开原位
    ballPos.hidden = false
  }
}

function onTouchDragEnd(_e?: TouchEvent) {
  if (!isDragging.value) return
  onDragEnd()
}

/** 未拖拽时的点击逻辑（位移不足阈值时触发） */
function handleClickAfterDrag() {
  // 不提前改 ballPos.hidden，由 openMenu 统一记录 wasHiddenBeforeOpen 并展开
  // 否则 wasHiddenBeforeOpen 读到的永远是 false，closeMenu 的"关闭后自动缩回贴边"失效
  if (ballPos.hidden) {
    requestAnimationFrame(() => openMenu())
  } else {
    toggleMenu()
  }
}

/** ======= 菜单控制 ======= */
function toggleMenu() {
  if (menuOpen.value) closeMenu()
  else openMenu()
}

async function openMenu() {
  // 兜底守卫：500ms 内吃掉合成 click（主修复是 startDrag 的 preventDefault）
  suppressNextOverlayUntil = performance.now() + 500

  // 菜单打开时先把按钮展开出来（防止 hidden 态下面板位置算不准）
  wasHiddenBeforeOpen = ballPos.hidden
  ballPos.hidden = false

  await nextTick()

  // 键盘事件监听
  window.addEventListener('keydown', onKeyDown)
  menuOpen.value = true

  // 面板渲染完成后测量实际高度，再触发位置计算
  await nextTick()
  measurePanelHeight()

  persistPos()
}

/** 遮罩点击：关闭菜单（带合成 click 竞态守卫） */
function handleOverlayClick() {
  if (performance.now() < suppressNextOverlayUntil) {
    suppressNextOverlayUntil = 0  // 吃掉这次合成 click
    return
  }
  closeMenu()
}

function closeMenu() {
  menuOpen.value = false
  loginFormOpen.value = false
  window.removeEventListener('keydown', onKeyDown)

  // 原本就是从边缘半隐藏态点开的，关闭后智能收缩回去
  if (wasHiddenBeforeOpen) {
    snapToEdgeIfNeeded()
    persistPos()
  }
}

async function toggleLoginForm() {
  loginFormOpen.value = !loginFormOpen.value
  await nextTick()
  measurePanelHeight()
}

function onKeyDown(e: KeyboardEvent) {
  if (e.key === 'Escape') closeMenu()
}

/** ======= 登录 ======= */
async function handleLogin() {
  const { username, password } = loginForm.value
  if (!username || !password) {
    ElMessage.warning(t('fb.username') + ' / ' + t('fb.password'))
    return
  }

  loginLoading.value = true
  try {
    userStore.logout()
    const result = await userStore.login(username, password)
    if (result.success) {
      ElMessage.success(t('login.loginSuccess'))

      loginForm.value.password = ''
      closeMenu()
    } else {
      ElMessage.error(t('login.loginFailed'))
    }
  } finally {
    loginLoading.value = false
  }
}

/** ======= 生命周期 ======= */
onMounted(() => {
  initBallPos()
})

onUnmounted(() => {
  endDrag()
})
</script>

<!-- 非 scoped：Teleport to body，必须带唯一前缀 .fb- -->
<style>
/* ========== 主色变量 ========== */
:root {
  --fb-violet: #6a5cff;
  --fb-cyan: #2dd4bf;
  --fb-magenta: #ff3ea5;
}

/* ========== 悬浮球入口按钮 ========== */
.fb-button {
  /* ===== UA 默认样式彻底清除（彻底解决"方形背景"） ===== */
  appearance: none;
  -webkit-appearance: none;
  background: none;
  border: none;
  border-radius: 50%;
  padding: 0;
  margin: 0;
  outline: none;
  cursor: grab;
  font: inherit;
  color: inherit;
  text-align: inherit;
  line-height: inherit;
  letter-spacing: inherit;

  /* ===== 按钮本身：纯透明圆形容器，所有视觉由伪元素渲染 ===== */
  position: fixed;
  width: 56px;
  height: 56px;
  z-index: 10001;

  overflow: visible;  /* 伪元素光环溢出可见 */
  isolation: isolate;
  touch-action: none;  /* 让浏览器 compositor thread 独立处理触摸，不再等主线程 */

  /* 合成层稳定化 hint（低端平板上减少 hidden 切换时的重绘） */
  will-change: transform, box-shadow;
  contain: layout paint;

  /* ===== 状态光晕（4 层 box-shadow） ===== */
  box-shadow:
    0 0 0 1px rgba(106, 92, 255, 0.35),
    0 0 18px rgba(106, 92, 255, 0.45),
    0 0 48px rgba(45, 212, 191, 0.18),
    0 6px 24px rgba(0, 0, 0, 0.55);

  /* 过渡：box-shadow 光晕 + transform 缩放（仅 compositor 友好属性，避免 width/height 触发重排） */
  transition:
    box-shadow 0.35s cubic-bezier(0.4, 0, 0.2, 1),
    transform 0.22s cubic-bezier(0.34, 1.56, 0.64, 1);

  font-family:
    -apple-system, BlinkMacSystemFont,
    "PingFang SC", "Microsoft YaHei", sans-serif;
}

/* 禁止文本选中 + 消除移动端点击灰色闪烁 */
.fb-button, .fb-button * { user-select: none; -webkit-user-select: none; }
.fb-button { -webkit-tap-highlight-color: transparent; }

/* ===== 内层发光本体（::before） ===== */
/* radial 渐变 + 3 层 inset shadow = 霓虹光球内核 */
.fb-button::before {
  content: "";
  position: absolute;
  inset: 0;
  border-radius: 50%;
  z-index: 0;  /* 关键：正数 z-index，在 button 背景之上渲染 */

  /* 中心亮 → 边缘暗紫青 radial 渐变 */
  background:
    radial-gradient(
      circle at 35% 35%,
      rgba(255, 255, 255, 0.95) 0%,
      rgba(180, 190, 255, 0.85) 10%,
      rgba(106, 92, 255, 0.85) 28%,
      rgba(45, 212, 191, 0.75) 60%,
      rgba(20, 20, 60, 0.9) 100%
    );

  box-shadow:
    inset 0 2px 6px rgba(255, 255, 255, 0.5),
    inset 0 -4px 12px rgba(45, 212, 191, 0.35),
    inset 0 0 20px rgba(106, 92, 255, 0.45);

  /* 慢速流光（整体带一点旋转感） */
  animation: fbSpinRing 8s linear infinite;
}

/* ===== 外层 conic 光环（::after） ===== */
.fb-button::after {
  content: "";
  position: absolute;
  inset: -3px;
  border-radius: 50%;
  z-index: 0;

  /* 紫-青-粉 conic 流光环 */
  background: conic-gradient(
    from 0deg,
    transparent 0%,
    rgba(106, 92, 255, 0.85) 15%,
    rgba(45, 212, 191, 0.85) 35%,
    transparent 50%,
    rgba(255, 62, 165, 0.75) 70%,
    transparent 100%
  );

  /* 只露出外圈 2px 光环 */
  -webkit-mask: radial-gradient(circle, transparent 60%, #000 62%, #000 65%, transparent 67%);
          mask: radial-gradient(circle, transparent 60%, #000 62%, #000 65%, transparent 67%);

  /* 反向旋转（与 ::before 形成对流） */
  animation: fbSpinRingRev 6s linear infinite;

  opacity: 0.9;
}

@keyframes fbSpinRing {
  from { transform: rotate(0deg); }
  to   { transform: rotate(360deg); }
}
@keyframes fbSpinRingRev {
  from { transform: rotate(360deg); }
  to   { transform: rotate(0deg); }
}

/* ===== 内层发光核心（真正放图标/文字，z-index 在伪元素之上） ===== */
.fb-button-core {
  position: absolute;
  inset: 6px;
  border-radius: 50%;
  z-index: 1;  /* 在 ::before / ::after 之上，能捕获事件并显示图标 */

  display: flex;
  align-items: center;
  justify-content: center;

  background:
    radial-gradient(
      circle at 50% 45%,
      rgba(255, 255, 255, 0.85) 0%,
      rgba(200, 210, 255, 0.25) 55%,
      transparent 100%
    );
  background-blend-mode: screen;

  overflow: hidden;
  pointer-events: none;  /* 事件穿透到 button 本身 */

  /* 核心呼吸微脉冲（仅 transform + opacity，compositor 线程独立运行，不触发重绘） */
  animation: fbCorePulse 3.2s ease-in-out infinite;
}

@keyframes fbCorePulse {
  0%, 100% { transform: scale(1);    opacity: 0.85; }
  50%      { transform: scale(1.03); opacity: 1; }
}

/* ===== 顶部高光点 ===== */
.fb-button-spec {
  position: absolute;
  top: 8px;
  left: 14px;
  width: 8px;
  height: 4px;
  border-radius: 50%;
  background: rgba(255, 255, 255, 0.7);
  filter: blur(1px);
  pointer-events: none;
  z-index: 2;
}

/* ===== 图标/头像 ===== */
.fb-button-icon {
  color: #0c0d24 !important;
  filter: drop-shadow(0 1px 1px rgba(255,255,255,0.4));
}

.fb-button-avatar {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 26px;
  height: 26px;
  border-radius: 50%;
  background: linear-gradient(135deg, #0f0f2e, #1a1a4e);
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  letter-spacing: 0.5px;
  line-height: 1;
  box-shadow:
    inset 0 0 0 1px rgba(106, 92, 255, 0.6),
    0 0 8px rgba(45, 212, 191, 0.35);
}

/* ===== 在线状态点（移除：发光球本体就是"在线"，用呼吸脉冲表达） ===== */

/* ===== hover：能量充能（光晕+conic加速+亮度+尺寸+微震） ===== */
.fb-button:hover:not(.fb-button--hidden):not(.fb-button--dragging) {
  transform: scale(1.08);
  cursor: grab;

  box-shadow:
    0 0 0 1px rgba(106, 92, 255, 0.85),
    0 0 28px rgba(106, 92, 255, 0.75),
    0 0 72px rgba(45, 212, 191, 0.55),
    0 0 120px rgba(255, 62, 165, 0.35),
    0 8px 32px rgba(0, 0, 0, 0.6);
}

.fb-button:hover:not(.fb-button--hidden):not(.fb-button--dragging)::after {
  animation-duration: 3s;  /* conic 加速 */
  opacity: 1;
}

.fb-button:hover:not(.fb-button--hidden):not(.fb-button--dragging)::before {
  filter: brightness(1.25);
}

/* ===== active：按压缩放 + 光晕集中 ===== */
.fb-button:active:not(.fb-button--hidden):not(.fb-button--dragging) {
  cursor: grabbing;
  transform: scale(0.93);

  box-shadow:
    0 0 0 1px rgba(106, 92, 255, 1),
    0 0 16px rgba(106, 92, 255, 0.9),
    0 0 36px rgba(45, 212, 191, 0.6),
    0 4px 12px rgba(0, 0, 0, 0.7);
}

/* ===== active（菜单打开）：锁定状态光环 ===== */
.fb-button--active:not(.fb-button--hidden) {
  box-shadow:
    0 0 0 2px rgba(106, 92, 255, 0.9),
    0 0 24px rgba(106, 92, 255, 0.8),
    0 0 56px rgba(45, 212, 191, 0.5),
    0 0 90px rgba(255, 62, 165, 0.3),
    0 6px 28px rgba(0, 0, 0, 0.65);
}

.fb-button--active:not(.fb-button--hidden)::after {
  animation-duration: 4s;
  opacity: 1;
}

/* ===== 拖拽中：禁用过渡 + 锁定光晕 ===== */
.fb-button--dragging {
  transition: none !important;
  cursor: grabbing;
  box-shadow:
    0 0 0 2px rgba(255, 255, 255, 0.3),
    0 0 32px rgba(106, 92, 255, 0.7),
    0 0 64px rgba(45, 212, 191, 0.45),
    0 14px 40px rgba(0, 0, 0, 0.75);
}

.fb-button--dragging::before { filter: brightness(1.1); }
.fb-button--dragging::after  { animation-duration: 2.5s; }

/* ===== hidden 态：缩小为圆形发光小圆点（始终圆形 50%） ===== */
.fb-button--hidden {
  width: 24px;
  height: 24px;
  border-radius: 50%;

  box-shadow:
    0 0 0 1px rgba(106, 92, 255, 0.55),
    0 0 10px rgba(106, 92, 255, 0.7),
    0 0 24px rgba(45, 212, 191, 0.35),
    0 3px 10px rgba(0, 0, 0, 0.5);
}

.fb-button--hidden::before {
  animation-duration: 10s;  /* 慢速流光 */
  filter: brightness(0.9);
}

.fb-button--hidden::after {
  animation-duration: 8s;
  opacity: 0.6;
  inset: -2px;
}

.fb-button--hidden .fb-button-core {
  inset: 4px;
  animation-duration: 5s;
}

.fb-button--hidden .fb-button-icon { opacity: 0; transition: opacity 0.25s ease; }
.fb-button--hidden .fb-button-spec { opacity: 0; transition: opacity 0.25s ease; }

.fb-button--hidden:hover,
.fb-button--hidden:active {
  width: 28px;
  height: 28px;
  box-shadow:
    0 0 0 1px rgba(106, 92, 255, 0.85),
    0 0 16px rgba(106, 92, 255, 0.9),
    0 0 32px rgba(45, 212, 191, 0.55);
}

/* hidden 态触摸/悬停时内部伪元素同步稍微放大 */
.fb-button--hidden:hover::before,
.fb-button--hidden:active::before { filter: brightness(1.15); }

.fb-button--hidden:hover::after,
.fb-button--hidden:active::after { opacity: 0.9; }

.fb-button--hidden:active {
  transform: scale(0.95);  /* 触摸即时按压反馈 */
}

/* hidden + 左右吸附的轻方向性光晕（弱提示） */
.fb-button--hidden.fb-button--right { box-shadow: -2px 0 12px rgba(106,92,255,0.5), 0 0 12px rgba(45,212,191,0.4); }
.fb-button--hidden.fb-button--left  { box-shadow: 2px 0 12px rgba(106,92,255,0.5), 0 0 12px rgba(45,212,191,0.4); }

/* ===== 遮罩层 ===== */
.fb-overlay {
  position: fixed;
  inset: 0;
  z-index: 10001;
  background: transparent;
}

/* ===== 弹出面板 ===== */
.fb-panel {
  position: fixed;
  z-index: 10002;
  width: 280px;

  background: rgba(20, 20, 30, 0.78);
  backdrop-filter: blur(24px) saturate(180%);
  -webkit-backdrop-filter: blur(24px) saturate(180%);

  border: 0.5px solid rgba(255, 255, 255, 0.22);
  border-radius: 20px;
  box-shadow:
    0 12px 40px rgba(0, 0, 0, 0.55),
    0 2px 6px rgba(0, 0, 0, 0.3);

  animation: fbPopIn 220ms cubic-bezier(0.34, 1.56, 0.64, 1);

  overflow: hidden;
  font-family:
    -apple-system, BlinkMacSystemFont,
    "PingFang SC", "Microsoft YaHei", sans-serif;
}

@keyframes fbPopIn {
  from {
    opacity: 0;
    transform: scale(0.92) translateY(10px);
  }
  to {
    opacity: 1;
    transform: scale(1) translateY(0);
  }
}

/* ===== 用户卡片 ===== */
.fb-user-card {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px 18px;
  border-bottom: 0.5px solid rgba(255, 255, 255, 0.1);
}

.fb-user-avatar {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: 50%;
  background: linear-gradient(135deg, rgba(102, 102, 255, 0.9), rgba(54, 207, 201, 0.7));
  color: #fff;
  font-size: 16px;
  font-weight: 600;
  flex-shrink: 0;
}

.fb-user-info {
  flex: 1;
  min-width: 0;
  overflow: hidden;
}

.fb-user-name {
  color: #fff;
  font-size: 15px;
  font-weight: 500;
  letter-spacing: 0.2px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fb-user-role {
  color: rgba(255, 255, 255, 0.55);
  font-size: 12px;
  margin-top: 2px;
}

/* ===== 菜单按钮 ===== */
.fb-menu-list {
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.fb-menu-item {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  padding: 10px 12px;

  background: transparent;
  border: none;
  border-radius: 10px;
  color: rgba(255, 255, 255, 0.85);
  font-size: 14px;
  font-weight: 400;
  text-align: left;
  cursor: pointer;

  transition: background 0.15s ease, color 0.15s ease;
}

.fb-menu-item:hover {
  background: rgba(255, 255, 255, 0.1);
  color: #fff;
}

.fb-menu-item:active {
  background: rgba(255, 255, 255, 0.18);
}

.fb-menu-chevron {
  margin-left: auto;
  color: rgba(255, 255, 255, 0.4);
  transition: transform 0.2s ease, color 0.15s ease;
}

.fb-menu-chevron--open {
  transform: rotate(90deg);
}

.fb-menu-item:hover .fb-menu-chevron {
  color: rgba(255, 255, 255, 0.65);
}

/* ===== 登录表单 ===== */
.fb-login-form {
  padding: 4px 12px 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
  border-top: 0.5px solid rgba(255, 255, 255, 0.08);
  padding-top: 12px;

  animation: fbSlideDown 200ms cubic-bezier(0.4, 0, 0.2, 1);
}

@keyframes fbSlideDown {
  from {
    opacity: 0;
    transform: translateY(-6px);
  }
  to {
    opacity: 1;
    transform: translateY(0);
  }
}

.fb-login-row .el-input__wrapper {
  background: rgba(255, 255, 255, 0.08) !important;
  border: 0.5px solid rgba(255, 255, 255, 0.15) !important;
  border-radius: 8px !important;
  box-shadow: none !important;
}

.fb-login-row .el-input__wrapper.is-focus {
  border-color: rgba(102, 102, 255, 0.8) !important;
  background: rgba(255, 255, 255, 0.12) !important;
}

.fb-login-row .el-input__inner {
  color: #fff !important;
  font-size: 13px;
}

.fb-login-row .el-input__inner::placeholder {
  color: rgba(255, 255, 255, 0.4) !important;
}

.fb-login-row .el-input__icon {
  color: rgba(255, 255, 255, 0.5) !important;
}

.fb-login-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 4px;
}

.fb-login-remember {
  color: rgba(255, 255, 255, 0.6);
  font-size: 12px;
  flex: 1;
}

.fb-login-btn {
  min-width: 68px;
  border-radius: 8px;
  font-size: 13px;
  font-weight: 500;
  background: rgba(102, 102, 255, 1) !important;
  border-color: rgba(102, 102, 255, 1) !important;
}
</style>
