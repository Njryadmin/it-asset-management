<template>
  <div class="supplier-list page-container">
    <el-card class="main-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <h3 class="page-title">供应商管理</h3>
            <span class="item-count">共 {{ supplierStore.total }} 条</span>
          </div>
          <div class="header-actions">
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
            <el-dropdown trigger="click" :disabled="exporting" @command="handleExport">
              <el-button :loading="exporting">
                <el-icon><Download /></el-icon>
                导出
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="all">导出全部</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-button v-if="has('suppliers:write')" @click="showImportDialog = true">
              <el-icon><Upload /></el-icon>
              导入
            </el-button>
            <el-button v-if="has('suppliers:write')" type="primary" @click="showDialog('create')">
              <el-icon><Plus /></el-icon>
              新增供应商
            </el-button>
          </div>
        </div>
      </template>

      <!-- Search -->
      <div class="search-bar">
        <el-input
          v-model="supplierStore.params.keyword"
          placeholder="搜索名称/编码/联系人..."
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

      <el-alert
        v-if="loadError"
        class="load-error"
        type="error"
        :title="loadError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="reload">重新加载</el-button>
        </template>
      </el-alert>

      <!-- Table -->
      <el-table :data="supplierStore.suppliers" v-loading="supplierStore.loading" style="width: 100%" class="data-table">
        <template v-for="col in columns" :key="col.key">
          <el-table-column v-if="col.visible && col.key === 'name'" prop="name" label="供应商名称" min-width="150" />
          <el-table-column v-if="col.visible && col.key === 'code'" prop="code" label="编码" width="120" />
          <el-table-column v-if="col.visible && col.key === 'contactPerson'" prop="contactPerson" label="联系人" width="100" />
          <el-table-column v-if="col.visible && col.key === 'phone'" prop="phone" label="电话" width="130" />
          <el-table-column v-if="col.visible && col.key === 'email'" prop="email" label="邮箱" width="180" />
          <el-table-column v-if="col.visible && col.key === 'address'" prop="address" label="地址" min-width="150" show-overflow-tooltip />
          <el-table-column v-if="col.visible && col.key === 'isActive'" prop="isActive" label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.isActive ? 'success' : 'info'">{{ row.isActive ? '启用' : '禁用' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'createdAt'" prop="createdAt" label="创建时间" width="160">
            <template #default="{ row }">
              {{ dayjs(row.createdAt).format('YYYY-MM-DD HH:mm') }}
            </template>
          </el-table-column>
        </template>
        <el-table-column v-if="has('suppliers:write')" label="操作" min-width="180" fixed="right">
          <template #default="{ row }">
            <div class="action-btn-group">
              <span
                class="action-link"
                role="button"
                tabindex="0"
                @click="showDialog('edit', row)"
                @keydown.enter.prevent="showDialog('edit', row)"
                @keydown.space.prevent="showDialog('edit', row)"
              >
                <el-icon><Edit /></el-icon>
                <span>编辑</span>
              </span>
              <span
                class="action-link"
                role="button"
                tabindex="0"
                :class="row.isActive ? 'action-link--warning' : 'action-link--success'"
                @click="handleToggleStatus(row)"
                @keydown.enter.prevent="handleToggleStatus(row)"
                @keydown.space.prevent="handleToggleStatus(row)"
              >
                <el-icon><Switch /></el-icon>
                <span>{{ row.isActive ? '禁用' : '启用' }}</span>
              </span>
              <span
                class="action-link action-link--danger"
                role="button"
                tabindex="0"
                :aria-label="`删除供应商 ${row.name}`"
                @click="handleDelete(row.id)"
                @keydown.enter.prevent="handleDelete(row.id)"
                @keydown.space.prevent="handleDelete(row.id)"
              >
                <el-icon><Delete /></el-icon>
                <span>删除</span>
              </span>
            </div>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-wrapper">
        <el-pagination
          v-model:current-page="supplierStore.params.page"
          v-model:page-size="supplierStore.params.page_size"
          :total="supplierStore.total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="handleSizeChange"
          @current-change="handlePageChange"
        />
      </div>
    </el-card>

    <!-- Dialog -->
    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="min(92vw, 600px)" class="custom-dialog">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item label="供应商名称" prop="name">
          <el-input v-model="form.name" placeholder="请输入供应商名称" />
        </el-form-item>
        <el-form-item label="编码" prop="code">
          <el-input v-model="form.code" placeholder="请输入编码" />
        </el-form-item>
        <el-form-item label="联系人">
          <el-input v-model="form.contact_person" placeholder="请输入联系人" />
        </el-form-item>
        <el-form-item label="电话">
          <el-input v-model="form.phone" placeholder="请输入电话" />
        </el-form-item>
        <el-form-item label="邮箱">
          <el-input v-model="form.email" placeholder="请输入邮箱" />
        </el-form-item>
        <el-form-item label="地址">
          <el-input v-model="form.address" placeholder="请输入地址" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" placeholder="请输入描述" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="loading" @click="handleSubmit">确定</el-button>
      </template>
    </el-dialog>

    <!-- Import Dialog -->
    <el-dialog v-model="showImportDialog" title="导入供应商" width="min(92vw, 500px)" class="custom-dialog">
      <el-upload
        ref="uploadRef"
        class="upload-demo"
        drag
        :action="importUrl"
        :headers="uploadHeaders"
        :before-upload="beforeUpload"
        :on-success="handleImportSuccess"
        :on-error="handleImportError"
        :accept="CSV_ACCEPT"
        :disabled="importing"
        :limit="1"
        :auto-upload="false"
      >
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">拖拽CSV文件到此处 或 <em>点击上传</em></div>
        <template #tip>
          <div class="el-upload__tip">只能上传 CSV 文件（最大 {{ formatByteSize(IMPORT_MAX_SIZE) }}），请先下载模板</div>
          <el-button size="small" type="primary" @click="downloadTemplate">下载模板</el-button>
        </template>
      </el-upload>
      <template #footer>
        <el-button @click="showImportDialog = false">取消</el-button>
        <el-button type="primary" :loading="importing" @click="submitImport">确定导入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useSupplierStore } from '@/stores/suppliers'
