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
          placeholder="选择资产"
          clearable
          filterable
          style="width: 200px"
          @change="search"
        >
          <el-option
            v-for="asset in assetOptions"
            :key="asset.id"
            :label="asset.name"
            :value="asset.id"
          />
        </el-select>
        <el-select v-model="filterParams.maintenance_type" placeholder="维保类型" clearable style="width: 140px" @change="search">
          <el-option label="维修" value="维修" />
          <el-option label="保养" value="保养" />
          <el-option label="巡检" value="巡检" />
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
            <el-tag :type="getTypeTagType(row.maintenanceType)" size="small">
              {{ row.maintenanceType }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="maintenanceDate" label="维保日期" width="120" align="center" />
        <el-table-column prop="vendor" label="供应商" min-width="120" show-overflow-tooltip />
        <el-table-column prop="cost" label="费用" width="100" align="right">
          <template #default="{ row }">
            <span v-if="row.cost != null">¥{{ Number(row.cost).toFixed(2) }}</span>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column prop="nextMaintenanceDate" label="下次维保日期" width="130" align="center">
          <template #default="{ row }">
            <span v-if="row.nextMaintenanceDate">{{ row.nextMaintenanceDate }}</span>
            <span v-else class="text-muted">-</span>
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
            placeholder="请选择资产"
            filterable
            style="width: 100%"
          >
            <el-option
              v-for="asset in assetOptions"
              :key="asset.id"
              :label="asset.name"
              :value="asset.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="维保类型" prop="maintenance_type">
          <el-select v-model="form.maintenance_type" placeholder="请选择维保类型" style="width: 100%">
            <el-option label="维修" value="维修" />
            <el-option label="保养" value="保养" />
            <el-option label="巡检" value="巡检" />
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
import { ref, reactive, onMounted } from 'vue'
import { assetsApi, maintenanceApi, type MaintenanceLog, type MaintenanceLogForm } from '@/api/assets'
import type { Asset } from '@/types'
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

// Asset dropdown: fetch a dedicated page so options are not limited to the asset list's current page
const assetOptions = ref<Asset[]>([])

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

const form = reactive<MaintenanceLogForm>({
  asset_id: 0,
  maintenance_type: '',
  maintenance_date: '',
  vendor: '',
  cost: undefined,
  description: '',
  next_maintenance_date: ''
})

const formRules: FormRules = {
  asset_id: [{ required: true, message: '请选择资产', trigger: 'change' }],
  maintenance_type: [{ required: true, message: '请选择维保类型', trigger: 'change' }],
  maintenance_date: [{ required: true, message: '请选择维保日期', trigger: 'change' }]
}

function getTypeTagType(type: string): '' | 'success' | 'warning' | 'danger' {
  const map: Record<string, '' | 'success' | 'warning' | 'danger'> = {
    '维修': 'danger',
    '保养': 'success',
    '巡检': 'warning'
  }
  return map[type] || ''
}

async function fetchAssetOptions() {
  try {
    const res = await assetsApi.list({ page: 1, page_size: 200 })
    const data: any = res.data
    assetOptions.value = Array.isArray(data) ? data : data?.items || []
  } catch {
    assetOptions.value = []
  }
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
  dateRange.value = []
  pagination.page = 1
  fetchLogs()
}

function openCreateDialog() {
  isEditing.value = false
  editingId.value = null
  dialogVisible.value = true
}

function openEditDialog(row: MaintenanceLog) {
  isEditing.value = true
  editingId.value = row.id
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
  form.asset_id = 0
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
  if (!valid) return
  submitLoading.value = true
  try {
    const payload: MaintenanceLogForm = {
      asset_id: form.asset_id,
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
  await fetchAssetOptions()
  await fetchLogs()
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
