<template>
  <div class="asset-transfer-page page-container">
    <div class="page-header">
      <div class="page-header__main">
        <h1 class="page-title">领用与调拨</h1>
        <p class="page-sub">资产领用、调拨、归还记录与逾期未归还提醒</p>
      </div>
      <div v-if="canWrite" class="header-actions">
        <el-button type="primary" :icon="Plus" @click="openDialog('assign')">领用</el-button>
        <el-button type="warning" plain :icon="RefreshRight" @click="openDialog('transfer')">调拨</el-button>
        <el-button plain :icon="RefreshLeft" @click="openDialog('revoke')">归还</el-button>
      </div>
    </div>

    <!-- ── 逾期未归还 ── -->
    <el-card class="section-card overdue-card" shadow="never">
      <template #header>
        <div class="card-head">
          <div class="card-head__left">
            <span class="card-title">逾期未归还</span>
            <span v-if="overdueReady && overdueTotal > 0" class="count-badge">{{ overdueTotal }}</span>
          </div>
          <el-button type="primary" link :loading="overdueLoading" @click="fetchOverdue">刷新</el-button>
        </div>
      </template>

      <el-alert v-if="overdueError && !overdueReady" type="error" :closable="false" show-icon class="load-error">
        <template #title>
          <span>逾期记录加载失败</span>
          <el-button type="primary" link size="small" :loading="overdueLoading" @click="fetchOverdue">重试</el-button>
        </template>
      </el-alert>
      <div v-else-if="overdueLoading && !overdueReady" class="overdue-skeleton">
        <el-skeleton :rows="3" animated />
      </div>
      <el-empty v-else-if="overdueItems.length === 0" description="暂无逾期未归还的领用记录" :image-size="70" />
      <template v-else>
        <el-alert
          v-if="overdueError"
          class="load-error"
          type="warning"
          :closable="false"
          show-icon
          title="刷新逾期记录失败，当前为上次加载结果"
        />
        <el-table :data="overdueItems" stripe size="small" class="record-table">
          <el-table-column label="资产编号" width="150" fixed="left">
            <template #default="{ row }">
              <router-link :to="`/assets/${row.assetId}`" class="asset-link">
                {{ row.assetCode || '查看资产' }}
              </router-link>
            </template>
          </el-table-column>
          <el-table-column label="资产名称" min-width="160" show-overflow-tooltip>
            <template #default="{ row }">{{ row.assetName || '—' }}</template>
          </el-table-column>
          <el-table-column label="使用人" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.userName || '—' }}</template>
          </el-table-column>
          <el-table-column label="预计归还日" width="120">
            <template #default="{ row }">{{ formatDateOnly(row.expectedReturnDate) }}</template>
          </el-table-column>
          <el-table-column label="逾期天数" width="110" align="center">
            <template #default="{ row }">
              <span class="overdue-days">{{ row.daysOverdue }} 天</span>
            </template>
          </el-table-column>
          <el-table-column v-if="canWrite" label="操作" width="90" fixed="right">
            <template #default="{ row }">
              <el-button type="primary" link size="small" @click="openRevokeForOverdue(row)">归还</el-button>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无逾期未归还的领用记录" :image-size="70" />
          </template>
        </el-table>
        <div v-if="overdueTotal > overdueItems.length" class="table-foot">
          仅显示前 {{ overdueItems.length }} 条，共 {{ overdueTotal }} 条
        </div>
      </template>
    </el-card>

    <!-- ── 筛选 ── -->
    <el-card class="section-card" shadow="never">
      <el-form inline class="filter-form" @submit.prevent="handleSearch">
        <el-form-item label="关键词">
          <el-input
            v-model="filters.keyword"
            placeholder="搜索转移原因"
            clearable
            @clear="handleSearch"
          />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="loading" @click="handleSearch">搜索</el-button>
          <el-button @click="resetFilters">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- ── 转移记录 ── -->
    <el-card class="section-card" shadow="never">
      <template #header>
        <div class="card-head">
          <span class="card-title">转移记录</span>
          <el-button type="primary" link :loading="loading" @click="fetchTransfers">刷新</el-button>
        </div>
      </template>

      <el-alert v-if="loadError" type="error" :closable="false" show-icon class="load-error">
        <template #title>
          <span>转移记录加载失败，请稍后重试</span>
          <el-button type="primary" link size="small" :loading="loading" @click="fetchTransfers">重试</el-button>
        </template>
      </el-alert>

      <el-table :data="transfers" v-loading="loading" stripe size="small" class="record-table">
        <el-table-column label="资产" min-width="160" fixed="left">
          <template #default="{ row }">
            <router-link v-if="row.assetId" :to="`/assets/${row.assetId}`" class="asset-link">
              {{ row.assetName || '查看资产' }}
            </router-link>
            <span v-else>{{ row.assetName || '—' }}</span>
          </template>
        </el-table-column>
        <el-table-column label="类型" width="84" align="center">
          <template #default="{ row }">
            <el-tag size="small" :type="transferTypeTag(row.transferType)" effect="light">
              {{ transferTypeLabel(row.transferType) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="原使用人" width="110" show-overflow-tooltip>
          <template #default="{ row }">{{ row.fromUserName || '—' }}</template>
        </el-table-column>
        <el-table-column label="原部门" width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.fromDepartmentName || '—' }}</template>
        </el-table-column>
        <el-table-column label="新使用人" width="110" show-overflow-tooltip>
          <template #default="{ row }">{{ row.toUserName || '—' }}</template>
        </el-table-column>
        <el-table-column label="新部门" width="120" show-overflow-tooltip>
          <template #default="{ row }">{{ row.toDepartmentName || '—' }}</template>
        </el-table-column>
        <el-table-column label="预计归还日" width="115">
          <template #default="{ row }">{{ formatDateOnly(row.expectedReturnDate) }}</template>
        </el-table-column>
        <el-table-column label="实际归还时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.returnedAt) }}</template>
        </el-table-column>
        <el-table-column label="原因" min-width="150" show-overflow-tooltip>
          <template #default="{ row }">{{ row.reason || '—' }}</template>
        </el-table-column>
        <el-table-column label="操作人" width="100" show-overflow-tooltip>
          <template #default="{ row }">{{ row.operatorName || '—' }}</template>
        </el-table-column>
        <el-table-column label="时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无转移记录" :image-size="70" />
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
          @current-change="fetchTransfers"
        />
      </div>
    </el-card>

    <!-- ── 领用 / 调拨 / 归还 ── -->
    <el-dialog
      v-model="dialogVisible"
      :title="dialogTitle"
      width="min(92vw, 560px)"
      :close-on-click-modal="!submitting"
      :close-on-press-escape="!submitting"
      :show-close="!submitting"
      @closed="onDialogClosed"
    >
      <el-alert
        v-if="mode === 'revoke'"
        class="dialog-alert"
        type="warning"
        :closable="false"
        show-icon
        title="归还后资产回到闲置状态，并关闭该资产未归还的领用记录。"
      />

      <el-form ref="formRef" :model="form" :rules="formRules" label-width="96px" @submit.prevent>
        <el-form-item label="资产" prop="assetId">
          <template v-if="canSearchAssets">
            <el-select
              v-model="form.assetId"
              filterable
              remote
              remote-show-suffix
              :remote-method="onAssetSearch"
              :loading="assetSearching"
              placeholder="输入资产名称或编号搜索"
              style="width: 100%"
              @change="onAssetChange"
            >
              <el-option
                v-for="opt in assetOptions"
                :key="opt.id"
                :label="opt.label"
                :value="opt.id"
              />
            </el-select>
            <div class="form-hint">输入名称或编号远程搜索，最多显示 20 条</div>
          </template>
          <template v-else>
            <el-input :model-value="form.assetId ? String(form.assetId) : ''" disabled placeholder="无资产查询权限" />
            <div class="form-hint">当前账号无资产查询权限（assets:read），无法选择资产</div>
          </template>
        </el-form-item>

        <!-- 领用 / 调拨：目标使用人 -->
        <el-form-item v-if="mode !== 'revoke'" label="目标使用人" prop="toUserId">
          <template v-if="canSearchUsers">
            <el-select
              v-model="form.toUserId"
              filterable
              remote
              remote-show-suffix
              clearable
              :remote-method="onUserSearch"
              :loading="userSearching"
              placeholder="输入姓名或用户名搜索"
              style="width: 100%"
            >
              <el-option
                v-for="opt in userOptions"
                :key="opt.id"
                :label="opt.label"
                :value="opt.id"
              />
            </el-select>
            <div class="form-hint">
              {{ mode === 'assign' ? '领用必须指定使用人' : '调拨可选，使用人与目标部门至少填写一项' }}
            </div>
          </template>
          <template v-else>
            <el-input-number
              v-model="form.toUserId"
              :min="1"
              :precision="0"
              :controls="false"
              placeholder="请输入使用人 ID"
              style="width: 100%"
            />
            <div class="form-hint">
              当前账号无用户查看权限（users:read），无法按姓名搜索，请直接填写使用人 ID
            </div>
          </template>
        </el-form-item>

        <!-- 调拨：目标部门 -->
        <el-form-item v-if="mode === 'transfer'" label="目标部门" prop="toDepartmentId">
          <template v-if="canSearchDepts">
            <el-select
              v-model="form.toDepartmentId"
              filterable
              remote
              remote-show-suffix
              clearable
              :remote-method="onDeptSearch"
              :loading="deptSearching"
              placeholder="输入部门名称搜索"
              style="width: 100%"
            >
              <el-option
                v-for="opt in deptOptions"
                :key="opt.id"
                :label="opt.label"
                :value="opt.id"
              />
            </el-select>
            <div class="form-hint">使用人与目标部门至少填写一项</div>
          </template>
          <template v-else>
            <el-input-number
              v-model="form.toDepartmentId"
              :min="1"
              :precision="0"
              :controls="false"
              placeholder="请输入部门 ID"
              style="width: 100%"
            />
            <div class="form-hint">当前账号无部门查看权限（departments:read），请直接填写部门 ID</div>
          </template>
        </el-form-item>

        <!-- 领用：预计归还日 -->
        <el-form-item v-if="mode === 'assign'" label="预计归还日" prop="expectedReturnDate">
          <el-date-picker
            v-model="form.expectedReturnDate"
            type="date"
            value-format="YYYY-MM-DD"
            placeholder="选填，选择预计归还日期"
            style="width: 100%"
          />
        </el-form-item>

        <el-form-item label="原因" prop="reason">
          <el-input
            v-model="form.reason"
            type="textarea"
            :rows="3"
            maxlength="500"
            show-word-limit
            placeholder="选填，最多 500 字"
          />
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button :disabled="submitting" @click="dialogVisible = false">取消</el-button>
        <el-button
          :type="mode === 'revoke' ? 'danger' : 'primary'"
          :loading="submitting"
          :disabled="submitting || !canSearchAssets"
          @click="submitForm"
        >
          {{ submitLabel }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import dayjs from 'dayjs'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { Plus, RefreshLeft, RefreshRight } from '@element-plus/icons-vue'
import { usePermissions } from '@/composables/usePermissions'
import { assetsApi } from '@/api/assets'
import { usersApi } from '@/api/users'
import { departmentsApi } from '@/api/departments'
import {
  assetTransfersApi,
  TRANSFER_TYPE_LABELS,
  type AssetTransferLogItem,
  type TransferRequest,
  type TransferType
} from '@/api/assetTransfers'
import { overdueApi, type OverdueTransferItem } from '@/api/lifecycle'

const { has } = usePermissions()

const canWrite = computed(() => has('transfers:write'))
const canSearchAssets = computed(() => has('assets:read'))
const canSearchUsers = computed(() => has('users:read'))
const canSearchDepts = computed(() => has('departments:read'))

// ───────────── 格式 / 标签 ─────────────
function formatDateOnly(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD') : '—'
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : '—'
}

function transferTypeLabel(type: string | null | undefined): string {
  if (!type) return '—'
  return TRANSFER_TYPE_LABELS[type as TransferType] ?? type
}

function transferTypeTag(type: string | null | undefined): 'success' | 'info' | 'warning' | 'danger' | 'primary' {
  const map: Record<string, 'success' | 'info' | 'warning' | 'danger' | 'primary'> = {
    assign: 'success',
    transfer: 'warning',
    revoke: 'info'
  }
  return map[type || ''] || 'info'
}

// ───────────── 逾期未归还 ─────────────
const overdueItems = ref<OverdueTransferItem[]>([])
const overdueTotal = ref(0)
const overdueLoading = ref(false)
const overdueReady = ref(false)
const overdueError = ref(false)

async function fetchOverdue() {
  if (!has('transfers:read') || overdueLoading.value) return
  overdueLoading.value = true
  overdueError.value = false
  try {
    const res = await overdueApi.list({ page: 1, pageSize: 100 })
    overdueItems.value = res.data?.items || []
    overdueTotal.value = res.data?.total || 0
    overdueReady.value = true
  } catch {
    // 错误提示由请求拦截器统一处理
    overdueError.value = true
  } finally {
    overdueLoading.value = false
  }
}

// ───────────── 转移记录列表 ─────────────
const loading = ref(false)
const loadError = ref(false)
const transfers = ref<AssetTransferLogItem[]>([])

const filters = reactive({
  keyword: ''
})

const pagination = reactive({
  page: 1,
  pageSize: 20,
  total: 0
})

async function fetchTransfers() {
  if (loading.value) return
  loading.value = true
  loadError.value = false
  try {
    const res = await assetTransfersApi.list({
      page: pagination.page,
      page_size: pagination.pageSize,
      keyword: filters.keyword || undefined
    })
    transfers.value = res.data?.items || []
    pagination.total = res.data?.total || 0
  } catch {
    // 错误提示由请求拦截器统一处理；保留已有数据并显示重试
    loadError.value = true
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  pagination.page = 1
  fetchTransfers()
}

function resetFilters() {
  filters.keyword = ''
  pagination.page = 1
  fetchTransfers()
}

function handleSizeChange() {
  pagination.page = 1
  fetchTransfers()
}

// ───────────── 对话框 ─────────────
type TransferMode = TransferType

const mode = ref<TransferMode>('assign')
const dialogVisible = ref(false)
const submitting = ref(false)
const formRef = ref<FormInstance>()

const form = reactive({
  assetId: undefined as number | undefined,
  toUserId: undefined as number | undefined,
  toDepartmentId: undefined as number | undefined,
  expectedReturnDate: null as string | null,
  reason: ''
})

const dialogTitle = computed(() => {
  if (mode.value === 'assign') return '资产领用'
  if (mode.value === 'transfer') return '资产调拨'
  return '资产归还'
})

const submitLabel = computed(() => {
  if (mode.value === 'assign') return '确认领用'
  if (mode.value === 'transfer') return '确认调拨'
  return '确认归还'
})

const formRules = computed<FormRules>(() => {
  const rules: FormRules = {
    reason: [{ max: 500, message: '原因不能超过 500 个字符', trigger: 'blur' }]
  }
  if (canSearchAssets.value) {
    rules.assetId = [{ required: true, message: '请选择资产', trigger: 'change' }]
  }
  if (mode.value === 'assign' && canSearchUsers.value) {
    rules.toUserId = [{ required: true, message: '领用必须指定使用人', trigger: 'change' }]
  }
  return rules
})

// ───────────── 资产远程搜索 ─────────────
interface AssetOption {
  id: number
  name: string
  assetCode: string
}

const assetResults = ref<AssetOption[]>([])
const selectedAsset = ref<AssetOption | null>(null)
const assetSearching = ref(false)
let assetSeq = 0
let assetTimer: ReturnType<typeof setTimeout> | null = null

const assetOptions = computed(() => {
  const options = assetResults.value.map(asset => ({
    id: asset.id,
    label: `${asset.name}（${asset.assetCode || '无编号'}）`
  }))
  const selected = selectedAsset.value
  if (selected && !options.some(opt => opt.id === selected.id)) {
    options.unshift({
      id: selected.id,
      label: `${selected.name}（${selected.assetCode || '无编号'}）`
    })
  }
  return options
})

async function runAssetSearch(keyword: string) {
  if (!canSearchAssets.value) return
  const seq = (assetSeq += 1)
  assetSearching.value = true
  try {
    const res = await assetsApi.list({
      keyword: keyword || undefined,
      page: 1,
      page_size: 20
    })
    if (seq !== assetSeq) return
    assetResults.value = (res.data?.items || []).map(asset => ({
      id: asset.id,
      name: asset.name,
      assetCode: asset.assetCode
    }))
  } catch {
    if (seq === assetSeq) assetResults.value = []
  } finally {
    if (seq === assetSeq) assetSearching.value = false
  }
}

function onAssetSearch(query: string) {
  if (assetTimer) clearTimeout(assetTimer)
  assetTimer = setTimeout(() => {
    assetTimer = null
    runAssetSearch((query || '').trim())
  }, 300)
}

function onAssetChange(id: number | undefined) {
  if (id === undefined || id === null) {
    selectedAsset.value = null
    return
  }
  const hit = assetResults.value.find(asset => asset.id === id)
  if (hit) {
    selectedAsset.value = hit
  } else if (selectedAsset.value?.id !== id) {
    selectedAsset.value = null
  }
}

// ───────────── 用户远程搜索 ─────────────
const userResults = ref<Array<{ id: number; label: string }>>([])
const userSearching = ref(false)
let userSeq = 0
let userTimer: ReturnType<typeof setTimeout> | null = null

const userOptions = computed(() => userResults.value)

async function runUserSearch(keyword: string) {
  if (!canSearchUsers.value) return
  const seq = (userSeq += 1)
  userSearching.value = true
  try {
    const res = await usersApi.list({
      keyword: keyword || undefined,
      page: 1,
      page_size: 20
    })
    if (seq !== userSeq) return
    userResults.value = (res.data?.items || []).map(user => ({
      id: user.id,
      label: user.fullName ? `${user.fullName}（${user.username}）` : user.username
    }))
  } catch {
    if (seq === userSeq) userResults.value = []
  } finally {
    if (seq === userSeq) userSearching.value = false
  }
}

function onUserSearch(query: string) {
  if (userTimer) clearTimeout(userTimer)
  userTimer = setTimeout(() => {
    userTimer = null
    runUserSearch((query || '').trim())
  }, 300)
}

// ───────────── 部门远程搜索 ─────────────
const deptResults = ref<Array<{ id: number; label: string }>>([])
const deptSearching = ref(false)
let deptSeq = 0
let deptTimer: ReturnType<typeof setTimeout> | null = null

const deptOptions = computed(() => deptResults.value)

async function runDeptSearch(keyword: string) {
  if (!canSearchDepts.value) return
  const seq = (deptSeq += 1)
  deptSearching.value = true
  try {
    const res = await departmentsApi.list({
      keyword: keyword || undefined,
      page: 1,
      page_size: 20
    })
    if (seq !== deptSeq) return
    deptResults.value = (res.data?.items || []).map(dept => ({
      id: dept.id,
      label: dept.name
    }))
  } catch {
    if (seq === deptSeq) deptResults.value = []
  } finally {
    if (seq === deptSeq) deptSearching.value = false
  }
}

function onDeptSearch(query: string) {
  if (deptTimer) clearTimeout(deptTimer)
  deptTimer = setTimeout(() => {
    deptTimer = null
    runDeptSearch((query || '').trim())
  }, 300)
}

// ───────────── 打开 / 重置 ─────────────
function clearRemoteTimers() {
  if (assetTimer) {
    clearTimeout(assetTimer)
    assetTimer = null
  }
  if (userTimer) {
    clearTimeout(userTimer)
    userTimer = null
  }
  if (deptTimer) {
    clearTimeout(deptTimer)
    deptTimer = null
  }
}

function invalidateSearches() {
  assetSeq += 1
  userSeq += 1
  deptSeq += 1
  assetSearching.value = false
  userSearching.value = false
  deptSearching.value = false
}

function resetFormState() {
  formRef.value?.clearValidate()
  form.assetId = undefined
  form.toUserId = undefined
  form.toDepartmentId = undefined
  form.expectedReturnDate = null
  form.reason = ''
  selectedAsset.value = null
  assetResults.value = []
  userResults.value = []
  deptResults.value = []
}

function openDialog(next: TransferMode) {
  if (!canWrite.value) return
  mode.value = next
  clearRemoteTimers()
  invalidateSearches()
  resetFormState()
  dialogVisible.value = true
  if (canSearchAssets.value) runAssetSearch('')
  if (next !== 'revoke' && canSearchUsers.value) runUserSearch('')
  if (next === 'transfer' && canSearchDepts.value) runDeptSearch('')
  nextTick(() => formRef.value?.clearValidate())
}

function openRevokeForOverdue(row: OverdueTransferItem) {
  if (!canWrite.value) return
  mode.value = 'revoke'
  clearRemoteTimers()
  invalidateSearches()
  resetFormState()
  selectedAsset.value = { id: row.assetId, name: row.assetName, assetCode: row.assetCode }
  form.assetId = row.assetId
  dialogVisible.value = true
  if (canSearchAssets.value) runAssetSearch('')
  nextTick(() => formRef.value?.clearValidate())
}

function onDialogClosed() {
  clearRemoteTimers()
  invalidateSearches()
  resetFormState()
}

// ───────────── 提交 ─────────────
async function submitForm() {
  if (submitting.value) return
  if (!canSearchAssets.value) {
    ElMessage.warning('当前账号无资产查询权限，无法提交')
    return
  }
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid || submitting.value) return
  if (form.assetId === undefined || form.assetId === null) return

  if (mode.value === 'assign' && !form.toUserId) {
    ElMessage.warning('领用必须指定使用人')
    return
  }
  if (mode.value === 'transfer' && !form.toUserId && !form.toDepartmentId) {
    ElMessage.warning('调拨需至少选择目标使用人或目标部门')
    return
  }

  if (mode.value === 'revoke') {
    submitting.value = true
    try {
      await ElMessageBox.confirm(
        '归还后资产回到闲置状态，并关闭该资产未归还的领用记录。确认归还？',
        '归还确认',
        { type: 'warning', confirmButtonText: '确认归还', cancelButtonText: '取消' }
      )
    } catch {
      // 用户取消
      submitting.value = false
      return
    }
  } else {
    submitting.value = true
  }

  try {
    const payload: TransferRequest = {
      asset_id: form.assetId,
      transfer_type: mode.value
    }
    if (mode.value === 'assign') {
      if (form.toUserId) payload.to_user_id = form.toUserId
      if (form.expectedReturnDate) payload.expected_return_date = form.expectedReturnDate
    } else if (mode.value === 'transfer') {
      if (form.toUserId) payload.to_user_id = form.toUserId
      if (form.toDepartmentId) payload.to_department_id = form.toDepartmentId
    }
    const reason = form.reason.trim()
    if (reason) payload.reason = reason

    await assetTransfersApi.create(payload)
    ElMessage.success(
      mode.value === 'assign' ? '领用成功' : mode.value === 'transfer' ? '调拨成功' : '归还成功'
    )
    dialogVisible.value = false
    pagination.page = 1
    await Promise.all([fetchTransfers(), fetchOverdue()])
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    submitting.value = false
  }
}

onMounted(() => {
  fetchTransfers()
  fetchOverdue()
})

onBeforeUnmount(() => {
  clearRemoteTimers()
  invalidateSearches()
})
</script>

<style scoped>
.asset-transfer-page {
  max-width: 1400px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.page-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
}

.page-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-muted);
}

