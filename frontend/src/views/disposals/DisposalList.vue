<template>
  <div class="disposal-page page-container">
    <div class="page-header">
      <h1 class="page-title">报废与处置</h1>
      <el-button v-if="has('disposals:write')" type="primary" @click="openCreateDialog">
        <el-icon><Plus /></el-icon>
        发起报废申请
      </el-button>
    </div>

    <!-- 筛选 -->
    <el-card class="filter-card" shadow="never">
      <div class="filter-bar">
        <el-select
          v-model="filters.status"
          placeholder="全部状态"
          clearable
          style="width: 160px"
          @change="search"
        >
          <el-option
            v-for="(label, value) in DISPOSAL_STATUS_LABELS"
            :key="value"
            :label="label"
            :value="value"
          />
        </el-select>
        <el-button @click="resetFilters">重置</el-button>
        <el-button type="primary" :loading="loading" @click="fetchList">刷新</el-button>
      </div>
    </el-card>

    <!-- 列表 -->
    <el-card class="table-card" shadow="never">
      <el-alert
        v-if="loadError"
        class="load-error"
        type="error"
        :title="loadError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="fetchList">重新加载</el-button>
        </template>
      </el-alert>

      <el-table :data="list" v-loading="loading" stripe size="small" class="disposal-table">
        <el-table-column label="资产编号" width="140" fixed="left">
          <template #default="{ row }">
            <router-link v-if="row.assetId" :to="`/assets/${row.assetId}`" class="asset-link">
              {{ row.assetCode || '查看资产' }}
            </router-link>
            <span v-else class="text-muted">—</span>
          </template>
        </el-table-column>
        <el-table-column prop="assetName" label="资产名称" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.assetName || '—' }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">{{ statusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="reason" label="处置原因" min-width="170" show-overflow-tooltip />
        <el-table-column label="处置方式" width="110">
          <template #default="{ row }">{{ methodLabel(row.method) }}</template>
        </el-table-column>
        <el-table-column label="残值" width="110" align="right">
          <template #default="{ row }">{{ formatMoney(row.residualValue) }}</template>
        </el-table-column>
        <el-table-column label="申请人" width="100" show-overflow-tooltip>
          <template #default="{ row }">{{ row.requesterName || '—' }}</template>
        </el-table-column>
        <el-table-column label="审批人" width="100" show-overflow-tooltip>
          <template #default="{ row }">{{ row.approverName || '—' }}</template>
        </el-table-column>
        <el-table-column label="审批时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.approvedAt) }}</template>
        </el-table-column>
        <el-table-column label="处置时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.disposedAt) }}</template>
        </el-table-column>
        <el-table-column label="申请时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="180" fixed="right">
          <template #default="{ row }">
            <div class="action-group">
              <template v-if="row.status === 'pending' && has('disposals:approve')">
                <el-tooltip :disabled="!isOwnRequest(row)" content="不能审批自己提交的报废申请" placement="top">
                  <span class="action-tip">
                    <el-button
                      type="primary"
                      link
                      size="small"
                      :loading="isBusy(row, 'approve')"
                      :disabled="busyKey !== null || isOwnRequest(row)"
                      @click="handleApprove(row)"
                    >批准</el-button>
                  </span>
                </el-tooltip>
                <el-tooltip :disabled="!isOwnRequest(row)" content="不能审批自己提交的报废申请" placement="top">
                  <span class="action-tip">
                    <el-button
                      type="danger"
                      link
                      size="small"
                      :loading="isBusy(row, 'reject')"
                      :disabled="busyKey !== null || isOwnRequest(row)"
                      @click="handleReject(row)"
                    >驳回</el-button>
                  </span>
                </el-tooltip>
              </template>
              <el-tooltip
                v-else-if="row.status === 'approved' && has('disposals:write')"
                content="处置完成后资产状态才会变为「已报废」，此操作不可撤销。"
                placement="top"
              >
                <span class="action-tip">
                  <el-button
                    type="success"
                    link
                    size="small"
                    :disabled="busyKey !== null"
                    @click="openCompleteDialog(row)"
                  >完成处置</el-button>
                </span>
              </el-tooltip>
              <span v-else class="text-muted">—</span>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无报废处置记录" :image-size="80" />
        </template>
      </el-table>

      <div class="pagination-wrapper">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.pageSize"
          :total="pagination.total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="handleSizeChange"
          @current-change="fetchList"
        />
      </div>
    </el-card>

    <!-- 发起报废申请 -->
    <el-dialog
      v-model="createVisible"
      title="发起报废申请"
      width="min(92vw, 560px)"
      :close-on-click-modal="!createSubmitting"
      :close-on-press-escape="!createSubmitting"
      @closed="resetCreateForm"
    >
      <el-form ref="createFormRef" :model="createForm" :rules="createRules" label-width="96px">
        <el-form-item label="报废资产" prop="assetId">
          <el-select
            v-model="createForm.assetId"
            filterable
            remote
            remote-show-suffix
            :remote-method="onAssetSearch"
            :loading="assetSearching"
            :disabled="!canSearchAssets"
            placeholder="输入资产名称或编号搜索"
            style="width: 100%"
            @change="onAssetChange"
          >
            <el-option
              v-for="asset in assetOptions"
              :key="asset.id"
              :label="`${asset.name}（${asset.assetCode}）`"
              :value="asset.id"
            />
          </el-select>
          <div v-if="!canSearchAssets" class="form-hint">当前账号没有资产查询权限，无法选择资产</div>
          <div v-else class="form-hint">输入名称或编号远程搜索，最多显示 20 条</div>
        </el-form-item>
        <el-form-item label="处置原因" prop="reason">
          <el-input
            v-model="createForm.reason"
            type="textarea"
            :rows="3"
            maxlength="2000"
            show-word-limit
            placeholder="请说明报废处置原因（必填）"
          />
        </el-form-item>
        <el-form-item label="处置方式" prop="method">
          <el-select v-model="createForm.method" clearable placeholder="选填" style="width: 100%">
            <el-option
              v-for="(label, value) in DISPOSAL_METHOD_LABELS"
              :key="value"
              :label="label"
              :value="value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="残值" prop="residualValue">
          <el-input-number
            v-model="createForm.residualValue"
            :min="0"
            :precision="2"
            :controls="false"
            placeholder="选填，单位：元"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="备注" prop="note">
          <el-input
            v-model="createForm.note"
            type="textarea"
            :rows="2"
            maxlength="2000"
            show-word-limit
            placeholder="选填，最多 2000 字"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="createSubmitting" @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSubmitting" :disabled="!canSearchAssets" @click="submitCreate">
          提交申请
        </el-button>
      </template>
    </el-dialog>

    <!-- 完成处置 -->
    <el-dialog
      v-model="completeVisible"
      title="完成处置"
      width="min(92vw, 560px)"
      :close-on-click-modal="!completeSubmitting"
      :close-on-press-escape="!completeSubmitting"
      @closed="resetCompleteForm"
    >
      <el-alert
        class="dialog-alert"
        type="warning"
        :closable="false"
        show-icon
        title="处置完成后资产状态才会变为「已报废」，此操作不可撤销。"
      />
      <el-form ref="completeFormRef" :model="completeForm" :rules="completeRules" label-width="96px">
        <el-form-item label="资产">
          <span class="form-static">
            {{ completeTarget?.assetName || '—' }}（{{ completeTarget?.assetCode || '—' }}）
          </span>
        </el-form-item>
        <el-form-item label="处置方式" prop="method">
          <el-select v-model="completeForm.method" placeholder="请选择处置方式" style="width: 100%">
            <el-option
              v-for="(label, value) in DISPOSAL_METHOD_LABELS"
              :key="value"
              :label="label"
              :value="value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="残值" prop="residualValue">
          <el-input-number
            v-model="completeForm.residualValue"
            :min="0"
            :precision="2"
            :controls="false"
            placeholder="选填，单位：元"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="处置时间" prop="disposedAt">
          <el-date-picker
            v-model="completeForm.disposedAt"
            type="datetime"
            placeholder="默认为当前时间"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item label="备注" prop="note">
          <el-input
            v-model="completeForm.note"
            type="textarea"
            :rows="2"
            maxlength="2000"
            show-word-limit
            placeholder="选填，最多 2000 字"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="completeSubmitting" @click="completeVisible = false">取消</el-button>
        <el-button type="danger" :loading="completeSubmitting" @click="submitComplete">确认完成处置</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import dayjs from 'dayjs'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { usePermissions } from '@/composables/usePermissions'
