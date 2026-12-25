<script lang="ts">
/**
 * 维保类型：全站唯一一份取值。
 * 资产详情（360 视图）也从这里 import，避免两处各写一套。
 */
export interface MaintenanceTypeOption {
  label: string
  value: string
}

export const MAINTENANCE_TYPE_OPTIONS: MaintenanceTypeOption[] = [
  { label: '维修', value: '维修' },
  { label: '保养', value: '保养' },
  { label: '巡检', value: '巡检' }
]

export type MaintenanceTagType = 'success' | 'warning' | 'danger' | 'info'

const MAINTENANCE_TYPE_TAG: Record<string, MaintenanceTagType> = {
  '维修': 'danger',
  '保养': 'success',
  '巡检': 'warning'
}

/** 历史数据里可能出现的旧英文取值，仅用于展示时的兜底映射 */
const LEGACY_MAINTENANCE_TYPE_LABELS: Record<string, string> = {
  repair: '维修',
  maintenance: '保养',
  inspection: '巡检'
}

/** 展示用：已知取值显示中文，历史旧值映射为中文，未知值原样显示（不崩） */
export function maintenanceTypeLabel(type: string | null | undefined): string {
  if (!type) return '—'
  return LEGACY_MAINTENANCE_TYPE_LABELS[type] || type
}

export function maintenanceTypeTagType(type: string | null | undefined): MaintenanceTagType {
  const label = type ? LEGACY_MAINTENANCE_TYPE_LABELS[type] || type : ''
  return MAINTENANCE_TYPE_TAG[label] || 'info'
}
</script>

