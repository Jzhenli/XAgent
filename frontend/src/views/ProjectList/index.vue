<template>
  <div class="project-list-container">
    <div class="header">
      <span class="header-title">{{ $t("scada.title") }}</span>
      <div class="header-actions">
        <!-- ====== 非编辑模式：所有操作按钮 ====== -->
        <template v-if="!isEditMode">
          <div
            v-if="canUpdate"
            class="btn btn-edit-mode"
            @click="enterEditMode"
          >
            <el-icon :size="16"><EditPen /></el-icon>
            <span>{{ $t("scada.enterEditMode") }}</span>
          </div>
          <div class="btn btn-preview" @click="handleStartSlideshow">
            {{ $t("scada.previewAll") }}
          </div>
          <div v-if="canCreate" class="btn btn-create" @click="openCreateDialog">
            <el-icon :size="16"><Plus /></el-icon>
            <span>{{ $t("scada.newProject") }}</span>
          </div>
          <el-dropdown
            trigger="hover"
            placement="bottom-end"
            popper-class="project-dropdown-popper"
            :teleported="false"
            @command="handleMoreCommand"
          >
            <el-icon class="more-icon" :size="32">
              <svg viewBox="0 0 24 24" width="1em" height="1em">
                <circle cx="12" cy="5" r="2" fill="currentColor" />
                <circle cx="12" cy="12" r="2" fill="currentColor" />
                <circle cx="12" cy="19" r="2" fill="currentColor" />
              </svg>
            </el-icon>
            <template #dropdown>
              <el-dropdown-menu class="project-more-menu">
                <el-dropdown-item command="refresh" class="dropdown-item-refresh">
                  <el-icon :size="18"><Refresh /></el-icon>
                  <span>{{ $t("common.refresh") }}</span>
                </el-dropdown-item>
                <el-dropdown-item
                  v-if="canCreate"
                  command="import"
                  class="dropdown-item-import"
                >
                  <el-icon :size="18"><Upload /></el-icon>
                  <span>{{ $t("common.import") }}</span>
                </el-dropdown-item>
                <el-dropdown-item command="export" class="dropdown-item-export">
                  <el-icon :size="18"><Download /></el-icon>
                  <span>{{ $t("common.export") }}</span>
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </template>

        <!-- ====== 编辑模式：只保留取消 / 完成 ====== -->
        <template v-else>
          <div class="btn btn-cancel" @click="cancelEditMode">
            <el-icon :size="16"><Close /></el-icon>
            <span>{{ $t("common.cancel") }}</span>
          </div>
          <div class="btn btn-edit-mode is-active" @click="completeEditMode">
            <el-icon :size="16"><Select /></el-icon>
            <span>{{ $t("scada.exitEditMode") }}</span>
          </div>
        </template>
      </div>
    </div>

    <div v-if="loading" class="loading-state">
      <div class="loading-content">
        <el-icon class="is-loading" :size="48"><Loading /></el-icon>
        <span class="loading-text">{{ $t("common.loading") }}</span>
      </div>
    </div>

    <div v-else-if="projects.length === 0" class="scrollable-content">
      <div class="empty-state">
        <el-empty :description="$t('scada.noProjects')"> </el-empty>
      </div>
    </div>

    <div v-else class="scrollable-content">
      <VueDraggable
        v-model="projects"
        class="project-grid"
        :class="{ 'is-edit-mode': isEditMode }"
        :animation="200"
        :disabled="!isEditMode"
        ghost-class="drag-ghost"
        chosen-class="drag-chosen"
        drag-class="drag-dragging"
        handle=".project-card"
        @end="handleDragEnd"
      >
        <ProjectCard
          v-for="project in projects"
          :key="project.id"
          :project="project"
          :format-time="formatTime"
          :can-create="canCreate"
          :can-update="canUpdate"
          :can-delete="canDelete"
          :is-edit-mode="isEditMode"
          @preview="handlePreview"
          @edit="handleEdit"
          @settings="openEditDialog"
          @delete="handleDelete"
        />
      </VueDraggable>
    </div>

    <CreateDialog
      v-model="showCreateDialog"
      v-model:name="dialogName"
      v-model:type="dialogType"
      v-model:description="dialogDescription"
      @create="handleCreate"
    />

    <EditDialog
      v-model="showEditDialog"
      v-model:name="dialogName"
      v-model:description="dialogDescription"
      @save="handleSaveEdit"
    />

    <ProjectSelectDialog
      v-model="showExportDialog"
      :title="$t('scada.exportDialogTitle')"
      :items="projects"
      :confirm-text="$t('scada.exportSelected')"
      :empty-text="$t('scada.noProjectsToExport')"
      @confirm="handleExportConfirm"
    />

    <ProjectSelectDialog
      v-model="showImportDialog"
      :title="$t('scada.importDialogTitle')"
      :items="parsedImportProjects"
      :confirm-text="$t('scada.importSelected')"
      :empty-text="$t('scada.noProjectsToImport')"
      :confirm-loading="importConfirmLoading"
      @confirm="handleImportConfirm"
    />

    <input
      ref="importInputRef"
      type="file"
      accept=".json,application/json"
      style="display: none"
      @change="handleImportFileChange"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from "vue";
