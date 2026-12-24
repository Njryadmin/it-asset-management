<template>
  <div class="asset-detail-page page-container">
    <!-- Top Bar -->
    <div class="top-bar">
      <el-button @click="$router.back()">
        <el-icon><ArrowLeft /></el-icon>
        返回
      </el-button>
      <el-button v-if="has('assets:write')" type="primary" @click="isEditing = !isEditing">
        <el-icon><Edit /></el-icon>
        {{ isEditing ? '取消编辑' : '编辑' }}
      </el-button>
    </div>

    <!-- Load failure: keep a retry path instead of a blank page -->
    <el-card v-if="loadError" class="info-card">
      <el-empty description="加载资产信息失败">
        <el-button type="primary" @click="retryLoad">重试</el-button>
      </el-empty>
    </el-card>

    <div v-else v-loading="loading" class="detail-layout anim-fade-in-up">
      <!-- Left: Asset Info -->
      <div class="detail-left">
        <el-card class="info-card">
          <!-- Image placeholder -->
          <div class="asset-image-placeholder">
            <el-icon><Picture /></el-icon>
            <span>资产图片</span>
          </div>
        </el-card>

        <el-card class="info-card">
          <template #header>
            <div class="card-header-title">基本信息</div>
          </template>
          <div v-if="!isEditing" class="info-grid">
            <div class="info-item">
              <span class="info-label">资产编号</span>
              <span class="info-value">{{ asset.assetCode }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">资产名称</span>
              <span class="info-value">{{ asset.name }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">分类</span>
              <span class="info-value">{{ getCategoryName(asset.categoryId) }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">状态</span>
              <el-tag :type="statusTagType(asset.status)" size="small">{{ statusLabel(asset.status) }}</el-tag>
            </div>
            <div class="info-item">
              <span class="info-label">品牌</span>
              <span class="info-value">{{ asset.brand || '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">型号</span>
              <span class="info-value">{{ asset.model || '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">序列号</span>
              <span class="info-value">{{ asset.serialNumber || '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">购入日期</span>
              <span class="info-value">{{ asset.purchaseDate ? dayjs(asset.purchaseDate).format('YYYY-MM-DD') : '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">保修期至</span>
              <span class="info-value">{{ asset.warrantyExpireDate ? dayjs(asset.warrantyExpireDate).format('YYYY-MM-DD') : '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">使用人</span>
              <span class="info-value">{{ asset.assignedUserName || asset.assignedTo || '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">部门</span>
              <span class="info-value">{{ getDepartmentName(asset.departmentId) }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">位置/地区</span>
              <span class="info-value">{{ asset.region || '-' }}</span>
            </div>
            <div class="info-item">
              <span class="info-label">购买价格</span>
              <span class="info-value">{{ asset.purchasePrice ? `¥${asset.purchasePrice.toLocaleString()}` : '-' }}</span>
            </div>
            <div class="info-item info-item--full">
              <span class="info-label">备注</span>
              <span class="info-value">{{ asset.description || '-' }}</span>
            </div>
          </div>

          <!-- Edit Form -->
          <el-form v-else label-width="100px" class="edit-form">
            <el-form-item label="资产编号">
              <el-input v-model="form.asset_code" />
            </el-form-item>
            <el-form-item label="资产名称">
              <el-input v-model="form.name" />
            </el-form-item>
            <el-form-item label="分类">
              <el-select v-model="form.category_id" style="width: 100%">
                <el-option v-for="cat in flatCategories" :key="cat.id" :label="cat.name" :value="cat.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="状态">
              <el-select v-model="form.status" style="width: 100%">
                <el-option label="使用中" value="in_use" />
                <el-option label="闲置" value="idle" />
                <el-option label="维护中" value="maintenance" />
                <el-option label="已退役" value="retired" />
                <el-option label="已报废" value="scrapped" />
              </el-select>
            </el-form-item>
            <el-form-item label="品牌">
              <el-input v-model="form.brand" />
            </el-form-item>
            <el-form-item label="型号">
              <el-input v-model="form.model" />
            </el-form-item>
            <el-form-item label="序列号">
              <el-input v-model="form.serial_number" />
            </el-form-item>
            <el-form-item label="购入日期">
              <el-date-picker v-model="form.purchase_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
            <el-form-item label="保修期至">
              <el-date-picker v-model="form.warranty_expire_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
            <el-form-item label="部门">
              <el-select v-model="form.department_id" style="width: 100%">
                <el-option v-for="dept in flatDepartments" :key="dept.id" :label="dept.name" :value="dept.id" />
              </el-select>
            </el-form-item>
            <el-form-item label="使用人">
              <el-input v-model="form.assigned_to" />
            </el-form-item>
            <el-form-item label="位置/地区">
              <el-input v-model="form.region" />
            </el-form-item>
            <el-form-item label="购买价格">
              <el-input-number v-model="form.purchase_price" :min="0" :precision="2" style="width: 100%" />
            </el-form-item>
            <el-form-item label="备注">
              <el-input v-model="form.description" type="textarea" :rows="3" />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="saving" :disabled="saving" @click="saveAsset">保存</el-button>
              <el-button :disabled="saving" @click="isEditing = false">取消</el-button>
            </el-form-item>
          </el-form>
        </el-card>
      </div>

      <!-- Right: Tabs -->
      <div class="detail-right">
        <el-card class="tabs-card">
          <el-tabs v-model="activeTab">
            <el-tab-pane label="基本信息" name="info" />
            <el-tab-pane label="维保记录" name="maintenance">
              <div class="tab-toolbar">
                <el-button v-if="has('maintenance:write')" type="primary" size="small" @click="openMaintenanceDialog()">
                  <el-icon><Plus /></el-icon>
                  新增维保记录
                </el-button>
              </div>
              <el-table :data="maintenanceLogs" v-loading="maintenanceLoading" style="width: 100%" size="small">
                <el-table-column prop="maintenanceDate" label="维保日期" width="120">
                  <template #default="{ row }">
                    {{ row.maintenanceDate ? dayjs(row.maintenanceDate).format('YYYY-MM-DD') : '-' }}
                  </template>
                </el-table-column>
                <el-table-column prop="maintenanceType" label="类型" width="100">
                  <template #default="{ row }">
                    {{ maintenanceTypeLabel(row.maintenanceType) }}
                  </template>
                </el-table-column>
                <el-table-column prop="vendor" label="供应商" show-overflow-tooltip />
                <el-table-column prop="cost" label="费用" width="100">
                  <template #default="{ row }">
                    {{ row.cost != null ? `¥${Number(row.cost).toFixed(2)}` : '-' }}
                  </template>
                </el-table-column>
                <el-table-column prop="description" label="备注" show-overflow-tooltip />
                <el-table-column v-if="has('maintenance:write')" label="操作" min-width="120" fixed="right">
                  <template #default="{ row }">
                    <div class="action-btn-group">
                      <span class="action-link" @click="openMaintenanceDialog(row)">
                        <el-icon><Edit /></el-icon><span>编辑</span>
                      </span>
                      <span class="action-link action-link--danger" @click="deleteMaintenanceLog(row.id)">
                        <el-icon><Delete /></el-icon><span>删除</span>
                      </span>
                    </div>
                  </template>
                </el-table-column>
              </el-table>
              <div v-if="maintenanceTotal > 0" class="pagination-wrapper">
                <el-pagination
                  v-model:current-page="maintenanceParams.page"
                  :page-size="maintenanceParams.page_size"
                  :total="maintenanceTotal"
                  layout="prev, pager, next"
                  @current-change="fetchMaintenanceLogs"
                />
              </div>
            </el-tab-pane>
            <el-tab-pane label="操作日志" name="log">
              <el-empty v-if="!canViewAudit" description="无权限查看操作日志" :image-size="60" />
              <el-table v-else :data="auditLogs" v-loading="auditLoading" style="width: 100%" size="small">
                <el-table-column prop="createdAt" label="时间" width="160">
                  <template #default="{ row }">
                    {{ dayjs(row.createdAt).format('YYYY-MM-DD HH:mm') }}
                  </template>
                </el-table-column>
                <el-table-column prop="action" label="操作" width="100">
                  <template #default="{ row }">
                    <el-tag size="small">{{ actionLabel(row.action) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column prop="operatorName" label="操作人" width="100" />
                <el-table-column prop="summary" label="变更摘要" show-overflow-tooltip />
              </el-table>
              <div v-if="canViewAudit && auditLogs.length > 0" class="pagination-wrapper">
                <el-pagination
                  v-model:current-page="auditParams.page"
                  :page-size="auditParams.page_size"
                  :total="auditTotal"
                  layout="prev, pager, next"
                  @current-change="fetchAuditLogs"
                />
              </div>
            </el-tab-pane>
            <el-tab-pane label="附件管理" name="attachments">
              <div class="tab-toolbar">
                <el-upload
                  v-if="has('assets:write')"
                  :action="attachmentsApi.uploadUrl"
                  :data="{ asset_id: assetId }"
                  :headers="uploadHeaders"
                  :before-upload="beforeAttachmentUpload"
                  :on-success="onUploadSuccess"
                  :on-error="onUploadError"
                  :show-file-list="false"
                  :accept="ATTACHMENT_ACCEPT"
                >
                  <el-button type="primary" size="small">
                    <el-icon><Upload /></el-icon>
                    上传附件
                  </el-button>
                </el-upload>
              </div>
              <el-table :data="attachments" v-loading="attachmentsLoading" style="width: 100%" size="small">
                <el-table-column prop="fileName" label="文件名" show-overflow-tooltip />
                <el-table-column prop="fileType" label="类型" width="100">
                  <template #default="{ row }">
                    {{ row.fileType || '-' }}
                  </template>
                </el-table-column>
                <el-table-column prop="fileSize" label="大小" width="100">
                  <template #default="{ row }">
                    {{ formatFileSize(row.fileSize) }}
                  </template>
                </el-table-column>
                <el-table-column prop="createdAt" label="上传时间" width="160">
                  <template #default="{ row }">
                    {{ row.createdAt ? dayjs(row.createdAt).format('YYYY-MM-DD HH:mm') : '-' }}
                  </template>
                </el-table-column>
                <el-table-column label="操作" min-width="120" fixed="right">
                  <template #default="{ row }">
                    <div class="action-btn-group">
                      <span
                        class="action-link"
                        role="button"
                        tabindex="0"
                        :aria-label="`下载 ${row.fileName}`"
                        @click="downloadAttachment(row)"
                        @keydown.enter.prevent="downloadAttachment(row)"
                        @keydown.space.prevent="downloadAttachment(row)"
                      >
                        <el-icon><Download /></el-icon><span>下载</span>
                      </span>
                      <span
                        v-if="has('assets:write')"
                        class="action-link action-link--danger"
                        role="button"
                        tabindex="0"
                        :aria-label="`删除 ${row.fileName}`"
                        @click="deleteAttachment(row.id)"
                        @keydown.enter.prevent="deleteAttachment(row.id)"
                        @keydown.space.prevent="deleteAttachment(row.id)"
                      >
                        <el-icon><Delete /></el-icon><span>删除</span>
                      </span>
                    </div>
                  </template>
                </el-table-column>
              </el-table>
            </el-tab-pane>
          </el-tabs>
        </el-card>
      </div>
    </div>

    <!-- 维保记录 Dialog -->
    <el-dialog v-model="maintenanceDialogVisible" :title="editingMaintenanceLog ? '编辑维保记录' : '新增维保记录'" width="min(92vw, 500px)">
      <el-form ref="maintenanceFormRef" :model="maintenanceForm" label-width="100px">
        <el-form-item label="维保日期" prop="maintenance_date">
          <el-date-picker v-model="maintenanceForm.maintenance_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="维保类型" prop="maintenance_type">
          <el-select v-model="maintenanceForm.maintenance_type" style="width: 100%">
            <el-option label="维修" value="repair" />
            <el-option label="保养" value="maintenance" />
            <el-option label="巡检" value="inspection" />
          </el-select>
        </el-form-item>
        <el-form-item label="供应商">
          <el-input v-model="maintenanceForm.vendor" />
        </el-form-item>
        <el-form-item label="费用">
          <el-input-number v-model="maintenanceForm.cost" :min="0" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="下次维保日期">
          <el-date-picker v-model="maintenanceForm.next_maintenance_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="maintenanceForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="maintenanceSaving" @click="maintenanceDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="maintenanceSaving" :disabled="maintenanceSaving" @click="saveMaintenanceLog">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useAssetStore } from '@/stores/assets'
import { useAuthStore } from '@/stores/auth'
import { usePermissions } from '@/composables/usePermissions'
import { assetsApi, maintenanceApi, attachmentsApi, type AssetAttachment, type MaintenanceLog } from '@/api/assets'
import { auditApi } from '@/api/auditApi'
import type { Asset } from '@/types'
import { ElMessage, ElMessageBox } from 'element-plus'
import { saveBlob } from '@/utils/download'
import { ATTACHMENT_ACCEPT, ATTACHMENT_EXTS, ATTACHMENT_MAX_SIZE, validateUploadFile } from '@/utils/upload'
import dayjs from 'dayjs'

const route = useRoute()
const router = useRouter()
const assetStore = useAssetStore()
const authStore = useAuthStore()
const { has } = usePermissions()

const loading = ref(false)
const loadError = ref(false)
const saving = ref(false)
const isEditing = ref(false)
const activeTab = ref('info')
const asset = ref<Asset>({} as Asset)
const assetId = computed(() => Number(route.params.id))
const canViewAudit = computed(() => has('audit:read'))
const uploadHeaders = computed(() => ({ Authorization: `Bearer ${authStore.token || ''}` }))

// Audit logs
const auditLogs = ref<any[]>([])
const auditLoading = ref(false)
const auditTotal = ref(0)
const auditParams = reactive({ page: 1, page_size: 10 })

// Maintenance logs
const maintenanceLogs = ref<MaintenanceLog[]>([])
const maintenanceLoading = ref(false)
const maintenanceTotal = ref(0)
const maintenanceParams = reactive({ page: 1, page_size: 10 })
const maintenanceDialogVisible = ref(false)
const maintenanceSaving = ref(false)
const editingMaintenanceLog = ref<MaintenanceLog | null>(null)
const maintenanceFormRef = ref()
const maintenanceForm = reactive({
  maintenance_date: '',
  maintenance_type: '',
  vendor: '',
  cost: undefined as number | undefined,
  next_maintenance_date: '',
  description: ''
})

// Attachments
const attachments = ref<AssetAttachment[]>([])
const attachmentsLoading = ref(false)
const attachmentBusyId = ref<number | null>(null)

const form = reactive({
  asset_code: '',
  name: '',
  category_id: undefined as number | undefined,
  status: 'in_use' as string,
  brand: '',
  model: '',
  serial_number: '',
  purchase_date: '',
  warranty_expire_date: '',
  department_id: undefined as number | undefined,
  assigned_to: '',
  assignedUserName: '',
  region: '',
  purchase_price: undefined as number | undefined,
  description: ''
})

const flatCategories = computed(() => {
  const result: any[] = []
  function flatten(cats: any[], level = 0) {
    for (const cat of cats) {
      result.push({ ...cat, level })
      if (cat.children?.length) flatten(cat.children, level + 1)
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
      if (dept.children?.length) flatten(dept.children, level + 1)
    }
  }
  flatten(assetStore.departments)
  return result
})

function getCategoryName(id: number | null) {
  if (!id) return '-'
  const cat = flatCategories.value.find(c => c.id === id)
  return cat?.name || '-'
}

function getDepartmentName(id: number | null) {
  if (!id) return '-'
  const dept = flatDepartments.value.find(d => d.id === id)
  return dept?.name || '-'
}

function statusLabel(status: string) {
  const map: Record<string, string> = {
    in_use: '使用中', idle: '闲置', maintenance: '维护中', retired: '已退役', scrapped: '已报废'
  }
  return map[status] || status
}

function statusTagType(status: string) {
  const map: Record<string, string> = {
    in_use: 'success', idle: 'info', maintenance: 'warning', retired: 'danger', scrapped: 'info'
  }
  return map[status] || 'info'
}

function actionLabel(action: string) {
  const map: Record<string, string> = {
    CREATE: '创建', UPDATE: '更新', DELETE: '删除', APPROVE: '审批通过', REJECT: '审批拒绝'
  }
  return map[action] || action
}

function maintenanceTypeLabel(type: string) {
  const map: Record<string, string> = { repair: '维修', maintenance: '保养', inspection: '巡检' }
  return map[type] || type
}

function formatFileSize(size: number | null) {
  if (!size) return '-'
  if (size < 1024) return `${size}B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)}KB`
  return `${(size / (1024 * 1024)).toFixed(1)}MB`
}

function populateForm(a: Asset) {
  form.asset_code = a.assetCode
  form.name = a.name
  form.category_id = a.categoryId
  form.status = a.status
  form.brand = a.brand || ''
  form.model = a.model || ''
  form.serial_number = a.serialNumber || ''
  form.purchase_date = a.purchaseDate || ''
  form.warranty_expire_date = a.warrantyExpireDate || ''
  form.department_id = a.departmentId || undefined
  form.assigned_to = a.assignedTo != null ? String(a.assignedTo) : ''
  form.assignedUserName = (a as any).assignedUserName || ''
  form.region = a.region || ''
  form.purchase_price = a.purchasePrice || undefined
  form.description = a.description || ''
}

async function fetchAsset() {
  loading.value = true
  loadError.value = false
  try {
    const res = await assetsApi.get(assetId.value)
    asset.value = res.data
    populateForm(res.data)
  } catch {
    // Toast handled by the request interceptor — keep a retry path on screen
    loadError.value = true
  } finally {
    loading.value = false
  }
}

async function fetchAuditLogs() {
  if (!canViewAudit.value) return
  auditLoading.value = true
  try {
    const res = await auditApi.list({
      biz_type: 'assets',
      page: auditParams.page,
      page_size: auditParams.page_size
    })
    // Backend field is biz_id (converted to bizId by the response interceptor)
    const matched = (res.data.items || []).filter((l: any) => l.bizId === assetId.value)
    auditLogs.value = matched
    auditTotal.value = matched.length
  } catch {
    // handled by interceptor
  } finally {
    auditLoading.value = false
  }
}

async function fetchMaintenanceLogs() {
  maintenanceLoading.value = true
  try {
    const res = await maintenanceApi.list({
      asset_id: assetId.value,
      page: maintenanceParams.page,
      page_size: maintenanceParams.page_size
    })
    maintenanceLogs.value = res.data.items || []
    maintenanceTotal.value = res.data.total || 0
  } catch {
    // handled by interceptor
  } finally {
    maintenanceLoading.value = false
  }
}

async function fetchAttachments() {
  attachmentsLoading.value = true
  try {
    // Routed through the shared axios instance so the Authorization header is sent
    const res = await attachmentsApi.list(assetId.value)
    attachments.value = res.data.items || []
  } catch {
    // handled by interceptor
  } finally {
    attachmentsLoading.value = false
  }
}

function openMaintenanceDialog(row?: MaintenanceLog) {
  if (row) {
    editingMaintenanceLog.value = row
    maintenanceForm.maintenance_date = row.maintenanceDate || ''
    maintenanceForm.maintenance_type = row.maintenanceType || ''
    maintenanceForm.vendor = row.vendor || ''
    maintenanceForm.cost = row.cost != null ? Number(row.cost) : undefined
    maintenanceForm.next_maintenance_date = row.nextMaintenanceDate || ''
    maintenanceForm.description = row.description || ''
  } else {
    editingMaintenanceLog.value = null
    maintenanceForm.maintenance_date = ''
    maintenanceForm.maintenance_type = ''
    maintenanceForm.vendor = ''
    maintenanceForm.cost = undefined
    maintenanceForm.next_maintenance_date = ''
    maintenanceForm.description = ''
  }
  maintenanceDialogVisible.value = true
}

async function saveMaintenanceLog() {
  if (maintenanceSaving.value) return
  if (!maintenanceForm.maintenance_date || !maintenanceForm.maintenance_type) {
    ElMessage.warning('请填写维保日期和维保类型')
    return
  }
  maintenanceSaving.value = true
  try {
    const payload = {
      asset_id: assetId.value,
      maintenance_date: maintenanceForm.maintenance_date,
      maintenance_type: maintenanceForm.maintenance_type,
      vendor: maintenanceForm.vendor || null,
      cost: maintenanceForm.cost != null ? maintenanceForm.cost : null,
      description: maintenanceForm.description || null,
      next_maintenance_date: maintenanceForm.next_maintenance_date || null,
    }
    if (editingMaintenanceLog.value) {
      await maintenanceApi.update(editingMaintenanceLog.value.id, payload)
      ElMessage.success('更新成功')
    } else {
      await maintenanceApi.create(payload)
      ElMessage.success('创建成功')
    }
    maintenanceDialogVisible.value = false
    await fetchMaintenanceLogs()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    maintenanceSaving.value = false
  }
}

async function deleteMaintenanceLog(id: number) {
  if (attachmentBusyId.value === id) return
  try {
    await ElMessageBox.confirm('确定删除该维保记录？', '提示', { type: 'warning' })
  } catch {
    return // user cancelled
  }
  attachmentBusyId.value = id
  try {
    await maintenanceApi.delete(id)
    ElMessage.success('删除成功')
    await fetchMaintenanceLogs()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    attachmentBusyId.value = null
  }
}

function beforeAttachmentUpload(file: File) {
  const error = validateUploadFile(file, ATTACHMENT_EXTS, ATTACHMENT_MAX_SIZE, 'PDF/Office/图片/压缩包')
  if (error) {
    ElMessage.error(error)
    return false
  }
  return true
}

function onUploadSuccess() {
  ElMessage.success('上传成功')
  fetchAttachments()
}

function onUploadError() {
  ElMessage.error('上传失败，请稍后重试')
}

async function downloadAttachment(row: AssetAttachment) {
  if (attachmentBusyId.value === row.id) return
  attachmentBusyId.value = row.id
  try {
    // Authenticated download through the shared axios instance (blob)
    const res = await attachmentsApi.download(row.id)
    const blob = res.data instanceof Blob ? res.data : new Blob([res.data as any])
    saveBlob(blob, row.fileName || `attachment_${row.id}`)
  } catch {
    // Toast handled by the request interceptor
  } finally {
    attachmentBusyId.value = null
  }
}

async function deleteAttachment(id: number) {
  if (attachmentBusyId.value === id) return
  try {
    await ElMessageBox.confirm('确定删除该附件？', '提示', { type: 'warning' })
  } catch {
    return // user cancelled
  }
  attachmentBusyId.value = id
  try {
    await attachmentsApi.remove(id)
    ElMessage.success('删除成功')
    await fetchAttachments()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    attachmentBusyId.value = null
  }
}

async function saveAsset() {
  if (saving.value) return
  saving.value = true
  try {
    await assetsApi.update(assetId.value, form as any)
    ElMessage.success('保存成功')
    isEditing.value = false
    await fetchAsset()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    saving.value = false
  }
}

function retryLoad() {
  loadAssetPage()
}

async function loadAssetPage() {
  await assetStore.fetchOptions().catch(() => {})
  await fetchAsset()
  await loadActiveTab()
}

async function loadActiveTab() {
  if (activeTab.value === 'log') {
    await fetchAuditLogs()
  } else if (activeTab.value === 'maintenance') {
    await fetchMaintenanceLogs()
  } else if (activeTab.value === 'attachments') {
    await fetchAttachments()
  }
}

// Tab panes are lazy: load their data when they are first activated
watch(activeTab, () => {
  loadActiveTab()
})

onMounted(() => {
  loadAssetPage()
})
</script>

<style scoped>
.asset-detail-page {
  max-width: 1400px;
  margin: 0 auto;
}

.top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
  gap: 12px;
}

.detail-layout {
  display: grid;
  grid-template-columns: 360px 1fr;
  gap: 16px;
  align-items: start;
}

.detail-left {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.info-card {
  border-radius: var(--radius-lg) !important;
}

.asset-image-placeholder {
  height: 200px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 10px;
  background: var(--bg-page);
  border-radius: var(--radius-md);
  color: var(--text-muted);
  font-size: 14px;
}

.asset-image-placeholder .el-icon {
  font-size: 48px;
  opacity: 0.5;
}

.card-header-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}

.info-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px 12px;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.info-item--full {
  grid-column: span 2;
}

.info-label {
  font-size: 12px;
  color: var(--text-secondary);
  font-weight: 500;
}

.info-value {
  font-size: 14px;
  color: var(--text-primary);
}

.edit-form {
  padding: 4px 0;
}

.detail-right .tabs-card {
  border-radius: var(--radius-lg) !important;
}

.pagination-wrapper {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
}

.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: 12px;
  gap: 8px;
}

@media (max-width: 900px) {
  .detail-layout {
    grid-template-columns: 1fr;
  }
}

/* ── Mobile ── */
@media (max-width: 768px) {
  .asset-detail-page { padding: 10px; }
  .top-bar { flex-wrap: wrap; gap: 8px; }
  .detail-layout { gap: 12px; }
  .info-grid { grid-template-columns: 1fr 1fr; gap: 12px; }
  .action-buttons { flex-wrap: wrap; gap: 8px; justify-content: flex-start; }
  .action-buttons .el-button { flex: 1; min-width: 100px; }
}
/* ── Small Mobile ── */
@media (max-width: 480px) {
  .asset-detail-page { padding: 8px; }
  .info-grid { grid-template-columns: 1fr; }
  .action-buttons { flex-direction: column; }
  .action-buttons .el-button { width: 100%; }
}

</style>