<template>
  <div class="maintenance-page page-container">
    <div class="page-header">
      <h1 class="page-title">维保记录管理</h1>
      <el-button v-if="has('maintenance:write')" type="primary" @click="openCreateDialog">
        <el-icon><Plus /></el-icon>
        新增维保记录
      </el-button>
    </div>

    <!-- Filter Bar -->
    <el-card class="filter-card">
      <div class="filter-bar">
        <el-select
          v-model="filterParams.asset_id"
          placeholder="搜索资产名称/编号"
          clearable
          filterable
          remote
          :remote-method="searchFilterAssets"
          :loading="filterAssetLoading"
          style="width: 220px"
          @change="onFilterAssetChange"
        >
          <el-option
            v-for="asset in filterAssetOptions"
            :key="asset.id"
            :label="assetOptionLabel(asset)"
            :value="asset.id"
          />
        </el-select>
        <el-select v-model="filterParams.maintenance_type" placeholder="维保类型" clearable style="width: 140px" @change="search">
          <el-option
            v-for="opt in MAINTENANCE_TYPE_OPTIONS"
            :key="opt.value"
            :label="opt.label"
            :value="opt.value"
          />
        </el-select>
        <el-date-picker
          v-model="dateRange"
          type="daterange"
          range-separator="至"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          value-format="YYYY-MM-DD"
          style="width: 260px"
          @change="search"
        />
        <el-button @click="resetFilters">重置</el-button>
        <el-button type="primary" @click="fetchLogs">刷新</el-button>
      </div>
    </el-card>

    <!-- Table -->
    <el-card class="table-card">
      <el-alert
        v-if="loadError"
        class="load-error"
        type="error"
        :title="loadError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="fetchLogs">重新加载</el-button>
        </template>
      </el-alert>

      <el-table :data="logs" v-loading="loading" stripe size="small">
        <el-table-column prop="assetName" label="资产名称" min-width="160" />
        <el-table-column prop="maintenanceType" label="维保类型" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="maintenanceTypeTagType(row.maintenanceType)" size="small">
              {{ maintenanceTypeLabel(row.maintenanceType) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="maintenanceDate" label="维保日期" width="120" align="center" />
        <el-table-column prop="vendor" label="供应商" min-width="120" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.vendor">{{ row.vendor }}</span>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="cost" label="费用" width="100" align="right">
          <template #default="{ row }">
            <span v-if="row.cost != null">¥{{ Number(row.cost).toFixed(2) }}</span>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="nextMaintenanceDate" label="下次维保日期" width="130" align="center">
          <template #default="{ row }">
            <span v-if="row.nextMaintenanceDate">{{ row.nextMaintenanceDate }}</span>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column v-if="has('maintenance:write')" label="操作" width="120" align="center" fixed="right">
          <template #default="{ row }">
            <el-button type="primary" link size="small" @click="openEditDialog(row)">编辑</el-button>
            <el-button
              type="danger"
              link
              size="small"
              :loading="deletingId === row.id"
              :disabled="deletingId !== null"
              @click="handleDelete(row)"
            >删除</el-button>
          </template>
        </el-table-column>
      </el-table>

      <!-- Pagination -->
      <div class="pagination-wrapper">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.page_size"
          :total="pagination.total"
          :page-sizes="[10, 20, 50]"
          layout="total, sizes, prev, pager, next"
          @size-change="fetchLogs"
          @current-change="fetchLogs"
        />
      </div>
    </el-card>

    <!-- Create / Edit Dialog -->
    <el-dialog
      v-model="dialogVisible"
      :title="isEditing ? '编辑维保记录' : '新增维保记录'"
      width="min(92vw, 520px)"
      @closed="resetForm"
    >
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="100px">
        <el-form-item label="资产" prop="asset_id">
          <el-select
            v-model="form.asset_id"
            placeholder="搜索资产名称/编号"
            filterable
            remote
            :remote-method="searchFormAssets"
            :loading="formAssetLoading"
            style="width: 100%"
            @change="onFormAssetChange"
          >
            <el-option
              v-for="asset in formAssetOptions"
              :key="asset.id"
              :label="assetOptionLabel(asset)"
              :value="asset.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="维保类型" prop="maintenance_type">
          <el-select v-model="form.maintenance_type" placeholder="请选择维保类型" style="width: 100%">
            <el-option
              v-for="opt in MAINTENANCE_TYPE_OPTIONS"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="维保日期" prop="maintenance_date">
          <el-date-picker
            v-model="form.maintenance_date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="请选择维保日期"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="供应商" prop="vendor">
          <el-input v-model="form.vendor" placeholder="请输入供应商名称" />
        </el-form-item>
        <el-form-item label="费用" prop="cost">
          <el-input-number
            v-model="form.cost"
            :min="0"
            :precision="2"
            :controls="false"
            placeholder="请输入费用"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="下次维保日期" prop="next_maintenance_date">
          <el-date-picker
            v-model="form.next_maintenance_date"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="请选择下次维保日期（选填）"
            style="width: 100%"
            clearable
          />
        </el-form-item>
        <el-form-item label="备注" prop="description">
          <el-input
            v-model="form.description"
            type="textarea"
            :rows="3"
            placeholder="请输入备注信息（选填）"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitLoading" @click="handleSubmit">
          {{ isEditing ? '保存' : '创建' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { assetsApi, maintenanceApi, type MaintenanceLog, type MaintenanceLogForm } from '@/api/assets'
import { usePermissions } from '@/composables/usePermissions'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'

const { has } = usePermissions()

const logs = ref<MaintenanceLog[]>([])
const loading = ref(false)
const loadError = ref('')
const dialogVisible = ref(false)
const submitLoading = ref(false)
const deletingId = ref<number | null>(null)
const isEditing = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref<FormInstance>()

// 资产下拉：远程搜索（关键词 + 防抖），不再截断成「前 N 条」
interface AssetOption {
  id: number
  name: string
  assetCode?: string | null
}

const filterAssetResults = ref<AssetOption[]>([])
const filterAssetSelected = ref<AssetOption | null>(null)
const filterAssetLoading = ref(false)
const formAssetResults = ref<AssetOption[]>([])
const formAssetSelected = ref<AssetOption | null>(null)
const formAssetLoading = ref(false)
let filterAssetTimer: ReturnType<typeof setTimeout> | null = null
let formAssetTimer: ReturnType<typeof setTimeout> | null = null
let filterAssetSeq = 0
let formAssetSeq = 0
const ASSET_REMOTE_PAGE_SIZE = 20
const ASSET_SEARCH_DEBOUNCE = 300

/** 已选项即使在新的搜索结果里不存在也要保留，否则下拉会显示数字 ID */
function withSelected(results: AssetOption[], selected: AssetOption | null): AssetOption[] {
  if (!selected) return [...results]
  return results.some(a => a.id === selected.id) ? [...results] : [selected, ...results]
}

const filterAssetOptions = computed<AssetOption[]>(() =>
  withSelected(filterAssetResults.value, filterAssetSelected.value)
)

const formAssetOptions = computed<AssetOption[]>(() =>
  withSelected(formAssetResults.value, formAssetSelected.value)
)

function assetOptionLabel(asset: AssetOption): string {
  return asset.assetCode ? `${asset.name}（${asset.assetCode}）` : asset.name
}

function toAssetOption(raw: any): AssetOption {
  return { id: raw.id, name: raw.name || `资产 #${raw.id}`, assetCode: raw.assetCode ?? null }
}

async function fetchAssetPage(keyword: string): Promise<AssetOption[]> {
  const res = await assetsApi.list({
    keyword: keyword || undefined,
    page: 1,
    page_size: ASSET_REMOTE_PAGE_SIZE
  })
  const data: any = res.data
  const items = Array.isArray(data) ? data : data?.items || []
  return items.map(toAssetOption)
}

async function loadFilterAssets(keyword: string) {
  const seq = ++filterAssetSeq
  filterAssetLoading.value = true
  try {
    const items = await fetchAssetPage(keyword)
    if (seq !== filterAssetSeq) return
    filterAssetResults.value = items
  } catch {
    if (seq === filterAssetSeq) filterAssetResults.value = []
  } finally {
    if (seq === filterAssetSeq) filterAssetLoading.value = false
  }
}

function searchFilterAssets(keyword: string) {
  if (filterAssetTimer) clearTimeout(filterAssetTimer)
  filterAssetTimer = setTimeout(() => {
    loadFilterAssets((keyword || '').trim())
  }, ASSET_SEARCH_DEBOUNCE)
}

async function loadFormAssets(keyword: string) {
  const seq = ++formAssetSeq
  formAssetLoading.value = true
  try {
    const items = await fetchAssetPage(keyword)
    if (seq !== formAssetSeq) return
    formAssetResults.value = items
  } catch {
    if (seq === formAssetSeq) formAssetResults.value = []
  } finally {
    if (seq === formAssetSeq) formAssetLoading.value = false
  }
}

function searchFormAssets(keyword: string) {
  if (formAssetTimer) clearTimeout(formAssetTimer)
  formAssetTimer = setTimeout(() => {
    loadFormAssets((keyword || '').trim())
  }, ASSET_SEARCH_DEBOUNCE)
}

/** 编辑时把当前记录所属的资产并入选项，保证下拉能显示名称而不是 ID */
function ensureFormAssetOption(id: number, name: string | null) {
  formAssetSelected.value = { id, name: name || `资产 #${id}`, assetCode: null }
}

function onFilterAssetChange(value: number | string | null | undefined) {
  // 清空选择后回到默认列表，避免下拉只剩上次搜索的结果
  if (value === undefined || value === null || value === '') {
    filterAssetSelected.value = null
    loadFilterAssets('')
  } else {
    const id = Number(value)
    filterAssetSelected.value =
      filterAssetResults.value.find(a => a.id === id) ||
      filterAssetSelected.value ||
      { id, name: `资产 #${id}`, assetCode: null }
  }
  search()
}

function onFormAssetChange(value: number | string | null | undefined) {
  if (value === undefined || value === null || value === '') {
    formAssetSelected.value = null
    return
  }
  const id = Number(value)
  const found = formAssetResults.value.find(a => a.id === id)
  if (found) {
    formAssetSelected.value = found
  } else if (!formAssetSelected.value || formAssetSelected.value.id !== id) {
    formAssetSelected.value = { id, name: `资产 #${id}`, assetCode: null }
  }
}

const dateRange = ref<string[]>([])

const filterParams = reactive({
  asset_id: undefined as number | undefined,
  maintenance_type: undefined as string | undefined
})

const pagination = reactive({
  page: 1,
  page_size: 20,
  total: 0
})

const form = reactive({
  asset_id: undefined as number | undefined,
  maintenance_type: '',
  maintenance_date: '',
  vendor: '',
  cost: undefined as number | undefined,
  description: '',
  next_maintenance_date: ''
})

const formRules: FormRules = {
  asset_id: [{ required: true, message: '请选择资产', trigger: 'change' }],
  maintenance_type: [{ required: true, message: '请选择维保类型', trigger: 'change' }],
  maintenance_date: [{ required: true, message: '请选择维保日期', trigger: 'change' }]
}

async function fetchLogs() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const params: any = {
      page: pagination.page,
      page_size: pagination.page_size
    }
    if (filterParams.asset_id) params.asset_id = filterParams.asset_id
    if (filterParams.maintenance_type) params.maintenance_type = filterParams.maintenance_type
    if (dateRange.value?.length === 2) {
      params.start_date = dateRange.value[0]
      params.end_date = dateRange.value[1]
    }
    const res = await maintenanceApi.list(params)
    const data: any = res.data
    logs.value = data?.items || []
    pagination.total = data?.total || 0
  } catch (e) {
    logs.value = []
    pagination.total = 0
    loadError.value = '维保记录加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function search() {
  pagination.page = 1
  fetchLogs()
}

function resetFilters() {
  filterParams.asset_id = undefined
  filterParams.maintenance_type = undefined
  filterAssetSelected.value = null
  dateRange.value = []
  pagination.page = 1
  fetchLogs()
}

function openCreateDialog() {
  isEditing.value = false
  editingId.value = null
  formAssetSelected.value = null
  if (formAssetResults.value.length === 0) {
    loadFormAssets('')
  }
  dialogVisible.value = true
}

function openEditDialog(row: MaintenanceLog) {
  isEditing.value = true
  editingId.value = row.id
  ensureFormAssetOption(row.assetId, row.assetName ?? null)
  form.asset_id = row.assetId
  form.maintenance_type = row.maintenanceType
  form.maintenance_date = row.maintenanceDate
  form.vendor = row.vendor || ''
  form.cost = row.cost ?? undefined
  form.description = row.description || ''
  form.next_maintenance_date = row.nextMaintenanceDate || ''
  dialogVisible.value = true
}

function resetForm() {
  formRef.value?.resetFields()
  form.asset_id = undefined
  formAssetSelected.value = null
  form.maintenance_type = ''
  form.maintenance_date = ''
  form.vendor = ''
  form.cost = undefined
  form.description = ''
  form.next_maintenance_date = ''
}

async function handleSubmit() {
  if (!formRef.value || submitLoading.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid || form.asset_id == null) return
  submitLoading.value = true
  const assetId = form.asset_id
  try {
    const payload: MaintenanceLogForm = {
      asset_id: assetId,
      maintenance_type: form.maintenance_type,
      maintenance_date: form.maintenance_date,
      vendor: form.vendor || undefined,
      cost: form.cost ?? undefined,
      description: form.description || undefined,
      next_maintenance_date: form.next_maintenance_date || undefined
    }
    if (isEditing.value && editingId.value !== null) {
      await maintenanceApi.update(editingId.value, payload)
      ElMessage.success('维保记录已更新')
    } else {
      await maintenanceApi.create(payload)
      ElMessage.success('维保记录已创建')
    }
    dialogVisible.value = false
    await fetchLogs()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    submitLoading.value = false
  }
}

async function handleDelete(row: MaintenanceLog) {
  if (deletingId.value !== null) return
  try {
    await ElMessageBox.confirm(
      `确定要删除资产"${row.assetName || ''}"的维保记录吗？此操作不可恢复。`,
      '删除确认',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' }
    )
  } catch {
    return // user cancelled
  }
  deletingId.value = row.id
  try {
    await maintenanceApi.delete(row.id)
    ElMessage.success('维保记录已删除')
    await fetchLogs()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    deletingId.value = null
  }
}

onMounted(async () => {
  await loadFilterAssets('')
  await fetchLogs()
})

onBeforeUnmount(() => {
  if (filterAssetTimer) clearTimeout(filterAssetTimer)
  if (formAssetTimer) clearTimeout(formAssetTimer)
})
</script>

<style scoped>
.maintenance-page {
  max-width: 1400px;
  margin: 0 auto;
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.page-title {
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
  margin: 0;
}

.filter-card {
  margin-bottom: 16px;
  border-radius: var(--radius-lg) !important;
}

.filter-bar {
  display: flex;
  gap: 10px;
  flex-wrap: wrap;
  align-items: center;
}

.table-card {
  border-radius: var(--radius-lg) !important;
}

.load-error {
  margin-bottom: 12px;
}

.pagination-wrapper {
  display: flex;
  justify-content: flex-end;
  padding: 16px 0 4px;
}

.text-muted {
  color: var(--text-muted);
}

@media (max-width: 768px) {
  .filter-bar {
    gap: 8px;
  }
  .page-header {
    flex-direction: column;
    align-items: flex-start;
    gap: 12px;
  }
}
</style>