import { useI18n } from "vue-i18n";
import { useRouter } from "vue-router";
import { ElMessage, ElMessageBox } from "element-plus";
import { VueDraggable } from "vue-draggable-plus";
import {
  Plus,
  VideoPlay,
  Refresh,
  Upload,
  Download,
  Loading,
  EditPen,
  Select,
  Close,
} from "@element-plus/icons-vue";
import { projectApi } from "@/api/projects";
import type { ProjectBrief, ProjectCreateRequest } from "@/api/projects";
import type { PanelType } from "@/views/ScadaEditor/types";
import { useUserStore } from "@/stores/users";
import ProjectCard from "./components/ProjectCard.vue";
import CreateDialog from "./components/CreateDialog.vue";
import EditDialog from "./components/EditDialog.vue";
import ProjectSelectDialog from "./components/ProjectSelectDialog.vue";
import {
  encodeName,
  decodeName,
  extractSortOrder,
  hasSortPrefix,
  getMaxSortOrder,
} from "./utils";

const { t } = useI18n();
const router = useRouter();
const userStore = useUserStore();

// ==================== 权限控制 ====================
const canCreate = computed(() => userStore.hasPermission("scada", "create"));
const canUpdate = computed(() => userStore.hasPermission("scada", "update"));
const canDelete = computed(() => userStore.hasPermission("scada", "delete"));

// 项目列表（概要，不含 data）
const projects = ref<ProjectBrief[]>([]);

// 编辑模式状态（拖拽排序专用）
const isEditMode = ref(false);
const editModeSnapshot = ref<ProjectBrief[]>([]);
const hasUnsavedChanges = ref(false);

// 加载状态
const loading = ref(false);

// 对话框状态
const showCreateDialog = ref(false);
const showEditDialog = ref(false);
const editingProjectId = ref<string | null>(null);
const showExportDialog = ref(false);
const showImportDialog = ref(false);
const parsedImportProjects = ref<ProjectCreateRequest[]>([]);
/** 导入确认按钮 loading：防止重复提交，直到并行创建 + 刷新完成 */
const importConfirmLoading = ref(false);

// 导入文件输入
const importInputRef = ref<HTMLInputElement | null>(null);

// 新建 / 编辑共享表单
const dialogName = ref("");
const dialogType = ref<PanelType>("Dashboard");
const dialogDescription = ref("");

const VALID_PROJECT_TYPES: PanelType[] = ["Dashboard", "Graphic"];

/** 项目数量上限 */
const MAX_PROJECTS = 15;

