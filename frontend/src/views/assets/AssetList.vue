<template>
  <div class="asset-list page-container">
    <el-card class="main-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <h3 class="page-title">资产管理</h3>
            <span class="item-count">共 {{ assetStore.total }} 条</span>
          </div>
          <div class="header-actions">
            <el-button @click="showFilterDrawer = true">
              <el-icon><Filter /></el-icon>
              筛选
            </el-button>
            <el-popover placement="bottom" :width="220" trigger="click">
              <template #reference>
                <el-button>
                  <el-icon><Setting /></el-icon>
                  字段
                </el-button>
              </template>
              <div class="column-settings">
                <div class="column-settings-header">
                  <span>列设置</span>
                  <el-button link type="primary" @click="resetToDefaults">重置</el-button>
                </div>
                <div class="column-settings-list">
                  <div
                    v-for="(col, index) in columns"
                    :key="col.key"
                    class="column-settings-item"
                    :class="{ 'is-dragging': draggingIndex === index }"
                    draggable="true"
                    @dragstart="onDragStart(index)"
                    @dragover="(e) => onDragOver(e, index)"
                    @dragend="onDragEnd"
                  >
                    <el-icon class="drag-handle"><Rank /></el-icon>
                    <el-checkbox
                      :model-value="col.visible"
                      :disabled="!canHide(index)"
                      @change="toggleColumn(index)"
                    >{{ col.label }}</el-checkbox>
                  </div>
                </div>
              </div>
            </el-popover>
            <el-dropdown v-if="has('assets:export')" trigger="click" @command="handleExport">
              <el-button type="primary" :loading="exporting" :disabled="exporting">
                <el-icon><Download /></el-icon>
                导出
                <el-icon class="el-icon--right"><ArrowDown /></el-icon>
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="filtered">
                    <el-icon><Filter /></el-icon>
                    导出筛选结果 ({{ assetStore.total }} 条)
                  </el-dropdown-item>
                  <el-dropdown-item command="all">
                    <el-icon><Download /></el-icon>
                    导出全部
                  </el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-button v-if="has('assets:import')" @click="showImportDialog = true">
              <el-icon><Upload /></el-icon>
              导入
            </el-button>
            <el-button v-if="has('assets:write')" type="primary" @click="createAsset">
              <el-icon><Plus /></el-icon>
              新增资产
            </el-button>
          </div>
        </div>
      </template>

      <!-- Quick search -->
      <div class="search-bar">
        <el-input
          v-model="assetStore.params.keyword"
          placeholder="搜索名称/编号/序列号..."
          clearable
          class="search-input"
          @clear="search"
          @keyup.enter="search"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="reset">重置</el-button>
      </div>

      <!-- Active filters tags -->
      <div v-if="hasActiveFilters" class="filter-tags">
        <el-tag v-if="assetStore.params.keyword" closable @close="clearKeyword">
          关键词: {{ assetStore.params.keyword }}
        </el-tag>
        <el-tag v-if="assetStore.params.category_id" closable @close="clearCategory">
          分类: {{ getCategoryName(assetStore.params.category_id) }}
        </el-tag>
        <el-tag v-if="assetStore.params.status" closable @close="clearStatus">
          状态: {{ statusMap[assetStore.params.status] }}
        </el-tag>
        <el-tag v-if="assetStore.params.region" closable @close="clearRegion">
          地区: {{ assetStore.params.region }}
        </el-tag>
        <el-tag v-if="assetStore.params.department_id" closable @close="clearDepartment">
          部门: {{ getDepartmentName(assetStore.params.department_id) }}
        </el-tag>
        <el-tag v-if="assetStore.params.assigned_to" closable @close="clearAssignedTo">
          使用人: {{ userMap[assetStore.params.assigned_to] || `#${assetStore.params.assigned_to}` }}
        </el-tag>
        <el-tag v-if="assetStore.params.missing" closable @close="clearMissing">
          {{ missingLabel }}
        </el-tag>
        <el-tag v-if="assetStore.params.idle_days" closable @close="clearIdleDays">
          闲置超过 {{ assetStore.params.idle_days }} 天
        </el-tag>
        <el-button text type="primary" @click="resetFilters">清除全部</el-button>
      </div>

      <!-- 批量操作工具条：勾选后出现，头部原有按钮保持可见 -->
      <div v-if="selectedAssets.length > 0" class="batch-toolbar">
        <span class="batch-info">已选 {{ selectedAssets.length }} 项</span>
        <div class="batch-actions">
          <el-button
            v-if="has('assets:delete')"
            type="danger"
            size="small"
            :loading="batchDeleting"
            :disabled="batchDeleting"
            @click="handleBatchDelete"
          >
            <el-icon><Delete /></el-icon>
            批量删除
          </el-button>
          <el-button
            v-if="has('assets:assign')"
            type="warning"
            size="small"
            :disabled="batchDeleting"
            @click="openBatchTransferDialog"
          >
            <el-icon><RefreshRight /></el-icon>
            批量转移
          </el-button>
          <el-button size="small" :disabled="batchDeleting" @click="clearSelection">取消选择</el-button>
        </div>
      </div>

      <!-- Table -->
      <el-table
        ref="tableRef"
        :data="assetStore.assets"
        v-loading="assetStore.loading"
        style="width: 100%"
        class="data-table"
        @selection-change="handleSelectionChange"
      >
        <el-table-column type="selection" width="45" />
        <template v-for="col in columns" :key="col.key">
          <el-table-column v-if="col.visible && col.key === 'name'" prop="name" label="资产名称" min-width="150">
            <template #default="{ row }">
              <router-link :to="`/assets/${row.id}`" class="asset-name-link">{{ row.name }}</router-link>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'assetCode'" prop="assetCode" label="资产编号" width="140" />
          <el-table-column v-if="col.visible && col.key === 'serialNumber'" prop="serialNumber" label="序列号" width="140">
            <template #default="{ row }">{{ dash(row.serialNumber) }}</template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'category'" prop="categoryId" label="分类" width="120">
            <template #default="{ row }">
              {{ categoryDisplay(row) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'supplier'" prop="supplierId" label="供应商" width="120">
            <template #default="{ row }">
              {{ supplierDisplay(row) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'department'" prop="departmentId" label="部门" width="120">
            <template #default="{ row }">
              {{ departmentDisplay(row) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'assignedTo'" prop="assignedTo" label="使用人" width="100">
            <template #default="{ row }">
              {{ assignedUserDisplay(row) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'status'" prop="status" label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'purchasePrice'" prop="purchasePrice" label="购买价格" width="110">
            <template #default="{ row }">
              {{ formatMoney(row.purchasePrice) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'purchaseDate'" prop="purchaseDate" label="购买日期" width="120">
            <template #default="{ row }">
              {{ row.purchaseDate ? dayjs(row.purchaseDate).format('YYYY-MM-DD') : '—' }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'warrantyExpireDate'" prop="warrantyExpireDate" label="保修到期" width="120">
            <template #default="{ row }">
              {{ row.warrantyExpireDate ? dayjs(row.warrantyExpireDate).format('YYYY-MM-DD') : '—' }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'description'" prop="description" label="备注" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">{{ dash(row.description) }}</template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'region'" prop="region" label="地区" width="120">
            <template #default="{ row }">{{ dash(row.region) }}</template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'createdAt'" prop="createdAt" label="添加时间" width="160">
            <template #default="{ row }">
              {{ dayjs(row.createdAt).format('YYYY-MM-DD HH:mm') }}
            </template>
          </el-table-column>
        </template>
        <el-table-column label="操作" min-width="120" fixed="right">
          <template #default="{ row }">
            <div class="action-btn-group">
              <span
                v-if="has('assets:write')"
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`编辑 ${row.name}`"
                @click="$router.push(`/assets/${row.id}/edit`)"
                @keydown.enter.prevent="$router.push(`/assets/${row.id}/edit`)"
              >
                <el-icon><Edit /></el-icon>
                <span>编辑</span>
              </span>
              <span
                v-if="has('assets:delete')"
                class="action-link action-link--danger"
                role="button"
                tabindex="0"
                :aria-label="`删除 ${row.name}`"
                @click="handleDelete(row.id)"
                @keydown.enter.prevent="handleDelete(row.id)"
              >
                <el-icon><Delete /></el-icon>
                <span>删除</span>
              </span>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty
            :description="hasActiveFilters ? '没有符合筛选条件的资产' : '暂无资产数据'"
            :image-size="80"
          >
            <el-button v-if="hasActiveFilters" type="primary" @click="resetFilters">清空筛选</el-button>
          </el-empty>
        </template>
      </el-table>

      <div class="pagination-wrapper">
        <el-pagination
          v-model:current-page="assetStore.params.page"
          v-model:page-size="assetStore.params.page_size"
          :total="assetStore.total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="handleSizeChange"
          @current-change="handlePageChange"
        />
      </div>
    </el-card>

    <!-- Filter Drawer -->
    <el-drawer v-model="showFilterDrawer" title="筛选条件" direction="rtl" size="300px">
      <el-form label-width="80px">
        <el-form-item label="关键词">
          <el-input v-model="tempParams.keyword" placeholder="搜索名称/编号/序列号" clearable />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="tempParams.category_id" placeholder="选择分类" clearable style="width: 100%">
            <el-option v-for="cat in flatCategories" :key="cat.id" :label="cat.name" :value="cat.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="tempParams.status" placeholder="选择状态" clearable style="width: 100%">
            <el-option label="使用中" value="in_use" />
            <el-option label="闲置" value="idle" />
            <el-option label="维护中" value="maintenance" />
            <el-option label="已退役" value="retired" />
            <el-option label="已报废" value="scrapped" />
          </el-select>
        </el-form-item>
        <el-form-item label="部门">
          <el-select v-model="tempParams.department_id" placeholder="选择部门" clearable style="width: 100%">
            <el-option v-for="dept in flatDepartments" :key="dept.id" :label="dept.name" :value="dept.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="地区">
          <el-input v-model="tempParams.region" placeholder="输入地区" clearable style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <div class="drawer-footer">
          <el-button @click="resetTempParams">重置</el-button>
          <el-button type="primary" @click="applyFilters">应用筛选</el-button>
        </div>
      </template>
    </el-drawer>

    <!-- Import Dialog -->
    <el-dialog v-model="showImportDialog" title="导入资产" width="min(92vw, 500px)" class="custom-dialog">
      <el-upload
        ref="uploadRef"
        class="upload-demo"
        drag
        :action="importUrl"
        :headers="uploadHeaders"
        :before-upload="beforeUpload"
        :on-success="handleImportSuccess"
        :on-error="handleImportError"
        :accept="IMPORT_ACCEPT"
        :auto-upload="false"
      >
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">拖拽 CSV / XLSX 文件到此处 或 <em>点击上传</em></div>
        <template #tip>
          <div class="el-upload__tip">只能上传 CSV / XLSX 文件（最大 5MB），请先下载模板</div>
          <el-button size="small" type="primary" @click="downloadTemplate">下载模板</el-button>
        </template>
      </el-upload>
      <template #footer>
        <el-button type="primary" :loading="importing" :disabled="importing" @click="submitImport">确定导入</el-button>
        <el-button :disabled="importing" @click="showImportDialog = false">取消</el-button>
      </template>
    </el-dialog>
  </div>

  <!-- Batch Transfer Dialog -->
  <el-dialog v-model="showBatchTransferDialog" title="批量转移资产" width="min(92vw, 500px)" class="custom-dialog">
    <el-form :model="batchTransferForm" label-width="100px">
      <el-form-item label="目标部门">
        <el-select v-model="batchTransferForm.departmentId" placeholder="选择部门" clearable filterable style="width: 100%">
          <el-option v-for="dept in departmentStore.departments" :key="dept.id" :label="dept.name" :value="dept.id" />
        </el-select>
      </el-form-item>
      <el-form-item label="目标使用人">
        <el-select
          v-model="batchTransferForm.userId"
          placeholder="输入姓名搜索使用人"
          clearable
          filterable
          remote
          :remote-method="searchBatchUsers"
          :loading="batchUserLoading"
          style="width: 100%"
        >
          <el-option
            v-for="user in batchUserOptions"
            :key="user.id"
            :label="userLabel(user)"
            :value="user.id"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="转移原因">
        <el-input v-model="batchTransferForm.reason" type="textarea" :rows="2" placeholder="请输入转移原因" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button :disabled="batchTransferLoading" @click="showBatchTransferDialog = false">取消</el-button>
      <el-button type="primary" :loading="batchTransferLoading" :disabled="batchTransferLoading" @click="confirmBatchTransfer">确认转移</el-button>
    </template>
  </el-dialog>

</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useAssetStore } from '@/stores/assets'
import { useAuthStore } from '@/stores/auth'
import { useDepartmentStore } from '@/stores/departments'
import { usePermissions } from '@/composables/usePermissions'
import { assetsApi } from '@/api/assets'
import { usersApi } from '@/api/users'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { TableInstance } from 'element-plus'
import { useColumnSettings } from '@/composables/useColumnSettings'
import type { ColumnOption } from '@/composables/useColumnSettings'
import type { User } from '@/types'
import type { Asset } from '@/types'
import { IMPORT_ACCEPT, IMPORT_EXTS, IMPORT_MAX_SIZE, validateUploadFile } from '@/utils/upload'
import dayjs from 'dayjs'

const defaultColumns: ColumnOption[] = [
  { key: 'name', label: '资产名称', visible: true },
  { key: 'assetCode', label: '资产编号', visible: true },
  { key: 'serialNumber', label: '序列号', visible: true },
  { key: 'category', label: '分类', visible: true },
  { key: 'supplier', label: '供应商', visible: true },
  { key: 'department', label: '部门', visible: true },
  { key: 'assignedTo', label: '使用人', visible: true },
  { key: 'status', label: '状态', visible: true },
  { key: 'purchasePrice', label: '购买价格', visible: true },
  { key: 'purchaseDate', label: '购买日期', visible: true },
  { key: 'warrantyExpireDate', label: '保修到期', visible: false },
  { key: 'description', label: '备注', visible: false },
  { key: 'region', label: '地区', visible: true },
  { key: 'createdAt', label: '添加时间', visible: true }
]

const {
  columns,
  draggingIndex,
  onDragStart,
  onDragOver,
  onDragEnd,
  toggleColumn,
  canHide,
  resetToDefaults
} = useColumnSettings('asset-columns', defaultColumns)

const router = useRouter()
const route = useRoute()
const assetStore = useAssetStore()
const authStore = useAuthStore()
const departmentStore = useDepartmentStore()
const { has } = usePermissions()
const importUrl = '/api/v1/assets/import'
const uploadRef = ref()
const uploadHeaders = computed(() => ({ Authorization: `Bearer ${authStore.token || ''}` }))
const showImportDialog = ref(false)
const importing = ref(false)
const exporting = ref(false)
const batchDeleting = ref(false)
const selectedAssets = ref<Asset[]>([])
const tableRef = ref<TableInstance>()
const showBatchTransferDialog = ref(false)
const batchTransferLoading = ref(false)
const batchTransferForm = reactive({
  departmentId: null as number | null,
  userId: null as number | null,
  reason: ''
})
const showFilterDrawer = ref(false)

const tempParams = reactive({
  keyword: '',
  category_id: undefined as number | undefined,
  status: '',
  department_id: undefined as number | undefined,
  region: ''
})

const flatCategories = computed(() => {
  const result: any[] = []
  function flatten(cats: any[], level = 0) {
    for (const cat of cats) {
      result.push({ ...cat, level })
      if (cat.children?.length) {
        flatten(cat.children, level + 1)
      }
    }
  }
  flatten(assetStore.categories)
  return result
})

const flatDepartments = computed(() => {
  const result: any[] = []
  function flatten(depts: any[], level = 0) {
    for (const dept of depts) {
      result.push({ ...dept, level })
      if (dept.children?.length) {
        flatten(dept.children, level + 1)
      }
    }
  }
  flatten(assetStore.departments)
  return result
})

const hasActiveFilters = computed(() => {
  return Boolean(
    assetStore.params.keyword ||
    assetStore.params.category_id ||
    assetStore.params.status ||
    assetStore.params.department_id ||
    assetStore.params.region ||
    assetStore.params.assigned_to ||
    assetStore.params.missing ||
    assetStore.params.idle_days
  )
})

// 智能助手建议卡 / 提醒中心跳转带来的「数据质量」筛选
const MISSING_LABELS: Record<string, string> = {
  serialnumber: '缺少序列号',
  purchasedate: '缺少购入日期',
  assignedto: '没有使用人'
}

const missingLabel = computed(() => {
  const raw = assetStore.params.missing || ''
  return MISSING_LABELS[raw.replace(/_/g, '').toLowerCase()] || raw
})

function applyRouteQueryFilters() {
  const query = route.query as Record<string, unknown>
  const first = (value: unknown): string => {
    if (Array.isArray(value)) return value.length ? String(value[0]) : ''
    return value === undefined || value === null ? '' : String(value)
  }
  const toInt = (value: unknown): number | undefined => {
    const text = first(value).trim()
    if (!text) return undefined
    const parsed = Number(text)
    return Number.isFinite(parsed) ? Math.trunc(parsed) : undefined
  }

  const keyword = first(query.keyword).trim()
  const status = first(query.status).trim()
  const region = first(query.region).trim()
  const missing = first(query.missing).trim()
  const departmentId = toInt(query.department_id ?? query.departmentId)
  const categoryId = toInt(query.category_id ?? query.categoryId)
  const assignedTo = toInt(query.assigned_to ?? query.assignedTo)
  const idleDays = toInt(query.idle_days ?? query.idleDays)

  if (keyword) assetStore.params.keyword = keyword
  if (status) assetStore.params.status = status
  if (region) assetStore.params.region = region
  if (missing) assetStore.params.missing = missing
  if (departmentId !== undefined) assetStore.params.department_id = departmentId
  if (categoryId !== undefined) assetStore.params.category_id = categoryId
  if (assignedTo !== undefined) assetStore.params.assigned_to = assignedTo
  if (idleDays !== undefined) assetStore.params.idle_days = idleDays
}

const statusMap: Record<string, string> = {
  in_use: '使用中',
  idle: '闲置',
  maintenance: '维护中',
  retired: '已退役',
  scrapped: '已报废'
}

function statusLabel(status: string) {
  return statusMap[status] || status
}

function statusTagType(status: string) {
  const map: Record<string, any> = {
    in_use: 'success',
    idle: 'info',
    maintenance: 'warning',
    retired: 'danger',
    scrapped: 'info'
  }
  return map[status] || 'info'
}

function dash(value: unknown): string {
  if (value === null || value === undefined) return '—'
  const text = String(value).trim()
  return text === '' ? '—' : text
}

function formatMoney(value: number | string | null | undefined): string {
  if (value == null || value === '') return '—'
  const num = Number(value)
  if (Number.isNaN(num)) return '—'
  return `¥${num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

// ───────────────────────── 名称解析（优先后端新字段 → 本地映射表 → 最后才显示 ID） ─────────────────────────

type AssetRow = Asset & {
  assignedUserName?: string | null
  departmentName?: string | null
  categoryName?: string | null
  supplierName?: string | null
}

const userMap = ref<Record<number, string>>({})

function userLabel(user: User): string {
  return user.fullName || user.username || `用户 #${user.id}`
}

function makeUserOption(id: number, name?: string | null): User {
  return {
    id,
    username: '',
    email: '',
    fullName: name || `用户 #${id}`,
    isActive: true,
    isSuperuser: false,
    createdAt: ''
  }
}

function assignedUserDisplay(row: AssetRow): string {
  if (row.assignedUserName) return row.assignedUserName
  const id = row.assignedTo
  if (id == null) return '—'
  return userMap.value[id] || String(id)
}

function departmentDisplay(row: AssetRow): string {
  if (row.departmentName) return row.departmentName
  const id = row.departmentId
  if (id == null) return '—'
  return flatDepartments.value.find(d => d.id === id)?.name || String(id)
}

function categoryDisplay(row: AssetRow): string {
  if (row.categoryName) return row.categoryName
  const id = row.categoryId
  if (id == null) return '—'
  return flatCategories.value.find(c => c.id === id)?.name || String(id)
}

function supplierDisplay(row: AssetRow): string {
  if (row.supplierName) return row.supplierName
  const id = row.supplierId
  if (id == null) return '—'
  return assetStore.suppliers.find(s => s.id === id)?.name || String(id)
}

/** 本地用户映射表（用于后端未返回 assignedUserName 时的兜底） */
async function loadUserMap() {
  if (!has('users:read')) return
  try {
    const res = await usersApi.list({ page: 1, page_size: 100 })
    const map: Record<number, string> = {}
    for (const user of res.data.items || []) {
      map[user.id] = userLabel(user)
    }
    userMap.value = map
  } catch {
    // 映射缺失时列表回退显示 ID
  }
}

function handleSelectionChange(selection: Asset[]) {
  selectedAssets.value = selection
}

function clearSelection() {
  tableRef.value?.clearSelection()
  selectedAssets.value = []
}

// Backend caps batch operations at 500 ids per request
const MAX_BATCH_SIZE = 500

async function handleBatchDelete() {
  if (batchDeleting.value) return
  const count = selectedAssets.value.length
  if (count === 0) return
  if (count > MAX_BATCH_SIZE) {
    ElMessage.warning(`单次最多删除 ${MAX_BATCH_SIZE} 项资产，请减少选择数量`)
    return
  }
  try {
    await ElMessageBox.confirm(
      `确定要删除选中的 ${count} 项资产吗？此操作不可恢复。`,
      '批量删除确认',
      { confirmButtonText: '确认删除', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return // user cancelled
  }
  batchDeleting.value = true
  try {
    const ids = selectedAssets.value.map(a => a.id)
    await assetsApi.batchDelete(ids)
    ElMessage.success(`成功删除 ${count} 项资产`)
    clearSelection()
    await assetStore.fetchAssets()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    batchDeleting.value = false
  }
}

// ───────────────────────── 批量转移：目标使用人远程搜索 ─────────────────────────

const batchUsers = ref<User[]>([])
const batchUserLoading = ref(false)
const batchUserLabels = ref<Record<number, string>>({})
let batchUserTimer: ReturnType<typeof setTimeout> | null = null
let batchUserSeq = 0

const batchUserOptions = computed<User[]>(() => {
  const list = [...batchUsers.value]
  const current = batchTransferForm.userId
  if (current != null && !list.some(u => u.id === current)) {
    list.unshift(makeUserOption(current, batchUserLabels.value[current]))
  }
  return list
})

function openBatchTransferDialog() {
  showBatchTransferDialog.value = true
  if (batchUsers.value.length === 0) {
    loadBatchUsers('')
  }
}

async function loadBatchUsers(keyword: string) {
  if (!has('users:read')) {
    batchUsers.value = []
    return
  }
  const seq = ++batchUserSeq
  batchUserLoading.value = true
  try {
    const res = await usersApi.list({
      page: 1,
      page_size: 20,
      keyword: keyword || undefined
    })
    if (seq !== batchUserSeq) return
    const items = res.data.items || []
    batchUsers.value = items
    const labels = { ...batchUserLabels.value }
    for (const user of items) {
      labels[user.id] = userLabel(user)
    }
    batchUserLabels.value = labels
  } catch {
    if (seq === batchUserSeq) batchUsers.value = []
  } finally {
    if (seq === batchUserSeq) batchUserLoading.value = false
  }
}

function searchBatchUsers(keyword: string) {
  if (batchUserTimer) clearTimeout(batchUserTimer)
  batchUserTimer = setTimeout(() => {
    loadBatchUsers((keyword || '').trim())
  }, 300)
}

async function confirmBatchTransfer() {
  if (batchTransferLoading.value) return
  if (selectedAssets.value.length === 0) {
    ElMessage.warning('请先勾选要转移的资产')
    return
  }
  if (selectedAssets.value.length > MAX_BATCH_SIZE) {
    ElMessage.warning(`单次最多转移 ${MAX_BATCH_SIZE} 项资产，请减少选择数量`)
    return
  }
  if (!batchTransferForm.departmentId && !batchTransferForm.userId) {
    ElMessage.warning('请至少选择目标部门或目标使用人')
    return
  }
  batchTransferLoading.value = true
  try {
    const ids = selectedAssets.value.map(a => a.id)
    await assetsApi.batchTransfer({
      asset_ids: ids,
      to_department_id: batchTransferForm.departmentId || undefined,
      to_user_id: batchTransferForm.userId || undefined,
      reason: batchTransferForm.reason || undefined
    })
    ElMessage.success(`成功转移 ${ids.length} 项资产`)
    showBatchTransferDialog.value = false
    clearSelection()
    batchTransferForm.departmentId = null
    batchTransferForm.userId = null
    batchTransferForm.reason = ''
    await assetStore.fetchAssets()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    batchTransferLoading.value = false
  }
}

// Create flow uses the full form page (/assets/create), not an ad-hoc dialog
function createAsset() {
  router.push('/assets/create')
}

function getCategoryName(id: number | null) {
  if (!id) return '—'
  const cat = flatCategories.value.find(c => c.id === id)
  return cat?.name || '—'
}

function getDepartmentName(id: number | null) {
  if (!id) return '—'
  const dept = flatDepartments.value.find(d => d.id === id)
  return dept?.name || `#${id}`
}

async function search() {
  assetStore.params.page = 1
  await assetStore.fetchAssets()
}

async function reset() {
  assetStore.resetParams()
  await assetStore.fetchAssets()
}

async function handlePageChange(page: number) {
  assetStore.params.page = page
  await assetStore.fetchAssets()
}

async function handleSizeChange(size: number) {
  assetStore.params.page_size = size
  assetStore.params.page = 1
  await assetStore.fetchAssets()
}

async function handleDelete(id: number) {
  if (batchDeleting.value) return
  try {
    await ElMessageBox.confirm('确定要删除这条资产记录吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  batchDeleting.value = true
  try {
    await assetStore.deleteAsset(id)
    ElMessage.success('删除成功')
    await assetStore.fetchAssets()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    batchDeleting.value = false
  }
}

function clearKeyword() {
  assetStore.params.keyword = ''
  search()
}

function clearCategory() {
  assetStore.params.category_id = undefined
  search()
}

function clearStatus() {
  assetStore.params.status = ''
  search()
}

function clearRegion() {
  assetStore.params.region = ''
  search()
}

function clearDepartment() {
  assetStore.params.department_id = undefined
  search()
}

function clearAssignedTo() {
  assetStore.params.assigned_to = undefined
  search()
}

function clearMissing() {
  assetStore.params.missing = ''
  search()
}

function clearIdleDays() {
  assetStore.params.idle_days = undefined
  search()
}

function resetFilters() {
  reset()
}

function resetTempParams() {
  tempParams.keyword = ''
  tempParams.category_id = undefined
  tempParams.status = ''
  tempParams.department_id = undefined
  tempParams.region = ''
}

function applyFilters() {
  assetStore.params.keyword = tempParams.keyword
  assetStore.params.category_id = tempParams.category_id
  assetStore.params.status = tempParams.status
  assetStore.params.department_id = tempParams.department_id
  assetStore.params.region = tempParams.region
  showFilterDrawer.value = false
  search()
}

async function handleExport(command: string) {
  if (exporting.value) return
  exporting.value = true
  try {
    const params: Record<string, any> = {}
    let filename = `assets_all_${dayjs().format('YYYYMMDD_HHmmss')}`

    if (command === 'filtered') {
      if (assetStore.params.keyword) params.keyword = assetStore.params.keyword
      if (assetStore.params.category_id) params.category_id = assetStore.params.category_id
      if (assetStore.params.status) params.status = assetStore.params.status
      if (assetStore.params.department_id) params.department_id = assetStore.params.department_id
      if (assetStore.params.region) params.region = assetStore.params.region
      if (assetStore.params.assigned_to) params.assigned_to = assetStore.params.assigned_to
      if (assetStore.params.missing) params.missing = assetStore.params.missing
      if (assetStore.params.idle_days) params.idle_days = assetStore.params.idle_days
      filename = `assets_filtered_${dayjs().format('YYYYMMDD_HHmmss')}`
    }

    // exportFile resolves only on success — failures throw and are toasted by the interceptor
    await assetsApi.exportFile(Object.keys(params).length > 0 ? params : undefined, `${filename}.csv`)
    ElMessage.success('导出成功')
  } catch {
    // Toast handled by the request interceptor — do NOT report success here
  } finally {
    exporting.value = false
  }
}

function beforeUpload(file: File) {
  const error = validateUploadFile(file, IMPORT_EXTS, IMPORT_MAX_SIZE, 'CSV / XLSX')
  if (error) {
    ElMessage.error(error)
    return false
  }
  return true
}

function handleImportSuccess(response: any) {
  importing.value = false
  const imported = response?.imported ?? response?.data?.imported
  const skipped = response?.skipped ?? response?.data?.skipped ?? 0
  if (imported !== undefined) {
    ElMessage.success(`导入完成：成功${imported}条，跳过${skipped}条`)
    showImportDialog.value = false
    uploadRef.value?.clearFiles?.()
    assetStore.fetchAssets()
  }
}

function handleImportError(error: any) {
  importing.value = false
  let detail = ''
  try {
    detail = JSON.parse(error?.message || '{}')?.detail || ''
  } catch {
    detail = ''
  }
  ElMessage.error(detail || '导入失败')
}

function submitImport() {
  if (importing.value) return
  importing.value = true
  try {
    uploadRef.value?.submit()
  } catch {
    importing.value = false
  }
}

function downloadTemplate() {
  const template = '\ufeff资产编号,名称,序列号,分类名称,供应商名称,部门名称,使用人,状态,购入日期,购入价格,保修期至,描述,规格参数,地区\n'
  const code = 'CODE001,示例资产,SN123456,1,,1,,idle,2024-01-01,5000.00,2026-01-01,示例描述,示例规格,上海'
  const blob = new Blob([template + code], { type: 'text/csv;charset=utf-8' })
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'asset_template.csv'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  window.URL.revokeObjectURL(url)
}

onMounted(async () => {
  // 智能助手「去处理」/ 提醒中心跳转带来的筛选条件先落到 store，再拉列表
  applyRouteQueryFilters()
  // Option lists are permission-gated: never call endpoints the user cannot read
  const tasks: Promise<any>[] = [
    assetStore.fetchOptions().catch(() => {}),
    assetStore.fetchAssets().catch(() => {}),
    loadUserMap()
  ]
  if (has('departments:read')) {
    tasks.push(departmentStore.fetchDepartments().catch(() => {}))
  }
  await Promise.all(tasks)
})

onBeforeUnmount(() => {
  if (batchUserTimer) clearTimeout(batchUserTimer)
})
</script>

<style scoped>
.page-container {
  max-width: 1400px;
  margin: 0 auto;
  padding: 0;
}

.asset-list {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}

.main-card {
  border-radius: var(--radius-lg) !important;
  overflow: hidden;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 14px 20px;
}

.header-left {
  display: flex;
  align-items: baseline;
  gap: 12px;
}

.page-title {
  margin: 0;
  font-size: 16px;
  font-weight: 600;
  color: var(--text-primary);
}

.item-count {
  font-size: 13px;
  color: var(--text-secondary);
}

.header-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.search-bar {
  margin-bottom: 16px;
  display: flex;
  gap: 12px;
  align-items: center;
  flex-wrap: wrap;
}

.search-input {
  flex: 1;
  min-width: 200px;
  max-width: 320px;
}

.filter-tags {
  margin-bottom: 16px;
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  align-items: center;
}

.batch-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px;
  padding: 10px 12px;
  margin-bottom: 12px;
  border-radius: 8px;
  background: var(--el-fill-color-light);
  border: 1px solid var(--el-border-color-lighter);
}

.batch-info {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.batch-actions {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}

.data-table {
  border-radius: 0;
  overflow-x: auto;
}

.data-table :deep(.el-table__body-wrapper) {
  overflow-x: auto !important;
}

.pagination-wrapper {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: 8px;
  max-width: 100%;
}

.pagination-wrapper :deep(.el-pagination) {
  flex-wrap: wrap;
  row-gap: 8px;
  max-width: 100%;
}

.drawer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
}

.custom-dialog :deep(.el-dialog) {
  border-radius: var(--radius-lg) !important;
}

.upload-demo {
  text-align: center;
}

.column-settings {
  user-select: none;
}

.column-settings-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: 8px;
  margin-bottom: 8px;
  border-bottom: 1px solid var(--el-border-color-lighter);
  font-size: 13px;
  font-weight: 600;
}

.column-settings-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.column-settings-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: 4px;
  cursor: grab;
  transition: background-color 0.2s;
}

.column-settings-item:hover {
  background-color: var(--el-fill-color-light);
}

.column-settings-item.is-dragging {
  opacity: 0.5;
  background-color: var(--el-fill-color);
}

.drag-handle {
  color: var(--el-text-color-placeholder);
  cursor: grab;
}

@media (max-width: 768px) {
  .card-header {
    padding: 10px 12px;
  }
  .search-bar {
    margin-bottom: 12px;
  }
  .search-input {
    min-width: 0;
    max-width: 100%;
  }
  .el-table {
    font-size: 13px;
  }
  .el-table :deep(.el-table__header th),
  .el-table :deep(.el-table__body td) {
    padding: 8px 4px;
  }
  .el-table :deep(.el-table__cell) {
    min-width: 80px;
  }
  .el-table :deep(.el-button) {
    padding: 4px 6px;
  }
}

.asset-name-link {
  color: var(--primary);
  text-decoration: none;
  font-weight: 500;
}
.asset-name-link:hover {
  text-decoration: underline;
}

/* ── Tablet ── */
@media (max-width: 1024px) {
  .asset-list { padding: 14px; }
}
/* ── Small Mobile ── */
@media (max-width: 480px) {
  .asset-list { padding: 8px; }
  .card-header { flex-direction: column; align-items: flex-start; gap: 8px; }
  .header-actions { width: 100%; }
  .header-actions .el-button { max-width: 100%; }
  .search-bar { flex-wrap: wrap; gap: 8px; }
  .search-input { width: 100%; min-width: 0; max-width: 100%; }
  .batch-toolbar { flex-direction: column; align-items: flex-start; }
  .batch-actions { width: 100%; }
  .batch-actions .el-button { flex: 1 1 auto; max-width: 100%; }
  .pagination-wrapper { justify-content: center; }
}

/* ── Mobile (≤768px): 不出现横向滚动条，按钮不溢出 ── */
@media (max-width: 768px) {
  .asset-list {
    padding: 10px;
    overflow-x: hidden;
  }
  .main-card :deep(.el-card__body) {
    padding: 12px;
    overflow-x: hidden;
  }
  .header-actions {
    width: 100%;
    justify-content: flex-start;
  }
  .header-actions .el-button {
    margin-left: 0;
    max-width: 100%;
  }
  .pagination-wrapper {
    justify-content: center;
  }
  .pagination-wrapper :deep(.el-pagination) {
    justify-content: center;
    row-gap: 8px;
    font-size: 13px;
  }
  .pagination-wrapper :deep(.el-pagination__sizes) {
    margin-right: 0;
  }
}

</style>
