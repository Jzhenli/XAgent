import { ref, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { useUserStore } from '@/stores/users'

type ErrorLike = { response?: { data?: { detail?: string } } }

export function usePermissionMatrix() {
  const { t } = useI18n()
  const userStore = useUserStore()

  /** 过滤掉 admin，权限编辑只允许配置 operator / viewer 等角色 */
  const filteredRoles = computed(() =>
    (userStore.permissionMatrix?.roles || []).filter(r => r.name !== 'admin')
  )

  const activePermissionRole = ref(
    filteredRoles.value.length ? filteredRoles.value[0].name : ''
  )
  const permissionEditData = ref<Record<string, Record<string, boolean>>>({})
  const isEditingPermissions = ref(false)

  const RESOURCE_LABELS = computed<Record<string, string>>(() => ({
    dashboard: t('settings.resources.dashboard'),
    devices: t('settings.resources.devices'),
    rules: t('settings.resources.rules'),
    alerts: t('settings.resources.alerts'),
    scada: t('settings.resources.scada'),
    settings: t('settings.resources.settings'),
    users: t('settings.resources.users'),
    logs: t('settings.resources.logs'),
    backup: t('settings.resources.backup'),
    control: t('settings.resources.control'),
  }))

  const ACTION_LABELS = computed<Record<string, string>>(() => ({
    view: t('settings.actions.view'),
    create: t('settings.actions.create'),
    update: t('settings.actions.update'),
    delete: t('settings.actions.delete'),
  }))

  /**
   * 锁定矩阵：这些 (resource, action) 组合在编辑模式下不允许修改。
   * dashboard 只有 view 有权限场景，create/update/delete 为占位；
   * logs 是纯只读模块，create/update/delete 为占位；
   * alerts 由规则自动产生，不允许角色直接创建；
   * settings 是单体，不允许创建/删除类型的动作。
   */
  const LOCKED_CELLS: Record<string, Set<string>> = {
    dashboard: new Set(['create', 'update', 'delete']),
    alerts: new Set(['create']),
    settings: new Set(['create', 'delete']),
    logs: new Set(['create', 'update', 'delete']),
  }

  function isCellLocked(resource: string, action: string): boolean {
    return LOCKED_CELLS[resource]?.has(action) ?? false
  }

  const currentRolePermissions = computed(() => {
    if (!activePermissionRole.value || !userStore.permissionMatrix) return null
    return userStore.permissionMatrix.roles.find(r => r.name === activePermissionRole.value)
  })

  function startEditPermissions() {
    if (!currentRolePermissions.value) return
    permissionEditData.value = JSON.parse(JSON.stringify(currentRolePermissions.value.permissions))
    isEditingPermissions.value = true
  }

  function cancelEditPermissions() {
    isEditingPermissions.value = false
    permissionEditData.value = {}
  }

  async function savePermissions() {
    try {
      await userStore.updatePermissionMatrix(activePermissionRole.value, permissionEditData.value)
      ElMessage.success(t('settings.permission.update_success'))
      isEditingPermissions.value = false
    } catch (e: unknown) {
      const err = e as ErrorLike
      ElMessage.error(err?.response?.data?.detail || t('settings.permission.update_failed'))
    }
  }

  function togglePermission(resource: string, action: string) {
    if (isCellLocked(resource, action)) return
    if (!permissionEditData.value[resource]) {
      permissionEditData.value[resource] = {}
    }
    permissionEditData.value[resource][action] = !permissionEditData.value[resource][action]
  }

  function selectAllForResource(resource: string) {
    if (!permissionEditData.value[resource]) {
      permissionEditData.value[resource] = {}
    }
    for (const action of (userStore.permissionMatrix?.actions || [])) {
      if (!isCellLocked(resource, action)) {
        permissionEditData.value[resource][action] = true
      }
    }
  }

  function clearAllForResource(resource: string) {
    if (!permissionEditData.value[resource]) {
      permissionEditData.value[resource] = {}
    }
    for (const action of (userStore.permissionMatrix?.actions || [])) {
      if (!isCellLocked(resource, action)) {
        permissionEditData.value[resource][action] = false
      }
    }
  }

  watch(filteredRoles, (roles) => {
    if (roles.length && !activePermissionRole.value) {
      activePermissionRole.value = roles[0].name
    }
  })

  return {
    filteredRoles,
    activePermissionRole,
    permissionEditData,
    isEditingPermissions,
    RESOURCE_LABELS,
    ACTION_LABELS,
    currentRolePermissions,
    isCellLocked,
    startEditPermissions,
    cancelEditPermissions,
    savePermissions,
    togglePermission,
    selectAllForResource,
    clearAllForResource,
  }
}