const isValidProjectType = (type: string): type is PanelType =>
  VALID_PROJECT_TYPES.includes(type as PanelType);

onMounted(() => {
  loadProjects();
});

/** 统一解析异常信息 */
const getErrorMessage = (error: unknown, fallback: string): string => {
  if (error instanceof Error) return error.message;
  if (typeof error === "string") return error;
  return fallback;
};

/** 旧数据迁移：为无排序前缀的项目按 createdAt 分配序号并批量保存 */
const migrateOldProjects = async (items: ProjectBrief[]): Promise<ProjectBrief[]> => {
  // 按 createdAt 升序排旧项目
  const sorted = [...items].sort((a, b) => a.createdAt - b.createdAt);

  // 为每个项目分配新序号并发起更新请求
  const updates = sorted.map((project, index) => {
    const actualName = decodeName(project.name);
    const newName = encodeName(actualName, index + 1);
    return projectApi.update(project.id, {
      name: newName,
      updatedAt: Date.now(),
    });
  });

  try {
    await Promise.all(updates);
    ElMessage.info("已为旧项目自动排序");
  } catch {
    ElMessage.warning("自动排序部分失败");
  }

  // 返回带排序前缀的本地数据，避免再次请求
  return sorted.map((project, index) => ({
    ...project,
    name: encodeName(decodeName(project.name), index + 1),
  }));
};

/** 从后端加载项目列表（概要，不含 data） */
const loadProjects = async (): Promise<boolean> => {
  if (loading.value) return false;

  loading.value = true;

  try {
    const res = await projectApi.listBrief();
    let items = res?.items ?? [];

    // 检查是否有旧数据（无排序前缀），需要先迁移
    const needsMigration = items.some((p) => !hasSortPrefix(p.name));
    if (needsMigration) {
      items = await migrateOldProjects(items);
    } else {
      // 正常按排序前缀排序
      items = items.sort(
        (a, b) => extractSortOrder(a.name) - extractSortOrder(b.name),
      );
    }

    projects.value = items;
    return true;
  } catch (error) {
    ElMessage.error(getErrorMessage(error, t("common.error")));
    return false;
  } finally {
    loading.value = false;
  }
};

/** 拖拽结束：仅标记有未保存变更，不立即请求后端 */
const handleDragEnd = () => {
  hasUnsavedChanges.value = true;
};

/** 统一保存排序：按当前 projects 数组顺序重新分配序号并批量更新 */
const saveSortOrder = async () => {
  const updates = projects.value
    .map((project, index) => {
      const actualName = decodeName(project.name);
      const newName = encodeName(actualName, index + 1);

      if (project.name === newName) return null;

      return {
        id: project.id,
        newName,
      };
    })
    .filter((u): u is { id: string; newName: string } => u !== null);

  if (updates.length === 0) return;

  try {
    await Promise.all(
      updates.map((u) =>
        projectApi.update(u.id, {
          name: u.newName,
          updatedAt: Date.now(),
        }),
      ),
    );
    ElMessage.success(t("scada.sortSaveSuccess"));
  } catch (error) {
    ElMessage.error(getErrorMessage(error, t("scada.sortSaveFailed")));
    // 保存失败 → 回滚到快照状态
    projects.value = [...editModeSnapshot.value];
    await loadProjects();
  }
};

/** 进入编辑模式 */
const enterEditMode = () => {
  editModeSnapshot.value = [...projects.value];
  isEditMode.value = true;
  hasUnsavedChanges.value = false;
  ElMessage.info(t("scada.editModeHint"));
};

/** 完成编辑：保存变更后退出 */
const completeEditMode = async () => {
  if (hasUnsavedChanges.value) {
    await saveSortOrder();
  }
  isEditMode.value = false;
  hasUnsavedChanges.value = false;
  editModeSnapshot.value = [];
};

