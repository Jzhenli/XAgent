<template>
  <div class="settings-container">
    <SettingsNav v-model:active-menu="activeMenu" :compact="useCompactLayout" />

    <div class="settings-content">
      <GeneralConfig
        v-if="activeMenu === 'general'"
        :system-config="systemConfig"
        :config-loading="configLoading"
        @save="handleSave"
      />

      <LogViewer v-if="activeMenu === 'logs'" />

      <BackupPanel v-if="activeMenu === 'backup'" />

      <UserManagement v-if="activeMenu === 'users'" />

      <PermissionMatrix v-if="activeMenu === 'permissions'" />

      
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, computed } from "vue";
import { useRoute } from "vue-router";
import { useI18n } from "vue-i18n";
import { useResponsive } from "@/utils/useResponsive";
import { useUserStore } from "@/stores/users";
import { useGeneralConfig } from "./composables/useGeneralConfig";
import SettingsNav from "./components/SettingsNav.vue";
import GeneralConfig from "./components/GeneralConfig.vue";
import LogViewer from "./components/LogViewer.vue";
import BackupPanel from "./components/BackupPanel.vue";
import UserManagement from "./components/UserManagement.vue";
import PermissionMatrix from "./components/PermissionMatrix.vue";
import { useVisualizationConfig } from "./composables/useVisualizationConfig";

const { t } = useI18n();

const route = useRoute();

const { isTablet, isMobile, isMediumTablet, width } = useResponsive();

const useCompactLayout = computed(() => {
  if (isMobile.value) return true;
  if (isTablet.value) return true;
  if (isMediumTablet.value) return true;
  if (width.value <= 1366) return true;
  return false;
});

const VALID_MENUS = ["general", "logs", "backup", "users", "permissions"] as const;
type SettingsMenu = typeof VALID_MENUS[number];

const initialMenu: SettingsMenu =
  typeof route.query.tab === "string" && VALID_MENUS.includes(route.query.tab as SettingsMenu)
    ? (route.query.tab as SettingsMenu)
    : "general";

const activeMenu = ref<SettingsMenu>(initialMenu);

const userStore = useUserStore();

const { systemConfig, configLoading, loadSystemConfig, handleSave } =
  useGeneralConfig();

const { loadVisualizationConfig } = useVisualizationConfig();

onMounted(async () => {
  userStore.restoreSession();
  await Promise.all([
    userStore.fetchUsers(),
    userStore.fetchRoles(),
    userStore.fetchPermissionMatrix(),
    loadSystemConfig(),
    loadVisualizationConfig(),
  ]);
});
</script>

<style scoped>
.settings-container {
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 12px;
  border-radius: 8px;
  /* 100px = 顶部 el-header(60px) + el-main 上下内边距(20px * 2) */
  min-height: calc(100vh - 100px);
}

@media (min-width: 1025px) {
  .settings-container {
    flex-direction: row;
  }
}

.settings-content {
  flex: 1;
  padding: 24px;
  overflow-x: auto;
  min-width: 0;
  background: var(--bg-card);
  border-radius: 16px;
}

@media (max-width: 1024px) {
  .settings-content {
    padding: 16px;
  }
}

@media (max-width: 768px) {
  .settings-content {
    padding: 12px;
  }
}

@media (max-height: 700px) {
  .settings-content {
    padding: 12px;
  }
}

@media (min-width: 1025px) and (max-width: 1366px) {
  .settings-container {
    flex-direction: column;
  }

  .settings-content {
    padding: 16px;
    overflow-x: auto;
  }
}
</style>