import { suppliersApi } from '@/api/suppliers'
import { useAuthStore } from '@/stores/auth'
import { usePermissions } from '@/composables/usePermissions'
import { IMPORT_MAX_SIZE, formatByteSize, validateUploadFile } from '@/utils/upload'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import type { Supplier } from '@/types'
import { useColumnSettings } from '@/composables/useColumnSettings'
import type { ColumnOption } from '@/composables/useColumnSettings'
import dayjs from 'dayjs'

const defaultColumns: ColumnOption[] = [
  { key: 'name', label: '供应商名称', visible: true },
  { key: 'code', label: '编码', visible: true },
  { key: 'contactPerson', label: '联系人', visible: true },
  { key: 'phone', label: '电话', visible: true },
  { key: 'email', label: '邮箱', visible: true },
  { key: 'address', label: '地址', visible: false },
  { key: 'isActive', label: '状态', visible: true },
  { key: 'createdAt', label: '创建时间', visible: true }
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
} = useColumnSettings('supplier-columns', defaultColumns)

const supplierStore = useSupplierStore()
const authStore = useAuthStore()
const { has } = usePermissions()
const formRef = ref<FormInstance>()
const loading = ref(false)
const exporting = ref(false)
const importing = ref(false)
const loadError = ref('')
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const currentId = ref<number | null>(null)
const CSV_ACCEPT = '.csv'
const importUrl = '/api/v1/suppliers/import'

// Headers for el-upload (which does not use the axios instance)
const uploadHeaders = computed(() => ({ Authorization: `Bearer ${authStore.token || ''}` }))
const uploadRef = ref()
const showImportDialog = ref(false)

const form = reactive({
  name: '',
  code: '',
  contact_person: '',
  phone: '',
  email: '',
  address: '',
  description: ''
})

const rules: FormRules = {
  name: [{ required: true, message: '请输入供应商名称', trigger: 'blur' }]
}

const dialogTitle = computed(() => dialogMode.value === 'create' ? '新增供应商' : '编辑供应商')

function handleActionCommand(cmd: string, row: Supplier) {
  if (cmd === 'delete') handleDelete(row.id)
  else if (cmd === 'disable' || cmd === 'enable') handleToggleStatus(row)
}