/** 取消编辑：恢复快照，不保存 */
const cancelEditMode = () => {
  if (hasUnsavedChanges.value) {
    projects.value = [...editModeSnapshot.value];
  }
  isEditMode.value = false;
  hasUnsavedChanges.value = false;
  editModeSnapshot.value = [];
};

/** 重置对话框表单 */
const resetDialogForm = () => {
  dialogName.value = "";
  dialogType.value = "Dashboard";
  dialogDescription.value = "";
  editingProjectId.value = null;
};

/** 打开新建项目对话框 */
const openCreateDialog = () => {
  resetDialogForm();
  showCreateDialog.value = true;
};

/** 校验创建项目参数 */
const validateCreateParams = (): boolean => {
  if (!dialogName.value.trim()) {
    ElMessage.warning(
      t("common.pleaseEnter", { name: t("scada.projectName") }),
    );
    return false;
  }

  if (!isValidProjectType(dialogType.value)) {
    ElMessage.warning(
      t("common.pleaseSelect", { name: t("scada.projectType") }),
    );
    return false;
  }

  return true;
};

/** 创建项目 */
const handleCreate = async () => {
  if (!validateCreateParams()) return;

  if (projects.value.length >= MAX_PROJECTS) {
    ElMessage.warning(t("scada.projectLimitReached", { max: MAX_PROJECTS }));
    return;
  }

  try {
    const now = Date.now();

    // 新项目分配当前最大排序 + 1
    const maxOrder = getMaxSortOrder(projects.value.map((p) => p.name));
    const newSortOrder = maxOrder + 1;
    const encodedName = encodeName(dialogName.value.trim(), newSortOrder);

    const res = await projectApi.create({
      id: `panel-${now}`,
      name: encodedName,
      type: dialogType.value,
      description: dialogDescription.value.trim(),
      data: {},
      createdAt: now,
      updatedAt: now,
    });

    if (res) {
      ElMessage.success(t("scada.createSuccess"));
      showCreateDialog.value = false;
      resetDialogForm();
      await loadProjects();
    }
  } catch (error) {
    ElMessage.error(getErrorMessage(error, t("scada.createFailed")));
  }
};

/** 打开编辑项目对话框 */
const editingProjectRawName = ref<string>("");

const openEditDialog = (project: ProjectBrief) => {
  editingProjectId.value = project.id;
  editingProjectRawName.value = project.name;
  // 编辑时显示解码后的实际名称（去掉排序前缀）
  dialogName.value = decodeName(project.name);
  dialogDescription.value = project.description || "";
  showEditDialog.value = true;
};

/** 保存项目编辑 */
const handleSaveEdit = async () => {
  if (!editingProjectId.value) return;

  try {
    // 从原始 name 中提取原排序序号
    const originalOrder = extractSortOrder(editingProjectRawName.value);
    // 如果原始项目有排序前缀，保留原排序；否则按未处理处理
    const savedName = isFinite(originalOrder)
      ? encodeName(dialogName.value, originalOrder)
      : dialogName.value;

    const res = await projectApi.update(editingProjectId.value, {
      name: savedName,
      description: dialogDescription.value,
      updatedAt: Date.now(),
    });

    await loadProjects();

    ElMessage.success(t("common.updateSuccess"));
    showEditDialog.value = false;
    resetDialogForm();
  } catch (error) {
    ElMessage.error(getErrorMessage(error, t("common.updateFailed")));
  }
};

/** 删除项目 */
const handleDelete = async (id: string) => {
  try {
    await ElMessageBox.confirm(t("common.deleteConfirm"), t("common.tip"), {
      confirmButtonText: t("common.confirm"),
      cancelButtonText: t("common.cancel"),
      type: "warning",
      customClass: "x-message-box",
    });
  } catch {
    return;
  }

  try {
    await projectApi.delete(id);
    projects.value = projects.value.filter((p) => p.id !== id);
    ElMessage.success(t("common.deleteSuccess"));
  } catch (error) {
    ElMessage.error(getErrorMessage(error, t("common.deleteFailed")));
  }
};