import { useAuthStore } from '@/stores/auth'
import { assetsApi } from '@/api/assets'
import type { Asset } from '@/types'
import {
  disposalsApi,
  DISPOSAL_STATUS_LABELS,
  DISPOSAL_METHOD_LABELS,
  type DisposalItem,
  type DisposalMethod,
  type DisposalStatus,
  type DisposalCompletePayload,
  type DisposalCreatePayload
} from '@/api/lifecycle'

const { has } = usePermissions()
const authStore = useAuthStore()

const currentUserId = computed<number | null>(() => authStore.user?.id ?? null)

// ───────────── 列表 ─────────────
const list = ref<DisposalItem[]>([])
const loading = ref(false)
const loadError = ref('')
const busyKey = ref<string | null>(null)
let pageFallbackDone = false

const filters = reactive({ status: '' })

const pagination = reactive({
  page: 1,
  pageSize: 20,
  total: 0
})

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : '—'
}

function formatMoney(value: number | null | undefined): string {
  if (value === null || value === undefined) return '—'
  const n = Number(value)
  return Number.isFinite(n) ? `¥${n.toFixed(2)}` : '—'
}

function statusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return DISPOSAL_STATUS_LABELS[status as DisposalStatus] ?? status
}

function statusTagType(status: string | null | undefined): 'primary' | 'success' | 'info' | 'warning' | 'danger' {
  const map: Record<string, 'primary' | 'success' | 'info' | 'warning' | 'danger'> = {
    pending: 'warning',
    approved: 'primary',
    rejected: 'danger',
    completed: 'success'
  }
  return map[status || ''] || 'info'
}

