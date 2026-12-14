import { ref } from 'vue'
import type { PointBinding } from '../types'

/**
 * 弹框打开选项
 */
export interface ModalOpenOptions {
  /** 当前绑定信息（用于弹框回显） */
  currentBinding: PointBinding | null
  /** 确认回调 */
  onConfirm: (binding: PointBinding | null) => void
}

/**
 * 点位绑定弹框管理 composable
 *
 * 让各个 ConfigPanel 组件可以用统一方式接入 PointBindingModal，
 * 避免每个组件重复写弹框 visible + confirm 处理逻辑。
 */
export function usePointBindingModal() {
  const visible = ref(false)
  const pendingConfirm = ref<((b: PointBinding | null) => void) | null>(null)
  const lastBinding = ref<PointBinding | null>(null)

  /** 打开弹框 */
  const open = (options: ModalOpenOptions) => {
    lastBinding.value = options.currentBinding
    pendingConfirm.value = options.onConfirm
    visible.value = true
  }

  /** 关闭弹框 */
  const close = () => {
    visible.value = false
    pendingConfirm.value = null
  }

  /** 弹框内部 emit confirm 时调用 */
  const handleConfirm = (binding: PointBinding | null) => {
    pendingConfirm.value?.(binding)
    close()
  }

  return {
    visible,
    lastBinding,
    open,
    close,
    handleConfirm
  }
}
