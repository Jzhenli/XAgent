<template>
  <el-dialog
    :model-value="props.visible"
    :title="t('devices.pointDiscoveryTitle')"
    :width="dialogWidth"
    class="x-dialog"
    align-center
    :close-on-click-modal="false"
    @close="handleClose"
  >
    <!-- 步骤条 -->
    <div class="steps-compact mb-3">
      <div
        class="step-item"
        :class="{
          active: currentStep === STEP_CONFIG,
          completed: currentStep > STEP_CONFIG,
        }"
      >
        <div class="step-circle">1</div>
        <div class="step-text">{{ t("devices.discoveryStep1") }}</div>
      </div>
      <div
        class="step-line"
        :class="{ active: currentStep >= STEP_SEARCHING }"
      ></div>
      <div
        class="step-item"
        :class="{
          active: currentStep === STEP_SEARCHING,
          completed: currentStep > STEP_SEARCHING,
        }"
      >
        <div class="step-circle">2</div>
        <div class="step-text">{{ t("devices.pointDiscoveryStep2") }}</div>
      </div>
      <div
        class="step-line"
        :class="{ active: currentStep >= STEP_RESULT }"
      ></div>
      <div class="step-item" :class="{ active: currentStep === STEP_RESULT }">
        <div class="step-circle">3</div>
        <div class="step-text">{{ t("devices.discoveryStep3") }}</div>
      </div>
    </div>

    <!-- 配置参数 -->
    <div v-show="currentStep === STEP_CONFIG" class="step-content">
      <el-card shadow="never" class="search-config-card">
        <template #header>
          <div class="card-header">
            <span class="header-title">{{
              t("devices.objectTypeSelection")
            }}</span>
          </div>
        </template>

        <el-form label-width="80px">
          <el-form-item :label="t('devices.objectType')">
            <div class="object-type-wrapper">
              <el-select
                v-model="selectedObjectTypes"
                multiple
                clearable
                class="scada-select"
                popper-class="scada-select-dropdown"
                :placeholder="t('devices.objectTypePlaceholder')"
              >
                <el-option
                  v-for="opt in OBJECT_TYPE_OPTIONS"
                  :key="opt.value"
                  :value="opt.value"
                  :label="opt.label"
                />
              </el-select>
              <span class="object-type-hint">
                {{ t("devices.objectTypeHint") }}
              </span>
            </div>
          </el-form-item>
        </el-form>
      </el-card>
    </div>

    <!-- 搜索中 -->
    <div v-show="currentStep === STEP_SEARCHING" class="step-content">
      <el-card shadow="never" class="searching-card">
        <div class="searching-animation">
          <el-icon class="searching-icon" :size="48">
            <Search />
          </el-icon>
          <div class="searching-text">
            <h3>{{ t("devices.discoveringPoints") }}</h3>
            <p class="sub-text">{{ t("devices.discoveringPointsTip") }}</p>
            <el-progress
              :percentage="searchProgress"
              :status="searchProgress === 100 ? 'success' : undefined"
              class="progress-bar"
            />
          </div>
        </div>
      </el-card>
    </div>

    <!-- 搜索结果 -->
    <div v-show="currentStep === STEP_RESULT" class="step-content">
      <!-- 点位列表 -->
      <el-card shadow="never" class="search-result-card">
        <template #header>
          <div class="card-header">
            <div class="header-left">
              <span class="header-title">{{ t("devices.pointList") }}</span>
              <el-tag type="success">
                {{
                  t("devices.foundCount", { count: discoveredPoints.length })
                }}
              </el-tag>
              <el-tag type="primary">
                {{ t("devices.selectedCount", { count: selectedCount }) }}
              </el-tag>
            </div>
            <el-button
              type="primary"
              :icon="RefreshRight"
              @click="handleRediscover"
            >
              {{ t("devices.research") }}
            </el-button>
          </div>
        </template>

        <!-- 搜索过滤 -->
        <div v-if="discoveredPoints.length > 0" class="filter-section mb-2">
          <el-input
            v-model="filterText"
            :placeholder="t('devices.pointFilterPlaceholder')"
            clearable
            :prefix-icon="Search"
            class="filter-input"
          >
            <template #suffix>
              <el-text type="info" size="small">
                {{ filteredPoints.length }}/{{ discoveredPoints.length }}
              </el-text>
            </template>
          </el-input>
        </div>

        <!-- 空状态 -->
        <el-empty
          v-if="discoveredPoints.length === 0"
          :description="t('devices.discoveryNoPoints')"
          :image-size="80"
        >
          <el-button type="primary" @click="handleRediscover">{{
            t("devices.adjustAndResearch")
          }}</el-button>
        </el-empty>

        <!-- 搜索无结果 -->
        <el-empty
          v-else-if="filteredPoints.length === 0 && filterText"
          :description="t('devices.noMatchingPoints')"
          :image-size="80"
        >
          <el-button type="primary" @click="handleClearFilter">{{
            t("devices.clearSearch")
          }}</el-button>
        </el-empty>

        <!-- 点位表格 -->
        <el-table
          v-else
          :data="paginatedPoints"
          :row-key="
            (row: DiscoveredPoint) =>
              `${row.object_type}:${row.object_instance}`
          "
          :row-class-name="pointRowClassName"
          max-height="360"
        >
          <!-- 自定义选择列：表头全选所有过滤结果，行级独立控制 -->
          <el-table-column width="48" align="center">
            <template #header>
              <el-checkbox
                :model-value="isAllCurrentPageSelected"
                :indeterminate="isCurrentPageIndeterminate"
                @change="handleSelectAllChange"
              />
            </template>
            <template #default="{ row }">
              <el-checkbox
                :model-value="
                  selectedPointKeys.has(
                    getPointKey(row.object_type, row.object_instance),
                  )
                "
                :disabled="!isSelectableRow(row)"
                @change="(val: boolean) => handleRowSelectChange(row, val)"
              />
            </template>
          </el-table-column>
          <el-table-column prop="object_type" :label="t('devices.type')">
            
          </el-table-column>
          <el-table-column
            prop="object_instance"
            :label="t('devices.id')"
            align="center"
          />
          <el-table-column
            prop="object_name"
            :label="t('devices.name')"
          />
          <!-- <el-table-column
            prop="description"
            :label="t('devices.description')"
          /> -->
          <el-table-column
            prop="writable"
            :label="t('devices.access')"
            align="center"
          >
            <template #default="{ row }">
              <el-tag :type="row.writable ? 'success' : 'info'">
                {{ row.writable ? t("common.write") : t("common.read") }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="t('common.status')" align="center">
            <template #default="{ row }">
              <el-tag
                v-if="isExistingRow(row)"
                type="warning"
                size="small"
                effect="plain"
              >
                {{ t("devices.alreadyAdded") }}
              </el-tag>
              <el-tag
                v-else
                type="success"
                size="small"
                effect="plain"
              >
                {{ t("devices.availableToAdd") }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>

        <!-- 分页控件：超过一页时显示 -->
        <el-pagination
          v-if="filteredPoints.length > pageSize"
          v-model:current-page="currentPage"
          v-model:page-size="pageSize"
          :page-sizes="[20, 50, 100, 200]"
          :total="filteredPoints.length"
          layout="total, sizes, prev, pager, next, jumper"
          class="point-discovery-pagination"
          background
        />
      </el-card>
    </div>

    <!-- 底部操作按钮 -->
    <template #footer>
      <!-- 配置步骤 -->
      <template v-if="currentStep === STEP_CONFIG">
        <el-button @click="handleClose">{{ t("common.cancel") }}</el-button>
        <el-button
          type="primary"
          :icon="Search"
          :loading="searching"
          @click="handleDiscoverPoints"
        >
          {{ t("devices.startPointDiscovery") }}
        </el-button>
      </template>

      <!-- 搜索中步骤 -->
      <template v-else-if="currentStep === STEP_SEARCHING">
        <el-button @click="handleClose" :disabled="searching">{{
          t("common.cancel")
        }}</el-button>
        <el-button type="primary" :loading="true">{{
          t("devices.searching")
        }}</el-button>
      </template>

      <!-- 结果步骤 -->
      <template v-else-if="currentStep === STEP_RESULT">
        <el-button @click="handleClose">{{ t("common.close") }}</el-button>
        <el-button
          :icon="Edit"
          @click="handleBatchEdit"
          :disabled="selectedCount === 0"
        >
          {{ t("devices.batchEditWithCount", { count: selectedCount }) }}
        </el-button>
        <el-button
          type="primary"
          :icon="CircleCheck"
          @click="handleBatchAdd"
          :loading="batchAdding"
          :disabled="selectedCount === 0"
        >
          {{ t("devices.batchAddSelected", { count: selectedCount }) }}
        </el-button>
      </template>
    </template>
  </el-dialog>

  <!-- 批量编辑对话框 -->
  <el-dialog
    v-model="showBatchEditDialog"
    :title="t('devices.batchEdit')"
    width="min(420px, 92vw)"
    class="x-dialog batch-edit-dialog"
    align-center
    :close-on-click-modal="false"
  >
    <!-- 提示信息条 -->
    <div class="batch-edit-hint-bar">
      <el-icon :size="16" class="hint-icon"><InfoFilled /></el-icon>
      <span>{{ t("devices.batchEditHint", { count: selectedCount }) }}</span>
    </div>

    <el-form :model="batchEditForm" label-width="90px" class="batch-edit-form">
      <el-form-item :label="t('devices.unit')">
        <el-input
          v-model="batchEditForm.unit"
          :placeholder="t('devices.pointDialog.unitPlaceholder')"
          clearable
        />
      </el-form-item>
      <el-form-item :label="t('devices.scaleFactor')">
        <el-input-number
          v-model="batchEditForm.scale"
          :precision="2"
          :step="0.1"
          clearable
        />
      </el-form-item>
      <el-form-item :label="t('devices.offset')">
        <el-input-number
          v-model="batchEditForm.offset"
          :precision="2"
          :step="0.1"
          clearable
        />
      </el-form-item>
      <!-- <el-form-item :label="t('devices.highAlarm')">
        <el-input-number v-model="batchEditForm.alarm_high" clearable />
      </el-form-item>
      <el-form-item :label="t('devices.lowAlarm')">
        <el-input-number v-model="batchEditForm.alarm_low" clearable />
      </el-form-item> -->
    </el-form>

    <template #footer>
      <el-button @click="showBatchEditDialog = false">{{
        t("common.cancel")
      }}</el-button>
      <el-button type="primary" @click="handleBatchEditConfirm">{{
        t("common.apply")
      }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from "vue";
import { useI18n } from "vue-i18n";
import { ElMessage, ElMessageBox } from "element-plus";
import {
  Search,
  RefreshRight,
  Edit,
  CircleCheck,
  InfoFilled,
} from "@element-plus/icons-vue";
import { deviceApi } from "@/api/devices";
import type {
  DiscoveredPoint,
  PointConfig,
} from "@/api/types";

interface Props {
  deviceAsset: string;
  visible: boolean;
}

interface Emits {
  (e: "close"): void;
  (e: "success"): void;
}

/** 响应式对话框宽度配置项 */
interface DialogWidthEntry {
  max: number;
  width: string;
}

/** 批量编辑表单数据结构 */
interface BatchEditForm {
  unit: string;
  scale: number | null;
  offset: number | null;
  alarm_high: number | null;
  alarm_low: number | null;
}

/**
 * 从异常对象中提取后端返回的错误详情
 * 优先使用后端 response.data.detail，其次使用 message，最后回退到通用错误提示
 */
function getErrorDetail(error: unknown, fallback: string): string {
  const err = error as {
    response?: { data?: { detail?: string } };
    message?: string;
  };
  return err?.response?.data?.detail || err?.message || fallback;
}

const props = defineProps<Props>();
const emit = defineEmits<Emits>();
const { t } = useI18n();

// ========== 步骤常量 ==========
const STEP_CONFIG = 0; // 配置参数
const STEP_SEARCHING = 1; // 搜索中
const STEP_RESULT = 2; // 搜索结果

// 当前步骤
const currentStep = ref(STEP_CONFIG);

// ========== 响应式对话框宽度 ==========

/** 根据屏幕宽度动态调整对话框宽度，适配移动端到 4K 屏 */
const DIALOG_WIDTH_MAP: DialogWidthEntry[] = [
  { max: 768, width: "550px" },
  { max: 1024, width: "600px" },
  { max: 1440, width: "650px" },
  { max: Infinity, width: "900px" },
];

const screenWidth = ref(window.innerWidth);

const dialogWidth = computed(() => {
  return (
    DIALOG_WIDTH_MAP.find((item) => screenWidth.value < item.max)?.width ??
    "700px"
  );
});

/** resize 节流，避免频繁触发重渲染 */
let resizeRafId: number | null = null;

function onWindowResize() {
  if (resizeRafId) return;
  resizeRafId = requestAnimationFrame(() => {
    screenWidth.value = window.innerWidth;
    resizeRafId = null;
  });
}

onMounted(() => {
  window.addEventListener("resize", onWindowResize);
});

onUnmounted(() => {
  window.removeEventListener("resize", onWindowResize);
  if (resizeRafId) {
    cancelAnimationFrame(resizeRafId);
    resizeRafId = null;
  }
  if (progressTimer) {
    clearInterval(progressTimer);
    progressTimer = null;
  }
});

// ========== 搜索状态 ==========

/** 对象类型下拉选项（多选下拉：不选即搜所有类型） */
const OBJECT_TYPE_OPTIONS = [
  { value: "analogInput", label: "AI" },
  { value: "analogOutput", label: "AO" },
  { value: "analogValue", label: "AV" },
  { value: "binaryInput", label: "BI" },
  { value: "binaryOutput", label: "BO" },
  { value: "binaryValue", label: "BV" },
  { value: "multiStateInput", label: "MI" },
  { value: "multiStateOutput", label: "MO" },
  { value: "multiStateValue", label: "MV" },
  { value: "integerValue", label: "IV" },
  { value: "positiveIntegerValue", label: "PIV" },
  { value: "accumulator", label: "ACC" },
];

/** 默认选中前 9 种常用类型（analog* 3 + binary* 3 + multiState* 3） */
const DEFAULT_OBJECT_TYPES = OBJECT_TYPE_OPTIONS.slice(0, 9).map((o) => o.value);
const selectedObjectTypes = ref<string[]>(DEFAULT_OBJECT_TYPES);
const searching = ref(false);
const searchProgress = ref(0);
const discoveredPoints = ref<DiscoveredPoint[]>([]);

/** 进度模拟定时器，搜索完成或异常时需清理以避免内存泄漏 */
let progressTimer: ReturnType<typeof setInterval> | null = null;

// ========== 分页状态 ==========

/** 当前页码 */
const currentPage = ref(1);
/** 每页条数 */
const pageSize = ref(50);

// ========== 点位选择 ==========

/** 全局选中点位 key 集合（object_type:object_instance），Vue 3 ref<Set> mutation 不触发响应式，每次 add/delete 后需手动赋值新实例 */
const selectedPointKeys = ref<Set<string>>(new Set());

/** 设备上已存在的点位（发现前拉取，用于对比） */
const existingDevicePoints = ref<PointConfig[]>([]);

/** 生成点位唯一标识 key */
const getPointKey = (type: string, instance: number | string): string =>
  `${type}:${instance}`;

/** 已存在点位 key 集合（Set，O(1) 查询） */
const existingPointKeys = computed(() =>
  new Set(
    existingDevicePoints.value.map((p) =>
      getPointKey(
        (p.config?.object_type as string) || "",
        (p.config?.object_instance as number) || 0,
      ),
    ),
  ),
);

/** 判断某发现点位是否已在设备上存在 */
const isExistingRow = (row: DiscoveredPoint): boolean =>
  existingPointKeys.value.has(
    getPointKey(row.object_type, row.object_instance),
  );

/** selection 列 selectable：已存在的点位不可勾选 */
const isSelectableRow = (row: DiscoveredPoint): boolean => !isExistingRow(row);

/** 行 class：已存在点位置灰 */
const pointRowClassName = ({ row }: { row: DiscoveredPoint }): string =>
  isExistingRow(row) ? "existing-point-row" : "";

// ========== 搜索过滤 ==========

const filterText = ref("");

/** 根据关键字过滤点位，匹配名称、描述、类型和实例编号 */
const filteredPoints = computed(() => {
  if (!filterText.value) {
    return discoveredPoints.value;
  }
  const searchText = filterText.value.toLowerCase();
  return discoveredPoints.value.filter(
    (point) =>
      point.object_name?.toLowerCase().includes(searchText) ||
      point.description?.toLowerCase().includes(searchText) ||
      point.object_type?.toLowerCase().includes(searchText) ||
      point.object_instance?.toString().includes(searchText),
  );
});

/** 分页后的数据切片（传给 el-table） */
const paginatedPoints = computed(() => {
  const start = (currentPage.value - 1) * pageSize.value;
  return filteredPoints.value.slice(start, start + pageSize.value);
});

/** 所有过滤结果中可选的点位（排除已存在的） */
const selectableAllPoints = computed(() =>
  filteredPoints.value.filter((p) => !isExistingRow(p)),
);

/** 所有选中点位对象（用于批量操作） */
const selectedPoints = computed<DiscoveredPoint[]>(() => {
  const keySet = selectedPointKeys.value;
  return filteredPoints.value.filter((p) =>
    keySet.has(getPointKey(p.object_type, p.object_instance)),
  );
});

// ========== 自定义全选状态 ==========

/** 当前页是否全选（排除不可选项后全部选中） */
const isAllCurrentPageSelected = computed(() => {
  const selectableCurrent = paginatedPoints.value.filter(
    (p) => !isExistingRow(p),
  );
  if (selectableCurrent.length === 0) return false;
  return selectableCurrent.every((p) =>
    selectedPointKeys.value.has(
      getPointKey(p.object_type, p.object_instance),
    ),
  );
});

/** 当前页是否为半选状态 */
const isCurrentPageIndeterminate = computed(() => {
  const selectableCurrent = paginatedPoints.value.filter(
    (p) => !isExistingRow(p),
  );
  if (selectableCurrent.length === 0) return false;
  const selected = selectableCurrent.filter((p) =>
    selectedPointKeys.value.has(
      getPointKey(p.object_type, p.object_instance),
    ),
  ).length;
  return selected > 0 && selected < selectableCurrent.length;
});

// ========== Set 响应式辅助 ==========

/**
 * 向全局选中集合添加一个 key，并触发 Vue 响应式更新
 */
function addSelectedKey(key: string): void {
  selectedPointKeys.value.add(key);
  selectedPointKeys.value = new Set(selectedPointKeys.value);
}

/**
 * 从全局选中集合移除一个 key，并触发 Vue 响应式更新
 */
function removeSelectedKey(key: string): void {
  selectedPointKeys.value.delete(key);
  selectedPointKeys.value = new Set(selectedPointKeys.value);
}

/**
 * 重置全局选中集合为空，并触发 Vue 响应式更新
 */
function clearSelectedKeys(): void {
  selectedPointKeys.value = new Set();
}

// ========== 批量编辑表单 ==========

const showBatchEditDialog = ref(false);

/** 批量添加/删除请求进行中 */
const batchAdding = ref(false);

const batchEditForm = ref<BatchEditForm>({
  unit: "",
  scale: null,
  offset: null,
  alarm_high: null,
  alarm_low: null,
});

// ========== 计算属性 ==========

/** 已选中的点位数量 */
const selectedCount = computed(() => selectedPointKeys.value.size);

// ========== 事件处理 ==========

/** 表头全选/取消全选（操作所有过滤结果中的可选行） */
const handleSelectAllChange = (checked: boolean) => {
  if (checked) {
    selectableAllPoints.value.forEach((p) => {
      addSelectedKey(getPointKey(p.object_type, p.object_instance));
    });
  } else {
    selectableAllPoints.value.forEach((p) => {
      removeSelectedKey(getPointKey(p.object_type, p.object_instance));
    });
  }
};

/**
 * 单行 checkbox 变化处理
 */
const handleRowSelectChange = (row: DiscoveredPoint, checked: boolean) => {
  if (!isSelectableRow(row)) return;
  const key = getPointKey(row.object_type, row.object_instance);
  if (checked) {
    addSelectedKey(key);
  } else {
    removeSelectedKey(key);
  }
};

/** 清空搜索过滤条件 */
const handleClearFilter = () => {
  filterText.value = "";
};

// ========== watch 监听 ==========

/** 搜索词变化重置页码 */
watch(filterText, () => {
  currentPage.value = 1;
});

/** 搜索结果变化重置页码和选中 */
watch(discoveredPoints, () => {
  currentPage.value = 1;
  clearSelectedKeys();
});

// ========== 点位发现 ==========

/**
 * 执行点位发现
 * 向后端发送发现请求，期间显示进度动画，完成后展示结果列表
 */
const handleDiscoverPoints = async () => {
  if (searching.value) return;

  if (!props.deviceAsset) {
    ElMessage.warning(t("devices.pleaseSelectDevice"));
    return;
  }

  // 切换到搜索中步骤，清理上次结果
  currentStep.value = STEP_SEARCHING;
  searching.value = true;
  searchProgress.value = 0;
  discoveredPoints.value = [];
  clearSelectedKeys();
  existingDevicePoints.value = [];
  currentPage.value = 1;

  // 记录开始时间，用于确保搜索动画最少显示 1.5 秒，避免闪烁
  const startTime = Date.now();
  const minDisplayTime = 1500;

  try {
    // 并行：拉取设备已有点位 + 启动进度模拟
    const existingPointsPromise = deviceApi.listPoints(props.deviceAsset);

    progressTimer = setInterval(() => {
      if (searchProgress.value < 90) {
        searchProgress.value += 10;
      }
    }, 500);

    const [response, existingPoints] = await Promise.all([
      deviceApi.discoverPoints(props.deviceAsset, {
        object_types: selectedObjectTypes.value,
      }),
      existingPointsPromise.catch(() => []),
    ]);

    existingDevicePoints.value = existingPoints;

    searchProgress.value = 100;

    // 确保最少显示时间
    await ensureMinDisplayTime(startTime, minDisplayTime);

    if (response.success) {
      discoveredPoints.value = response.points ?? [];
      currentStep.value = STEP_RESULT;

      if (response.total === 0) {
        ElMessage.warning(t("devices.discoveryNoPointsFound"));
      } else {
        ElMessage.success(
          t("devices.discoveryFoundPoints", { count: response.total }),
        );
      }
    } else {
      ElMessage.error(t("devices.pointDiscoveryFailed"));
      currentStep.value = STEP_CONFIG;
    }
  } catch (error: unknown) {
    // 确保最少显示时间
    await ensureMinDisplayTime(startTime, minDisplayTime);

    const detail = getErrorDetail(error, t("common.unknownError"));
    ElMessage.error(t("devices.pointDiscoveryFailedWithDetail", { detail }));
    currentStep.value = STEP_CONFIG;
  } finally {
    // 清理定时器，重置搜索状态
    if (progressTimer) {
      clearInterval(progressTimer);
      progressTimer = null;
    }
    searching.value = false;
    searchProgress.value = 0;
  }
};

/** 重新搜索：重置到配置步骤，清空已发现点位和筛选条件 */
const handleRediscover = () => {
  currentStep.value = STEP_CONFIG;
  discoveredPoints.value = [];
  clearSelectedKeys();
  existingDevicePoints.value = [];
  filterText.value = "";
  currentPage.value = 1;
};

// ========== 批量操作 ==========

/** 打开批量编辑对话框，对已选点位的公共属性进行批量修改 */
const handleBatchEdit = () => {
  if (selectedPoints.value.length === 0) {
    ElMessage.warning(t("devices.pleaseSelectPointsToEdit"));
    return;
  }
  showBatchEditDialog.value = true;
};

/** 确认批量编辑：关闭对话框，编辑值将在批量添加时应用到选中点位 */
const handleBatchEditConfirm = () => {
  showBatchEditDialog.value = false;
};

/**
 * 将已选点位批量添加到设备
 * 已存在点位在表格中被禁用，不会出现在 selectedPoints 里
 */
const handleBatchAdd = async () => {
  const pointsToAdd = selectedPoints.value;

  if (pointsToAdd.length === 0) {
    ElMessage.warning(t("devices.pleaseSelectPointsToAdd"));
    return;
  }

  batchAdding.value = true;

  try {
    await ElMessageBox.confirm(
      t("devices.batchAddPointsConfirm", { count: pointsToAdd.length }),
      t("devices.batchAddConfirmTitle"),
      {
        confirmButtonText: t("common.confirm"),
        cancelButtonText: t("common.cancel"),
        type: "info",
        customClass: "x-message-box",
      },
    );

    // 单次批量请求：后端一次事务落库 + 统一重载一次插件
    const addPayload: PointConfig[] = pointsToAdd.map((point) => {
      const config: Record<string, unknown> = {
        object_type: point.object_type,
        object_instance: point.object_instance,
        writable: point.writable,
      };
      // multiState 状态文本表随 config 落库，供轮询侧翻译 value_text
      if (point.state_text && point.state_text.length > 0) {
        config.state_text = point.state_text;
      }
      if (batchEditForm.value.scale !== null)
        config.scale = batchEditForm.value.scale;
      if (batchEditForm.value.offset !== null)
        config.offset = batchEditForm.value.offset;

      const metadata: Record<string, unknown> = {};
      if (batchEditForm.value.unit) metadata.unit = batchEditForm.value.unit;
      if (batchEditForm.value.alarm_high !== null)
        metadata.alarm_high = batchEditForm.value.alarm_high;
      if (batchEditForm.value.alarm_low !== null)
        metadata.alarm_low = batchEditForm.value.alarm_low;

      return {
        name: point.object_name,
        description:
          point.description || `${point.object_type}:${point.object_instance}`,
        data_type: point.data_type,
        enabled: true,
        config,
        metadata,
        tags: [],
      };
    });

    const merged = await deviceApi.batchAddPoints(props.deviceAsset, {
      points: addPayload,
    });

    if (!merged.success) {
      ElMessage.error(merged.message || t("devices.batchAddFailed"));
      return;
    }

    const messages: string[] = [];
    let allFailed = false;

    if (merged.failed > 0) {
      const errorDetails = (merged.details || [])
        .filter((d) => d["status"] === "failed")
        .map((d) => `${d["point_name"]}: ${d["message"]}`)
        .join("; ");

      if (merged.succeeded > 0) {
        messages.push(
          t("devices.batchAddPointsPartial", {
            succeeded: merged.succeeded,
            failed: merged.failed,
          }) + (errorDetails ? ` (${errorDetails})` : ""),
        );
      } else {
        messages.push(
          t("devices.batchAddPointsAllFailed", { count: merged.failed }) +
            (errorDetails ? `: ${errorDetails}` : ""),
        );
        allFailed = true;
      }
    } else {
      messages.push(
        t("devices.batchAddPointsSuccess", { count: merged.succeeded }),
      );
    }

    const resultMessage = messages.join(" ");
    if (allFailed) {
      ElMessage.error(resultMessage);
    } else if (merged.failed > 0) {
      ElMessage.warning(resultMessage);
    } else {
      ElMessage.success(resultMessage);
    }

    if (!allFailed) {
      emit("success");
    }
    handleClose();
  } catch (error: unknown) {
    if (error !== "cancel" && error !== "close") {
      const detail = getErrorDetail(error, t("common.unknownError"));
      ElMessage.error(t("devices.batchAddFailedWithDetail", { detail }));
    }
  } finally {
    batchAdding.value = false;
  }
};

// ========== 工具函数 ==========

/**
 * 确保最少显示时间的通用工具
 * @param startTime 开始时间戳
 * @param minDuration 最少显示时长（毫秒）
 */
async function ensureMinDisplayTime(
  startTime: number,
  minDuration: number,
): Promise<void> {
  const elapsed = Date.now() - startTime;
  if (elapsed < minDuration) {
    await new Promise((resolve) => setTimeout(resolve, minDuration - elapsed));
  }
}

/** 重置批量编辑表单为初始空值 */
function resetBatchEditForm(): void {
  batchEditForm.value = {
    unit: "",
    scale: null,
    offset: null,
    alarm_high: null,
    alarm_low: null,
  };
}

// ========== 生命周期与清理 ==========

/** 关闭弹窗：重置所有内部状态，清除定时器，释放资源 */
const handleClose = () => {
  if (progressTimer) {
    clearInterval(progressTimer);
    progressTimer = null;
  }
  currentStep.value = STEP_CONFIG;
  searching.value = false;
  searchProgress.value = 0;
  discoveredPoints.value = [];
  clearSelectedKeys();
  existingDevicePoints.value = [];
  filterText.value = "";
  currentPage.value = 1;
  showBatchEditDialog.value = false;
  resetBatchEditForm();
  selectedObjectTypes.value = DEFAULT_OBJECT_TYPES;
  emit("close");
};
</script>

<style>
/* 引入 Devices 模块通用弹框样式（需 unscoped，弹框内容 teleport 到 body） */
@import "./DialogCommon.css";

/* ========== 批量编辑弹框定制 ========== */
.batch-edit-dialog .el-dialog__header {
  padding: 16px 20px !important;
  border-bottom: 1px solid var(--border-base);
}

.batch-edit-dialog .el-dialog__title {
  font-size: 16px;
  font-weight: 600;
}

.batch-edit-dialog .el-dialog__body {
  padding: 16px 20px !important;
}

.batch-edit-dialog .el-dialog__footer {
  padding: 14px 20px !important;
  border-top: 1px solid var(--border-base);
}

/* 批量编辑表单内的输入框：统一紧凑风格 */
.batch-edit-dialog .el-form-item {
  margin-bottom: 16px;
}

.batch-edit-dialog .el-form-item:last-child {
  margin-bottom: 0;
}

.batch-edit-dialog .el-input-number {
  width: 100%;
}
</style>

<style scoped>
/* ========== 批量编辑弹框 scoped 样式 ========== */
.batch-edit-hint-bar {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  margin-bottom: 16px;
  background: rgba(102, 102, 255, 0.08);
  border: 1px solid rgba(102, 102, 255, 0.2);
  border-radius: 8px;
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.5;
}

.batch-edit-hint-bar .hint-icon {
  color: var(--color-primary);
  flex-shrink: 0;
}

.batch-edit-form :deep(.el-form-item__label) {
  color: var(--text-regular);
  font-weight: 500;
  text-align: left;
}

.batch-edit-form :deep(.el-form-item__content) {
  flex: 1;
}

/* ========== 通用间距工具类 ========== */
.mb-4 {
  margin-bottom: 16px;
}

.mb-3 {
  margin-bottom: 16px;
}

.mb-2 {
  margin-bottom: 8px;
}

/* ========== 卡片容器与头部 ========== */
:deep(.el-card) {
  border-radius: 12px;
}

.search-config-card {
  background-color: rgba(255, 255, 255, 0.07);
}

.search-result-card {
  background-color: rgba(255, 255, 255, 0.07);
  min-height: 460px;
}

.search-result-card :deep(.el-table),
.search-result-card :deep(.el-table__expanded-cell),
.search-result-card :deep(.el-table th),
.search-result-card :deep(.el-table tr),
.search-result-card :deep(.el-table td) {
  background-color: transparent;
}

.search-result-card :deep(.el-table__body tr:hover > td.el-table__cell) {
  background-color: rgba(255, 255, 255, 0.1);
}

/* 已存在点位：行灰化 + 禁用 checkbox 光标 */
.search-result-card :deep(.el-table__row.existing-point-row) {
  opacity: 0.55;
}

.search-result-card :deep(.el-table__row.existing-point-row .el-checkbox) {
  cursor: not-allowed;
}

.search-result-card :deep(.el-checkbox__inner) {
  background-color: var(--bg-card);
  border-color: var(--border-base);
}

.search-result-card :deep(.el-checkbox__inner:hover),
.search-result-card :deep(.el-checkbox:hover .el-checkbox__inner),
.search-result-card :deep(.el-table__body tr:hover .el-checkbox__inner) {
  border-color: var(--color-primary);
}

.search-result-card :deep(.el-checkbox__input.is-checked .el-checkbox__inner),
.search-result-card
  :deep(.el-checkbox__input.is-indeterminate .el-checkbox__inner) {
  background-color: var(--color-primary);
  border-color: var(--color-primary);
}

.search-result-card :deep(.el-checkbox__input.is-focus .el-checkbox__inner) {
  border-color: var(--color-primary);
}

:deep(.el-card__header) {
  padding: 16px 20px;
}

:deep(.el-card__body) {
  padding: 20px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.header-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.header-left .el-tag {
  font-size: 13px;
}

/* ========== 步骤条 ========== */
.steps-compact {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 8px 0 16px;
}

.step-item {
  display: flex;
  align-items: center;
  gap: 8px;
}

.step-circle {
  width: 28px;
  height: 28px;
  border-radius: 50%;
  background: var(--border-base);
  color: var(--text-secondary);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 14px;
  font-weight: 600;
  transition: all 0.3s;
}

.step-item.active .step-circle {
  background: var(--color-primary);
  color: white;
}

.step-item.completed .step-circle {
  background: var(--color-success);
  color: white;
}

.step-text {
  font-size: 14px;
  color: var(--text-secondary);
  font-weight: 500;
  transition: all 0.3s;
}

.step-item.active .step-text {
  color: var(--color-primary);
  font-weight: 600;
}

.step-item.completed .step-text {
  color: var(--color-success);
}

.step-line {
  width: 40px;
  height: 2px;
  background: var(--border-base);
  margin: 0 10px;
  transition: all 0.3s;
}

.step-line.active {
  background: var(--color-primary);
}

/* ========== 步骤内容与搜索动画 ========== */
.step-content {
  min-height: 240px;
}

.searching-card {
  min-height: 240px;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: rgba(255, 255, 255, 0.07);
}

.searching-animation {
  text-align: center;
  padding: 24px 0;
}

.searching-icon {
  animation: pulse 2s ease-in-out infinite;
  color: var(--color-primary);
  margin-bottom: 16px;
}

.searching-text h3 {
  margin: 0 0 10px 0;
  font-size: 18px;
  font-weight: 500;
  color: var(--text-primary);
}

.searching-text .sub-text {
  margin: 0 0 10px 0;
  font-size: 14px;
  color: var(--text-regular);
}

.progress-bar {
  width: 240px;
  margin: 0 auto;
}

@keyframes pulse {
  0%,
  100% {
    transform: scale(1);
    opacity: 1;
  }
  50% {
    transform: scale(1.1);
    opacity: 0.8;
  }
}

/* ========== 表单样式 ========== */
.el-form-item {
  margin-bottom: 18px;
}

.el-form-item :deep(.el-form-item__label) {
  font-size: 14px;
  padding-right: 12px;
  line-height: 32px;
}

.el-form-item :deep(.el-form-item__content) {
  line-height: normal;
  overflow: visible;
}

.el-form-item :deep(.el-text) {
  font-size: 13px;
}

/* 多行内容的 form-item，label 顶部对齐 */
.el-form-item:has(.object-type-wrapper) :deep(.el-form-item__label) {
  line-height: 1.5;
  padding-top: 4px;
}

/* ========== 紧凑复选框组 ========== */
.object-type-wrapper {
  display: flex;
  flex-direction: column;
  width: 100%;
}

.object-type-hint {
  display: block;
  width: 100%;
  margin-top: 8px;
  font-size: 13px;
  line-height: 1.5;
  color: var(--el-text-color-secondary);
  white-space: normal;
  word-break: break-all;
  overflow: visible;
}

/* ========== 搜索过滤 ========== */
.filter-section {
  display: flex;
  align-items: center;
  gap: 12px;
}

.filter-input {
  width: 100%;
}

/* ========== el-tag 样式优化 ========== */
/* 默认标签（无类型）：中性背景，文字使用主题文字色 */
.search-result-card :deep(.el-tag:not(.el-tag--success):not(.el-tag--info)) {
  background: var(--bg-hover) !important;
  border-color: transparent !important;
  color: var(--text-regular) !important;
}

/* 有类型标签：纯色背景 + 白色文字，自动适配深浅色 */
.search-result-card :deep(.el-tag--success) {
  background: var(--color-success-light) !important;
  border-color: transparent !important;
  color: rgba(255, 255, 255, 1) !important;
}

.search-result-card :deep(.el-tag--info) {
  background: var(--el-color-info-light-3) !important;
  border-color: transparent !important;
  color: rgba(255, 255, 255, 1) !important;
}

/* ========== 表格样式 ========== */
.el-table {
  font-size: 14px;
}

.el-table :deep(.el-table__row) {
  height: auto;
}

.el-table th {
  font-size: 14px;
  font-weight: 600;
}

.el-table td {
  padding: 8px 0;
}

/* 单元格强制换行，避免省略号，支持多行文本自动撑开 */
.search-result-card :deep(.el-table__cell .cell) {
  white-space: normal !important;
  word-break: break-word;
  line-height: 1.5;
  max-height: none !important;
  -webkit-line-clamp: unset !important;
  line-clamp: unset !important;
  display: block !important;
}

/* ========== 分页控件样式 ========== */
.point-discovery-pagination {
  display: flex;
  justify-content: flex-end;
  padding-top: 12px;
  gap: 4px;
}

.point-discovery-pagination :deep(.el-pagination__sizes),
.point-discovery-pagination :deep(.el-pagination__total),
.point-discovery-pagination :deep(.el-pagination__jump),
.point-discovery-pagination :deep(.el-pagination__btn),
.point-discovery-pagination :deep(.el-pager li) {
  background-color: var(--bg-card);
}

/* ========== 空状态样式 ========== */
.el-empty {
  padding: 20px 0;
}

:deep(.el-empty__description p) {
  font-size: 14px;
  color: var(--text-secondary);
}

/* ========== 响应式适配 ========== */
@media (max-width: 767px) {
  .search-result-card :deep(.el-table) {
    max-height: 260px !important;
  }

  .step-content {
    min-height: 200px !important;
  }

  .el-form-item {
    margin-bottom: 14px;
  }

  .step-circle {
    width: 24px;
    height: 24px;
    font-size: 12px;
  }

  .step-text {
    font-size: 12px;
  }

  .step-line {
    width: 24px;
    margin: 0 6px;
  }
}

@media (min-width: 768px) and (max-width: 1023px) {
  .search-result-card :deep(.el-table) {
    max-height: 300px !important;
  }

  .step-circle {
    width: 26px;
    height: 26px;
    font-size: 13px;
  }

  .step-text {
    font-size: 13px;
  }

  .el-form-item :deep(.el-form-item__label) {
    font-size: 14px;
    padding-right: 10px;
  }
}

@media (min-width: 1024px) and (max-width: 1439px) {
  .search-result-card :deep(.el-table) {
    max-height: 340px !important;
    font-size: 14px;
  }

  .el-table :deep(.el-table__row) {
    height: 46px;
  }

  .step-circle {
    width: 28px;
    height: 28px;
    font-size: 14px;
  }

  .step-text {
    font-size: 14px;
  }

  .header-title {
    font-size: 15px;
  }

  .el-form-item {
    margin-bottom: 18px;
  }
}

@media (min-width: 1440px) {
  .search-result-card :deep(.el-table) {
    max-height: 380px !important;
    font-size: 14px;
  }

  .el-table :deep(.el-table__row) {
    height: 48px;
  }

  .el-table th {
    font-size: 14px;
  }

  .step-circle {
    width: 30px;
    height: 30px;
    font-size: 15px;
  }

  .step-text {
    font-size: 15px;
  }

  .header-title {
    font-size: 16px;
  }

  .el-form-item {
    margin-bottom: 20px;
  }

  .el-form-item :deep(.el-form-item__label) {
    font-size: 15px;
    padding-right: 14px;
  }
}
</style>
