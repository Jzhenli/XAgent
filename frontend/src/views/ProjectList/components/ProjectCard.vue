<template>
  <el-card
    class="project-card"
    :class="{ 'is-edit-mode': isEditMode }"
    shadow="hover"
  >
    <div class="project-info">
      <div class="project-title-row">
        <span class="project-name">{{ displayName }}</span>
        <el-tag
          :type="project.type === 'Dashboard' ? 'info' : 'warning'"
          size="small"
          class="type-tag"
        >
          {{
            project.type === "Dashboard"
              ? $t("scada.dashboardType")
              : $t("scada.graphicType")
          }}
        </el-tag>
        <!-- 编辑模式拖拽手柄 -->
        <div v-if="isEditMode" class="drag-handle" title="拖拽排序">
          <svg viewBox="0 0 24 24" width="1em" height="1em">
            <circle cx="8" cy="6" r="1.5" fill="currentColor" />
            <circle cx="16" cy="6" r="1.5" fill="currentColor" />
            <circle cx="8" cy="12" r="1.5" fill="currentColor" />
            <circle cx="16" cy="12" r="1.5" fill="currentColor" />
            <circle cx="8" cy="18" r="1.5" fill="currentColor" />
            <circle cx="16" cy="18" r="1.5" fill="currentColor" />
          </svg>
        </div>
        <Icon
          v-if="!isEditMode"
          name="show"
          type="mono-line"
          :size="50"
          :color="{ normal: themeStore.isDark() ? 'white' : 'black' }"
          @click="$emit('preview', project)"
          class="preview-btn"
        />
      </div>
      <p class="project-desc">
        {{ project.description || $t("scada.noDescription") }}
      </p>
      <div class="project-meta">
        <span
          >{{ $t("scada.createTime") }}:
          {{ formatTime(project.createdAt) }}</span
        >
        <span
          >{{ $t("scada.updateTime") }}:
          {{ formatTime(project.updatedAt) }}</span
        >
      </div>
    </div>
    <div class="project-actions">
      <Icon
        v-if="canUpdate && !isEditMode"
        name="edit"
        type="mono-line"
        :size="24"
        :color="{ normal: themeStore.isDark() ? 'white' : 'black' }"
        @click="$emit('edit', project)"
      />
      <Icon
        v-if="canUpdate && !isEditMode"
        name="setting"
        type="mono-line"
        :size="24"
        :color="{ normal: themeStore.isDark() ? 'white' : 'black' }"
        @click="$emit('settings', project)"
      />
      <Icon
        v-if="canDelete && !isEditMode"
        name="delete"
        type="mono-line"
        :size="24"
        :color="{ normal: 'rgba(247, 111, 131, 1)' }"
        @click="$emit('delete', project.id)"
      />
    </div>
  </el-card>
</template>

<script setup lang="ts">
import { computed } from "vue";
import { Icon } from "@/icon/index";
import type { ProjectBrief } from "@/api/projects";
import { useThemeStore } from "@/stores/theme";
import { decodeName } from "../utils";

const themeStore = useThemeStore();

const props = withDefaults(
  defineProps<{
    project: ProjectBrief;
    formatTime: (timestamp: number) => string;
    canCreate?: boolean;
    canUpdate?: boolean;
    canDelete?: boolean;
    isEditMode?: boolean;
  }>(),
  {
    canCreate: true,
    canUpdate: true,
    canDelete: true,
    isEditMode: false,
  }
);

/** 解码项目名（去掉排序前缀，仅用于显示） */
const displayName = computed(() => decodeName(props.project.name));

defineEmits<{
  (e: "preview", project: ProjectBrief): void;
  (e: "edit", project: ProjectBrief): void;
  (e: "settings", project: ProjectBrief): void;
  (e: "delete", id: string): void;
}>();
</script>

<style scoped>
.project-card {
  transition: all 0.3s;
  background: var(--bg-card-s);
  border-radius: 10px;
  padding: 16px;
}

.project-info {
  margin-bottom: 16px;
}

.project-name {
  margin: 0;
  font-size: 18px;
  font-weight: 600;
  color: var(--text-primary);
}

.project-title-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
  /* 固定最小高度：预览按钮（50px）和拖拽手柄（24px）高度不同时保持卡片高度稳定 */
  min-height: 50px;
}

.type-tag {
  flex-shrink: 0;
}

.preview-btn {
  margin-left: auto;
  flex-shrink: 0;
}

.project-desc {
  margin: 0 0 12px 0;
  font-size: 14px;
  color: var(--text-secondary);
  line-height: 1.5;
  overflow: hidden;
  text-overflow: ellipsis;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  line-clamp: 2;
  -webkit-box-orient: vertical;
}

.project-meta {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--text-secondary);
}

.project-actions {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  gap: 16px;
  padding-top: 12px;
  /* 固定最小高度：编辑模式下内部 icon 全部隐藏时，容器仍保持占位，防止卡片高度塌陷 */
  min-height: 24px;
}

.project-card :deep(.el-card__body) {
  padding: 0 !important;
}

/* ========== 编辑模式视觉反馈 ========== */
.project-card.is-edit-mode {
  cursor: grab;
  border: 2px dashed var(--el-color-primary-light-5);
  background: var(--el-color-primary-light-9);
  position: relative;
  overflow: hidden;
}

.project-card.is-edit-mode:active {
  cursor: grabbing;
}

.drag-handle {
  color: var(--el-color-primary);
  flex-shrink: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 4px;
  animation: dragHandlePulse 1.5s ease-in-out infinite;
}

@keyframes dragHandlePulse {
  0%,
  100% {
    opacity: 1;
  }
  50% {
    opacity: 0.4;
  }
}

/* ========== 暗色主题覆盖 ========== */
/* 暗色下 --el-color-primary-light-9 太亮，改用低透明度主色叠加暗色背景 */
[data-theme="dark"] .project-card.is-edit-mode {
  background: rgba(64, 158, 255, 0.08);
  border-color: rgba(64, 158, 255, 0.5);
}

/* ========== 亮色主题微调 ========== */
[data-theme="light"] .project-card.is-edit-mode {
  background: rgba(52, 152, 219, 0.04);
  border-color: rgba(52, 152, 219, 0.3);
}
</style>