/** 跳转预览 */
const handlePreview = (project: ProjectBrief) => {
  router.push({
    name: project.type === "Dashboard" ? "ScadaPreview" : "GraphicPreview",
    params: { id: project.id },
  });
};

/** 跳转编辑器 */
const handleEdit = (project: ProjectBrief) => {
  const routeName = project.type === "Dashboard" ? "ScadaEdit" : "GraphicEdit";
  router.push({ name: routeName, params: { id: project.id } });
};

/** 进入全屏轮播预览 */
const handleStartSlideshow = () => {
  router.push({ name: "VantPreview" });
};

/** 下拉菜单命令处理 */
const handleMoreCommand = (command: string) => {
  switch (command) {
    case "refresh":
      handleRefresh();
      break;
    case "import":
      triggerImport();
      break;
    case "export":
      handleExport();
      break;
  }
};

/** 刷新项目列表 */
const handleRefresh = async () => {
  const success = await loadProjects();
  if (success) {
    ElMessage.success(t("scada.refreshSuccess"));
  }
};

/** 触发导入文件选择 */
const triggerImport = () => {
  importInputRef.value?.click();
};

/** 导入文件解析结果（按 kind 判别：解析成功 / JSON 失败 / 结构无效） */
type ImportParseResult =
  | { kind: "ok"; items: unknown[] }
  | { kind: "json"; message: string }
  | { kind: "structure" };

/** 解析导入文件：JSON 解析 + 顶层结构校验 */
const parseImportFile = (text: string): ImportParseResult => {
  let parsed: unknown;
  try {
    parsed = JSON.parse(text);
  } catch (e) {
    return { kind: "json", message: getErrorMessage(e, "") };
  }

  if (Array.isArray(parsed)) {
    return { kind: "ok", items: parsed };
  }

  // 顶层可能为 null / 数字 / 字符串等，统一按结构无效处理
  if (!parsed || typeof parsed !== "object") {
    return { kind: "structure" };
  }

  const container = parsed as { projects?: unknown; data?: unknown };
  if (Array.isArray(container.projects)) {
    return { kind: "ok", items: container.projects };
  }
  if (Array.isArray(container.data)) {
    return { kind: "ok", items: container.data };
  }
  return { kind: "structure" };
};

/** 校验导入项目条目：过滤非法项，并为缺失 id 的条目生成回退 id */
const validateImportedItems = (items: unknown[]): ProjectCreateRequest[] => {
  const timestamp = Date.now();
  const valid: ProjectCreateRequest[] = [];

  items.forEach((item, index) => {
    if (!item || typeof item !== "object") return;
    const project = item as any;
    if (!project.name) return;
    if (!project.type || !isValidProjectType(project.type)) return;

    valid.push({
      id: project.id ?? `panel-import-${timestamp}-${index}`,
      name: project.name,
      type: project.type,
      description: project.description,
      data: project.data,
      createdAt: project.createdAt,
      updatedAt: project.updatedAt,
    });
  });

  return valid;
};

/** 导入项目文件（解析并打开选择弹窗） */
const handleImportFileChange = async (event: Event) => {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;

  try {
    const result = parseImportFile(await file.text());
    if (result.kind !== "ok") {
      ElMessage.error(
        result.kind === "structure"
          ? t("scada.invalidStructure")
          : t("scada.jsonParseFailed", { error: result.message }),
      );
      return;
    }

    const valid = validateImportedItems(result.items);
    if (valid.length === 0) {
      ElMessage.error(t("scada.noValidProjects"));
      return;
    }

    if (valid.length < result.items.length) {
      ElMessage.warning(
        t("scada.importPartialInvalid", {
          valid: valid.length,
          invalid: result.items.length - valid.length,
        }),
      );
    }

    parsedImportProjects.value = valid;
    showImportDialog.value = true;
  } catch (e) {
    ElMessage.error(
      t("scada.fileReadFailed", { error: getErrorMessage(e, "") }),
    );
  } finally {
    input.value = "";
  }
};