.header-actions {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.section-card {
  border-radius: var(--radius-md) !important;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.card-head__left {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.count-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: var(--radius-full);
  background: var(--el-color-danger);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

.filter-form :deep(.el-form-item) {
  margin-bottom: 0;
}

.load-error {
  margin-bottom: var(--space-3);
}

.overdue-skeleton {
  padding: var(--space-2) 0;
}

.record-table {
  width: 100%;
}

.overdue-days {
  color: var(--el-color-danger);
  font-weight: 600;
}

.asset-link {
  color: var(--el-color-primary);
  text-decoration: none;
}

.asset-link:hover {
  text-decoration: underline;
}

.table-foot {
  margin-top: var(--space-2);
  font-size: 12px;
  color: var(--text-muted);
}

.pagination-wrapper {
  display: flex;
  justify-content: flex-end;
  padding: var(--space-4) 0 0;
}

.dialog-alert {
  margin-bottom: var(--space-3);
}

.form-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.4;
}

@media (max-width: 1024px) {
  .asset-transfer-page {
    gap: var(--space-3);
  }
}

@media (max-width: 768px) {
  .page-header {
    flex-direction: column;
    align-items: flex-start;
  }
  .filter-form :deep(.el-form-item) {
    margin-bottom: var(--space-2);
  }
  .filter-form :deep(.el-input) {
    width: 100%;
  }
  .pagination-wrapper {
    justify-content: center;
  }
}
</style>