function showDialog(mode: 'create' | 'edit', data?: Supplier) {
  dialogMode.value = mode
  if (mode === 'create') {
    currentId.value = null
    Object.assign(form, {
      name: '',
      code: '',
      contact_person: '',
      phone: '',
      email: '',
      address: '',
      description: ''
    })
  } else {
    currentId.value = data!.id
    Object.assign(form, {
      name: data!.name,
      code: data!.code || '',
      contact_person: data!.contactPerson || '',
      phone: data!.phone || '',
      email: data!.email || '',
      address: data!.address || '',
      description: data!.description || ''
    })
  }
  dialogVisible.value = true
}

async function handleSubmit() {
  if (!formRef.value || loading.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  loading.value = true
  try {
    if (dialogMode.value === 'create') {
      await supplierStore.create(form as any)
      ElMessage.success('创建成功')
    } else {
      await supplierStore.update(currentId.value!, form as any)
      ElMessage.success('保存成功')
    }
    dialogVisible.value = false
  } catch (error) {
    // Error handled by interceptor
  } finally {
    loading.value = false
  }
}

async function handleDelete(id: number) {
  try {
    await ElMessageBox.confirm('确定要删除该供应商吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  try {
    await supplierStore.remove(id)
    ElMessage.success('删除成功')
  } catch (error) {
    // Error handled by interceptor
  }
}

async function handleToggleStatus(row: Supplier) {
  const action = row.isActive ? '禁用' : '启用'
  try {
    await ElMessageBox.confirm(`确定要${action}该供应商吗？`, '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  try {
    await suppliersApi.toggleStatus(row.id)
    ElMessage.success(`${action}成功`)
    await reload()
  } catch (error) {
    // Error handled by interceptor
  }
}

async function search() {
  supplierStore.params.page = 1
  await reload()
}

async function reset() {
  supplierStore.params.keyword = ''
  supplierStore.params.page = 1
  await reload()
}

async function handlePageChange(page: number) {
  supplierStore.params.page = page
  await reload()
}

async function handleSizeChange(size: number) {
  supplierStore.params.page_size = size
  supplierStore.params.page = 1
  await reload()
}

async function handleExport(command: string) {
  if (exporting.value) return
  exporting.value = true
  try {
    await suppliersApi.exportFile(undefined, `suppliers_${dayjs().format('YYYYMMDD_HHmmss')}.csv`)
    ElMessage.success('导出成功')
  } catch (error) {
    // Error handled by interceptor
  } finally {
    exporting.value = false
  }
}

function beforeUpload(file: File) {
  const error = validateUploadFile(file, [CSV_ACCEPT], IMPORT_MAX_SIZE, 'CSV')
  if (error) {
    ElMessage.error(error)
    return false
  }
  importing.value = true
  return true
}

function handleImportSuccess(response: any) {
  importing.value = false
  const imported = response?.imported ?? response?.data?.imported
  if (imported === undefined) return
  ElMessage.success(`导入完成：成功${imported}条，跳过${response?.skipped ?? response?.data?.skipped ?? 0}条`)
  showImportDialog.value = false
  reload()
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
  uploadRef.value?.submit()
}

function downloadTemplate() {
  const template = '\ufeff供应商名称,编码,联系人,电话,邮箱,地址,描述\n'
  const example = 'Dell公司,DELL,张三,13800138000,dell@example.com,北京市朝阳区,电脑设备供应商'
  const blob = new Blob([template + example], { type: 'text/csv;charset=utf-8' })
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'supplier_template.csv'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  window.URL.revokeObjectURL(url)
}

async function reload() {
  loadError.value = ''
  try {
    await supplierStore.fetchSuppliers()
  } catch (error) {
    loadError.value = '供应商数据加载失败，请稍后重试'
  }
}

onMounted(() => {
  reload()
})
</script>

<style scoped>
.page-container {
  max-width: 1400px;
  margin: 0 auto;
  padding: 0;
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
}

.custom-dialog :deep(.el-dialog) {
  border-radius: var(--radius-lg) !important;
}

.upload-demo {
  text-align: center;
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

/* ── Tablet ── */
@media (max-width: 1024px) {
  .supplier-page { padding: 14px; }
}
/* ── Small Mobile ── */
@media (max-width: 480px) {
  .supplier-page { padding: 8px; }
  .card-header { flex-direction: column; align-items: flex-start; gap: 8px; }
  .search-bar { flex-wrap: wrap; gap: 8px; }
  .search-input { width: 100%; min-width: 0; }
  .pagination { justify-content: center; flex-wrap: wrap; gap: 8px; }
}

</style>