function methodLabel(method: string | null | undefined): string {
  if (!method) return '—'
  return DISPOSAL_METHOD_LABELS[method as DisposalMethod] ?? method
}

function isBusy(row: DisposalItem, action: string): boolean {
  return busyKey.value === `${row.id}:${action}`
}

function isOwnRequest(row: DisposalItem): boolean {
  return currentUserId.value !== null && row.requestedBy === currentUserId.value
}

async function fetchList() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const res = await disposalsApi.list({
      status: filters.status || undefined,
      page: pagination.page,
      pageSize: pagination.pageSize
    })
    const data = res.data
    list.value = data?.items || []
    pagination.total = data?.total || 0
    if (list.value.length === 0 && pagination.page > 1 && pagination.total > 0 && !pageFallbackDone) {
      pageFallbackDone = true
      pagination.page = Math.max(1, Math.min(pagination.page - 1, Math.ceil(pagination.total / pagination.pageSize)))
      loading.value = false
      await fetchList()
    }
  } catch {
    list.value = []
    pagination.total = 0
    loadError.value = '报废处置记录加载失败，请稍后重试'
  } finally {
    loading.value = false
    pageFallbackDone = false
  }
}

function search() {
  pagination.page = 1
  fetchList()
}

function resetFilters() {
  filters.status = ''
  pagination.page = 1
  fetchList()
}

function handleSizeChange() {
  pagination.page = 1
  fetchList()
}

// ───────────── 审批 / 驳回 ─────────────
async function handleApprove(row: DisposalItem) {
  if (busyKey.value !== null || isOwnRequest(row)) return
  const label = row.assetName || row.assetCode || '该资产'
  try {
    await ElMessageBox.confirm(
      `确认批准资产「${label}」的报废申请？批准后进入待处置状态。`,
      '审批确认',
      { type: 'warning', confirmButtonText: '批准', cancelButtonText: '取消' }
    )
  } catch {
    return
  }
  busyKey.value = `${row.id}:approve`
  try {
    await disposalsApi.approve(row.id)
    ElMessage.success('已批准报废申请')
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    busyKey.value = null
  }
}