/** 确认导入选中项目（并行创建，结束后统一反馈） */
const handleImportConfirm = async (indices: number[]) => {
  const currentCount = projects.value.length;
  if (currentCount + indices.length > MAX_PROJECTS) {
    ElMessage.warning(
      t("scada.importExceedsLimit", {
        current: currentCount,
        selected: indices.length,
        max: MAX_PROJECTS,
      }),
    );
    showImportDialog.value = false;
    return;
  }

  importConfirmLoading.value = true;
  try {
    // 当前已有的最大排序序号
    const maxOrder = getMaxSortOrder(projects.value.map((p) => p.name));
    let orderCursor = maxOrder + 1;

    const requests = indices.map((i) => {
      const req = parsedImportProjects.value[i];
      // 为导入的项目分配连续排序序号，追加到现有项目之后
      return {
        ...req,
        name: encodeName(decodeName(req.name), orderCursor++),
      };
    });

    const results = await Promise.allSettled(
      requests.map((request) => projectApi.create(request)),
    );
    const success = results.filter((r) => r.status === "fulfilled").length;
    const failed = results.length - success;

    await loadProjects();

    if (failed === 0) {
      ElMessage.success(t("scada.projectsImported", { count: success }));
    } else {
      ElMessage.warning(t("scada.projectsImportPartial", { success, failed }));
    }
  } finally {
    showImportDialog.value = false;
    importConfirmLoading.value = false;
  }
};

/** 打开导出选择弹窗 */
const handleExport = () => {
  if (projects.value.length === 0) {
    ElMessage.warning(t("scada.noExportableProjects"));
    return;
  }
  showExportDialog.value = true;
};