async function handleReject(row: DisposalItem) {
  if (busyKey.value !== null || isOwnRequest(row)) return
  const label = row.assetName || row.assetCode || '该资产'
  let comment = ''
  try {
    const res = await ElMessageBox.prompt(
      `请填写驳回资产「${label}」报废申请的原因（必填）。`,
      '驳回申请',
      {
        confirmButtonText: '驳回',
        cancelButtonText: '取消',
        inputType: 'textarea',
        inputPlaceholder: '请输入驳回原因（必填，最多 1000 字）',
        inputValidator: (value: string) => {
          const text = (value || '').trim()
          if (!text) return '请输入驳回原因'
          if (text.length > 1000) return '驳回原因不能超过 1000 个字符'
          return true
        }
      }
    )
    comment = (res.value || '').trim()
  } catch {
    return
  }
  if (!comment) return
  busyKey.value = `${row.id}:reject`
  try {
    await disposalsApi.reject(row.id, comment)
    ElMessage.success('已驳回报废申请')
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    busyKey.value = null
  }
}

// ───────────── 完成处置 ─────────────
const completeVisible = ref(false)
const completeSubmitting = ref(false)
const completeFormRef = ref<FormInstance>()
const completeTarget = ref<DisposalItem | null>(null)

const completeForm = reactive({
  method: '' as '' | DisposalMethod,
  residualValue: undefined as number | undefined,
  disposedAt: new Date() as Date | null,
  note: ''
})

const completeRules = computed<FormRules>(() => ({
  method: [{ required: true, message: '请选择处置方式', trigger: 'change' }],
  note: [{ max: 2000, message: '备注不能超过 2000 个字符', trigger: 'blur' }]
}))

function openCompleteDialog(row: DisposalItem) {
  if (busyKey.value !== null) return
  completeTarget.value = row
  completeForm.method =
    row.method && row.method in DISPOSAL_METHOD_LABELS ? (row.method as DisposalMethod) : ''
  completeForm.residualValue = row.residualValue ?? undefined
  completeForm.disposedAt = new Date()
  completeForm.note = row.note || ''
  completeVisible.value = true
}

function resetCompleteForm() {
  completeFormRef.value?.resetFields()
  completeForm.method = ''
  completeForm.residualValue = undefined
  completeForm.disposedAt = new Date()
  completeForm.note = ''
  completeTarget.value = null
}

async function submitComplete() {
  if (completeSubmitting.value || !completeTarget.value) return
  const valid = await completeFormRef.value?.validate().catch(() => false)
  if (!valid) return
  if (!completeForm.method) return
  try {
    await ElMessageBox.confirm(
      '处置完成后资产状态才会变为「已报废」，此操作不可撤销。确认完成处置？',
      '完成处置确认',
      { type: 'warning', confirmButtonText: '确认完成处置', cancelButtonText: '返回' }
    )
  } catch {
    return
  }
  completeSubmitting.value = true
  try {
    const payload: DisposalCompletePayload = {
      method: completeForm.method,
      residualValue: completeForm.residualValue ?? null,
      disposedAt: completeForm.disposedAt
        ? dayjs(completeForm.disposedAt).format('YYYY-MM-DDTHH:mm:ssZ')
        : undefined,
      note: completeForm.note.trim() || undefined
    }
    await disposalsApi.complete(completeTarget.value.id, payload)
    ElMessage.success('处置已完成，资产状态已变更为「已报废」')
    completeVisible.value = false
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    completeSubmitting.value = false
  }
}

// ───────────── 发起报废申请 ─────────────
const canSearchAssets = computed(() => has('assets:read'))

const createVisible = ref(false)
const createSubmitting = ref(false)
const createFormRef = ref<FormInstance>()

const createForm = reactive({
  assetId: null as number | null,
  reason: '',
  method: '' as '' | DisposalMethod,
  residualValue: undefined as number | undefined,
  note: ''
})

const createRules = computed<FormRules>(() => ({
  assetId: [{ required: true, message: '请选择要报废的资产', trigger: 'change' }],
  reason: [
    { required: true, message: '请输入处置原因', trigger: 'blur' },
    { max: 2000, message: '处置原因不能超过 2000 个字符', trigger: 'blur' }
  ],
  note: [{ max: 2000, message: '备注不能超过 2000 个字符', trigger: 'blur' }]
}))