/** 确认导出选中项目（调用完整列表接口拿到带 data 的数据，再按选中过滤） */
const handleExportConfirm = async (indices: number[]) => {
  try {
    const fullList = await projectApi.list();
    const selectedIds = new Set(indices.map((i) => projects.value[i].id));
    const selected = fullList.items.filter((p) => selectedIds.has(p.id));

    const blob = new Blob([JSON.stringify(selected, null, 2)], {
      type: "application/json",
    });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `projects-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);

    ElMessage.success(t("scada.projectsExported", { count: selected.length }));
  } catch (error) {
    ElMessage.error(getErrorMessage(error, t("common.error")));
  } finally {
    showExportDialog.value = false;
  }
};

/** 格式化时间戳为本地时间字符串 */
const formatTime = (timestamp: number) => {
  return new Date(timestamp).toLocaleString();
};
</script>

<style scoped>
.project-list-container {
  height: calc(100vh - 100px);
  background-color: var(--bg-card);
  display: flex;
  flex-direction: column;
  overflow: hidden;
  border-radius: 16px;
  backdrop-filter: blur(48px);
}

.header {
  height: 60px;
  padding: 0 18px;
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-shrink: 0;
}

.header-title {
  font-weight: bold;
  font-size: 16px;
  line-height: 24px;
  text-align: left;
  font-style: normal;
  color: var(--text-primary);
}

.header-actions {
  display: flex;
  gap: 8px;
}

.empty-state {
  border-radius: 8px;
  padding: 60px 20px;
}

.scrollable-content {
  flex: 1;
  overflow-y: auto;
  padding: 12px 18px;
}

.project-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 20px;
}

/* 拖拽视觉反馈 */
.project-grid :deep(.drag-ghost) {
  opacity: 0.5;
  background: var(--el-color-primary-light-9, rgba(102, 102, 255, 0.1));
  border: 2px dashed var(--el-color-primary);
  border-radius: 10px;
}

.project-grid :deep(.drag-chosen) {
  cursor: grabbing;
}

.project-grid :deep(.drag-dragging) {
  transform: scale(1.02);
  box-shadow: 0 12px 32px rgba(0, 0, 0, 0.2);
  z-index: 100;
}

.loading-state {
  display: flex;
  align-items: center;
  justify-content: center;
  flex: 1;
}

.loading-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  color: var(--el-color-primary);
}

.loading-text {
  font-size: 14px;
  color: var(--text-secondary);
}

.more-icon {
  cursor: pointer;
  color: var(--text-secondary);
  padding: 6px;
  border-radius: 8px;
  transition:
    color 0.2s,
    background-color 0.2s;
  outline: none;
}

.more-icon:hover {
  color: var(--el-color-primary);
  background-color: var(--el-fill-color-light);
}

:deep(.project-more-menu) {
  padding: 8px;
  border-radius: 12px;
  min-width: 120px;
  background: var(--bg-modal, #fff) !important;
  border: 1px solid var(--el-border-color-lighter);
  box-shadow:
    0 8px 24px rgba(0, 0, 0, 0.12),
    0 2px 6px rgba(0, 0, 0, 0.06);
  backdrop-filter: blur(12px);
  animation: projectDropdownFadeIn 0.2s cubic-bezier(0.4, 0, 0.2, 1);
}

@keyframes projectDropdownFadeIn {
  from {
    opacity: 0;
    transform: translateY(-8px) scale(0.96);
  }
  to {
    opacity: 1;
    transform: translateY(0) scale(1);
  }
}

:deep(.project-more-menu .el-dropdown-menu__item) {
  padding: 5px 7px;
  border-radius: 6px;
  font-size: 14px;
  font-weight: 500;
  background: transparent !important;
  color: var(--el-text-color-primary) !important;
  display: flex;
  align-items: center;
  gap: 10px;
  transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
  position: relative;
}

:deep(.project-more-menu .el-dropdown-menu__item .el-icon) {
  transition: transform 0.2s ease;
}

:deep(.project-more-menu .el-dropdown-menu__item:hover),
:deep(.project-more-menu .el-dropdown-menu__item:focus),
:deep(.project-more-menu .el-dropdown-menu__item:active) {
  background: rgba(102, 102, 255, 0.1) !important;
  color: rgba(102, 102, 255, 1) !important;
  transform: translateX(2px);
}

:deep(.project-more-menu .el-dropdown-menu__item.is-divider) {
  margin: 6px 4px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  gap: 4px;
  padding: 6px 16px;
  border-radius: 6px;
  font-size: 14px;
  font-weight: 500;
  cursor: pointer;
  transition: all 0.2s;
  border: none;
}

.btn-preview {
  background-color: rgba(0, 206, 209, 1);
  color: white;
}

.btn-preview:hover {
  background-color: rgba(0, 206, 209, 1);
}

.btn-create {
  background-color: rgba(102, 102, 255, 1);
  color: white;
}

.btn-create:hover {
  background-color: rgba(102, 102, 255, 0.9);
}

.btn-edit-mode {
  background-color: transparent;
  color: var(--text-secondary);
  border: 1px solid var(--el-border-color);
}

.btn-edit-mode:hover {
  color: var(--el-color-primary);
  border-color: var(--el-color-primary);
}

.btn-edit-mode.is-active {
  background-color: var(--el-color-primary);
  color: white;
  border-color: var(--el-color-primary);
}

.btn-cancel {
  background-color: transparent;
  color: var(--text-secondary);
  border: 1px solid var(--el-border-color);
}

.btn-cancel:hover {
  color: var(--el-color-danger);
  border-color: var(--el-color-danger);
}
</style>

<style>
@import './DialogCommon.css';

.project-dropdown-popper {
  background: transparent !important;
  border: none !important;
  box-shadow: none !important;
  padding: 0 !important;
}

.project-dropdown-popper .el-popper__arrow {
  display: none !important;
}
</style>