const assetSearchResults = ref<Asset[]>([])
const selectedAsset = ref<Asset | null>(null)
const assetSearching = ref(false)
let assetSearchSeq = 0
let assetSearchTimer: ReturnType<typeof setTimeout> | null = null

const assetOptions = computed<Asset[]>(() => {
  const selected = selectedAsset.value
  const results = assetSearchResults.value
  if (selected && !results.some(asset => asset.id === selected.id)) return [selected, ...results]
  return results
})

async function runAssetSearch(keyword: string) {
  if (!canSearchAssets.value) return
  const seq = (assetSearchSeq += 1)
  assetSearching.value = true
  try {
    const res = await assetsApi.list({
      keyword: keyword || undefined,
      page: 1,
      page_size: 20
    })
    if (seq !== assetSearchSeq) return
    assetSearchResults.value = res.data?.items || []
  } catch {
    if (seq === assetSearchSeq) assetSearchResults.value = []
  } finally {
    if (seq === assetSearchSeq) assetSearching.value = false
  }
}

function onAssetSearch(query: string) {
  if (assetSearchTimer) clearTimeout(assetSearchTimer)
  assetSearchTimer = setTimeout(() => {
    assetSearchTimer = null
    runAssetSearch((query || '').trim())
  }, 300)
}

function onAssetChange(id: number | null) {
  if (id === null || id === undefined) {
    selectedAsset.value = null
    return
  }
  const hit = assetSearchResults.value.find(asset => asset.id === id)
  if (hit) {
    selectedAsset.value = hit
  } else if (selectedAsset.value?.id !== id) {
    selectedAsset.value = null
  }
}

function openCreateDialog() {
  createVisible.value = true
  // 打开时先拉一页默认结果，便于直接选择
  runAssetSearch('')
}

function resetCreateForm() {
  createFormRef.value?.resetFields()
  createForm.assetId = null
  createForm.reason = ''
  createForm.method = ''
  createForm.residualValue = undefined
  createForm.note = ''
  selectedAsset.value = null
  assetSearchResults.value = []
  assetSearchSeq += 1
  if (assetSearchTimer) {
    clearTimeout(assetSearchTimer)
    assetSearchTimer = null
  }
  assetSearching.value = false
}

async function submitCreate() {
  if (createSubmitting.value || !createFormRef.value) return
  const valid = await createFormRef.value.validate().catch(() => false)
  if (!valid) return
  if (createForm.assetId === null || createForm.assetId === undefined) return
  createSubmitting.value = true
  try {
    const payload: DisposalCreatePayload = {
      assetId: createForm.assetId,
      reason: createForm.reason.trim(),
      method: createForm.method || undefined,
      residualValue: createForm.residualValue ?? null,
      note: createForm.note.trim() || undefined
    }
    await disposalsApi.create(payload)
    ElMessage.success('报废申请已提交')
    createVisible.value = false
    pagination.page = 1
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    createSubmitting.value = false
  }
}

onMounted(() => {
  fetchList()
})

onBeforeUnmount(() => {
  if (assetSearchTimer) clearTimeout(assetSearchTimer)
})
</script>

<style scoped>
.disposal-page {
  max-width: 1400px;
  margin: 0 auto;
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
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
  flex-wrap: wrap;
  gap: 10px;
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

.asset-link {
  color: var(--el-color-primary);
  text-decoration: none;
}

.asset-link:hover {
  text-decoration: underline;
}

.text-muted {
  color: var(--text-muted);
}

.action-group {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
}

.action-tip {
  display: inline-flex;
}

.form-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.4;
}

.form-static {
  font-size: 14px;
  color: var(--text-primary);
  word-break: break-word;
}

.dialog-alert {
  margin-bottom: 14px;
}

@media (max-width: 768px) {
  .page-header {
    flex-direction: column;
    align-items: flex-start;
    gap: 10px;
  }
  .filter-bar {
    gap: 8px;
  }
  .filter-bar > .el-select {
    width: 100% !important;
  }
  .pagination-wrapper {
    justify-content: center;
  }
}
</style>
