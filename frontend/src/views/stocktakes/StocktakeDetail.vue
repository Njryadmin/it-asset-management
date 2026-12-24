<template>
  <div class="stocktake-detail page-container">
    <div class="top-bar">
      <el-button @click="goList">
        <el-icon><ArrowLeft /></el-icon>
        返回盘点列表
      </el-button>
      <el-button v-if="stocktakeId !== null" :loading="refreshing" :disabled="refreshing" @click="refreshAll">
        <el-icon><Refresh /></el-icon>
        刷新
      </el-button>
    </div>

    <!-- 无效 ID -->
    <el-card v-if="stocktakeId === null" class="info-card" shadow="never">
      <el-empty description="无效的盘点单编号">
        <el-button type="primary" @click="goList">返回盘点列表</el-button>
      </el-empty>
    </el-card>

    <template v-else>
      <!-- 顶部信息卡 -->
      <el-card class="info-card" shadow="never">
        <template #header>
          <div class="info-card-header">
            <div class="info-card-title">
              <span class="card-title">盘点单</span>
              <template v-if="detail">
                <span class="detail-code">{{ detail.code }}</span>
                <span class="detail-name">{{ detail.name }}</span>
                <el-tag :type="statusTagType(detail.status)" size="small">{{ statusLabel(detail.status) }}</el-tag>
              </template>
            </div>
            <div v-if="detail && has('stocktakes:write')" class="info-card-actions">
              <el-button
                v-if="detail.status === 'draft'"
                type="primary"
                size="small"
                :loading="actionBusy === 'start'"
                :disabled="actionBusy !== null"
                @click="handleStart"
              >开始盘点</el-button>
              <template v-else-if="detail.status === 'in_progress'">
                <el-button
                  type="success"
                  size="small"
                  :loading="actionBusy === 'complete'"
                  :disabled="actionBusy !== null"
                  @click="handleComplete"
                >完成盘点</el-button>
                <el-button
                  type="danger"
                  plain
                  size="small"
                  :loading="actionBusy === 'cancel'"
                  :disabled="actionBusy !== null"
                  @click="handleCancel"
                >取消盘点</el-button>
              </template>
            </div>
          </div>
        </template>

        <el-alert
          v-if="detailError"
          class="load-error"
          type="error"
          :title="detailError"
          :closable="false"
          show-icon
        >
          <template #default>
            <el-button type="primary" link @click="refreshAll">重新加载</el-button>
          </template>
        </el-alert>

        <el-skeleton v-if="!detail && detailLoading" :rows="4" animated />
        <el-empty v-else-if="!detail && !detailError" description="暂无盘点单信息" :image-size="80" />
        <div v-else-if="detail" class="info-grid">
          <div class="info-item">
            <span class="info-label">盘点单号</span>
            <span class="info-value">{{ detail.code || '—' }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">盘点名称</span>
            <span class="info-value">{{ detail.name || '—' }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">状态</span>
            <span class="info-value">
              <el-tag :type="statusTagType(detail.status)" size="small">{{ statusLabel(detail.status) }}</el-tag>
            </span>
          </div>
          <div class="info-item">
            <span class="info-label">盘点范围</span>
            <span class="info-value">{{ scopeText(detail) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">创建人</span>
            <span class="info-value">{{ detail.creatorName || '—' }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">创建时间</span>
            <span class="info-value">{{ formatDateTime(detail.createdAt) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">开始时间</span>
            <span class="info-value">{{ formatDateTime(detail.startedAt) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">完成时间</span>
            <span class="info-value">{{ formatDateTime(detail.completedAt) }}</span>
          </div>
          <div class="info-item info-item--full">
            <span class="info-label">备注</span>
            <span class="info-value">{{ detail.note || '—' }}</span>
          </div>
        </div>
      </el-card>

      <!-- 统计卡 -->
      <div v-if="detail" class="stats-grid">
        <div v-for="card in statCards" :key="card.key" class="stat-card" :class="card.className">
          <div class="stat-value">{{ card.value }}</div>
          <div class="stat-label">{{ card.label }}</div>
        </div>
      </div>

      <!-- 明细表 -->
      <el-card class="table-card" shadow="never">
        <template #header>
          <div class="table-header">
            <span class="card-title">盘点明细</span>
            <el-radio-group v-model="filters.result" size="small" class="result-filter" @change="searchLines">
              <el-radio-button v-for="opt in RESULT_FILTER_OPTIONS" :key="opt.value" :value="opt.value">
                {{ opt.label }}
              </el-radio-button>
            </el-radio-group>
          </div>
        </template>

        <el-alert
          v-if="linesError"
          class="load-error"
          type="error"
          :title="linesError"
          :closable="false"
          show-icon
        >
          <template #default>
            <el-button type="primary" link @click="fetchLines">重新加载</el-button>
          </template>
        </el-alert>

        <el-table :data="lines" v-loading="linesLoading" stripe size="small" class="lines-table">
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
          <el-table-column label="账面状态" width="96" align="center">
            <template #default="{ row }">{{ assetStatusText(row.expectedStatus) }}</template>
          </el-table-column>
          <el-table-column label="账面部门" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.expectedDepartmentName || '—' }}</template>
          </el-table-column>
          <el-table-column label="账面使用人" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.expectedUserName || '—' }}</template>
          </el-table-column>
          <el-table-column label="实盘状态" width="96" align="center">
            <template #default="{ row }">{{ assetStatusText(row.actualStatus) }}</template>
          </el-table-column>
          <el-table-column label="实盘部门" width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.actualDepartmentName || '—' }}</template>
          </el-table-column>
          <el-table-column label="实盘使用人" width="110" show-overflow-tooltip>
            <template #default="{ row }">{{ row.actualUserName || '—' }}</template>
          </el-table-column>
          <el-table-column label="结果" width="96" align="center">
            <template #default="{ row }">
              <el-tag :type="resultTagType(row.result)" size="small">{{ resultLabel(row.result) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="备注" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.note || '—' }}</template>
          </el-table-column>
          <el-table-column label="盘点人" width="100" show-overflow-tooltip>
            <template #default="{ row }">{{ row.checkedByName || '—' }}</template>
          </el-table-column>
          <el-table-column label="盘点时间" width="150">
            <template #default="{ row }">{{ formatDateTime(row.checkedAt) }}</template>
          </el-table-column>
          <el-table-column v-if="has('stocktakes:write')" label="操作" width="90" fixed="right" align="center">
            <template #default="{ row }">
              <el-tooltip :disabled="canEdit" :content="editDisabledReason || '登记盘点结果'" placement="top">
                <span class="action-tip">
                  <el-button type="primary" link size="small" :disabled="!canEdit" @click="openCheckDialog(row)">
                    {{ row.result === 'pending' ? '登记' : '修改' }}
                  </el-button>
                </span>
              </el-tooltip>
            </template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无盘点明细" :image-size="80" />
          </template>
        </el-table>

        <div class="pagination-wrapper">
          <el-pagination
            v-model:current-page="pagination.page"
            v-model:page-size="pagination.pageSize"
            :total="pagination.total"
            :page-sizes="[10, 20, 50, 100]"
            layout="total, sizes, prev, pager, next"
            @size-change="handleLineSizeChange"
            @current-change="fetchLines"
          />
        </div>
      </el-card>
    </template>

    <!-- 登记盘点结果 -->
    <el-dialog
      v-model="checkVisible"
      title="登记盘点结果"
      width="min(92vw, 560px)"
      :close-on-click-modal="!checkSubmitting"
      :close-on-press-escape="!checkSubmitting"
      @closed="resetCheckForm"
    >
      <el-form ref="checkFormRef" :model="checkForm" :rules="checkRules" label-width="96px">
        <el-form-item label="资产">
          <span class="form-static">
            {{ checkTarget?.assetName || '—' }}（{{ checkTarget?.assetCode || '—' }}）
          </span>
        </el-form-item>
        <el-form-item label="账面信息">
          <span class="form-static form-static--muted">
            {{ assetStatusText(checkTarget?.expectedStatus) }} ·
            {{ checkTarget?.expectedDepartmentName || '无部门' }} ·
            {{ checkTarget?.expectedUserName || '无使用人' }}
          </span>
        </el-form-item>
        <el-form-item label="盘点结果" prop="result">
          <el-radio-group v-model="checkForm.result">
            <el-radio-button value="match">{{ STOCKTAKE_RESULT_LABELS.match }}</el-radio-button>
            <el-radio-button value="missing">{{ STOCKTAKE_RESULT_LABELS.missing }}</el-radio-button>
            <el-radio-button value="moved">{{ STOCKTAKE_RESULT_LABELS.moved }}</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="实盘状态" prop="actualStatus">
          <el-select v-model="checkForm.actualStatus" clearable placeholder="选填" style="width: 100%">
            <el-option v-for="opt in statusOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="实盘部门" prop="actualDepartmentId">
          <el-select
            v-model="checkForm.actualDepartmentId"
            clearable
            filterable
            :loading="deptLoading"
            :disabled="deptDenied"
            placeholder="选填"
            style="width: 100%"
          >
            <el-option v-for="opt in deptOptions" :key="opt.id" :label="opt.label" :value="opt.id" />
          </el-select>
          <div v-if="deptDenied" class="form-hint">当前账号没有读取部门列表的权限</div>
        </el-form-item>
        <el-form-item label="实盘使用人" prop="actualUserId">
          <el-select
            v-model="checkForm.actualUserId"
            clearable
            filterable
            :loading="userLoading"
            :disabled="userDenied"
            placeholder="选填"
            style="width: 100%"
          >
            <el-option v-for="opt in userOptions" :key="opt.id" :label="opt.label" :value="opt.id" />
          </el-select>
          <div v-if="userDenied" class="form-hint">当前账号没有读取用户列表的权限</div>
        </el-form-item>
        <el-form-item label="备注" prop="note">
          <el-input
            v-model="checkForm.note"
            type="textarea"
            :rows="3"
            maxlength="1000"
            show-word-limit
            placeholder="选填，最多 1000 字"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="checkSubmitting" @click="checkVisible = false">取消</el-button>
        <el-button type="primary" :loading="checkSubmitting" @click="submitCheck">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import dayjs from 'dayjs'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { ArrowLeft, Refresh } from '@element-plus/icons-vue'
import { usePermissions } from '@/composables/usePermissions'
import { departmentsApi } from '@/api/departments'
import { usersApi } from '@/api/users'
import {
  stocktakesApi,
  assetStatusApi,
  STOCKTAKE_STATUS_LABELS,
  STOCKTAKE_SCOPE_LABELS,
  STOCKTAKE_RESULT_LABELS,
  type StocktakeItem,
  type StocktakeLine,
  type StocktakeLineUpdatePayload,
  type StocktakeResult,
  type StocktakeScopeType,
  type StocktakeStats,
  type StocktakeStatus,
  type StatusLabel
} from '@/api/lifecycle'
import type { Department } from '@/types'

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'
type CheckResult = Exclude<StocktakeResult, 'pending'>

const route = useRoute()
const router = useRouter()
const { has } = usePermissions()

const stocktakeId = computed<number | null>(() => {
  const raw = Array.isArray(route.params.id) ? route.params.id[0] : route.params.id
  const n = Number(raw)
  return Number.isFinite(n) && n > 0 ? Math.trunc(n) : null
})

const STATUS_EDITABLE = ['draft', 'in_progress']

// ───────────── 展示辅助 ─────────────
const FALLBACK_STATUS_LABELS: Record<string, string> = {
  in_use: '使用中',
  idle: '闲置',
  maintenance: '维护中',
  retired: '已退役',
  scrapped: '已报废'
}

const assetStatusLabels = ref<StatusLabel[]>([])

const statusOptions = computed<{ value: string; label: string }[]>(() => {
  if (assetStatusLabels.value.length > 0) {
    return assetStatusLabels.value.map(item => ({ value: item.value, label: item.label }))
  }
  return Object.entries(FALLBACK_STATUS_LABELS).map(([value, label]) => ({ value, label }))
})

const assetStatusMap = computed<Record<string, string>>(() => {
  const map: Record<string, string> = { ...FALLBACK_STATUS_LABELS }
  for (const item of assetStatusLabels.value) map[item.value] = item.label
  return map
})

async function loadAssetStatusLabels() {
  if (assetStatusLabels.value.length > 0) return
  try {
    const res = await assetStatusApi.getTransitions()
    assetStatusLabels.value = res.data?.labels || []
  } catch {
    // 回退到内置标签，不影响页面渲染
  }
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : '—'
}

function statusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return STOCKTAKE_STATUS_LABELS[status as StocktakeStatus] || status
}

function statusTagType(status: string | null | undefined): TagType {
  const map: Record<string, TagType> = {
    draft: 'info',
    in_progress: 'warning',
    completed: 'success',
    cancelled: 'danger'
  }
  return map[status || ''] || 'info'
}

function resultLabel(result: string | null | undefined): string {
  if (!result) return '—'
  return STOCKTAKE_RESULT_LABELS[result as StocktakeResult] || result
}

function resultTagType(result: string | null | undefined): TagType {
  const map: Record<string, TagType> = {
    pending: 'info',
    match: 'success',
    missing: 'danger',
    moved: 'warning'
  }
  return map[result || ''] || 'info'
}

function assetStatusText(value: string | null | undefined): string {
  if (!value) return '—'
  return assetStatusMap.value[value] || value
}

// ───────────── 盘点单信息 ─────────────
const detail = ref<StocktakeItem | null>(null)
const detailLoading = ref(false)
const detailError = ref('')
const refreshing = ref(false)
const actionBusy = ref<string | null>(null)

const stats = computed<StocktakeStats>(() => {
  if (detail.value?.stats) return detail.value.stats
  const total = detail.value?.itemCount ?? 0
  return { total, pending: total, match: 0, missing: 0, moved: 0 }
})

const statCards = computed(() => [
  { key: 'total', label: '应盘总数', value: stats.value.total, className: '' },
  { key: 'pending', label: '未盘点', value: stats.value.pending, className: 'stat-muted' },
  { key: 'match', label: '账实相符', value: stats.value.match, className: 'stat-success' },
  { key: 'missing', label: '盘亏', value: stats.value.missing, className: 'stat-danger' },
  { key: 'moved', label: '位置不符', value: stats.value.moved, className: 'stat-warning' }
])

const canEdit = computed(() =>
  !!detail.value && has('stocktakes:write') && STATUS_EDITABLE.includes(String(detail.value.status))
)

const editDisabledReason = computed(() => {
  if (!has('stocktakes:write')) return '无盘点登记权限'
  if (!detail.value) return '盘点单尚未加载'
  if (STATUS_EDITABLE.includes(String(detail.value.status))) return ''
  return '盘点单已完成或已取消，不能再登记盘点结果'
})

function scopeText(row: StocktakeItem): string {
  const base = STOCKTAKE_SCOPE_LABELS[row.scopeType as StocktakeScopeType] || row.scopeType || '—'
  if (row.scopeType === 'all' || row.scopeId === null || row.scopeId === undefined) return base
  // 后端已解析范围名称时直接使用，无需为显示名称申请部门/分类读取权限
  if (row.scopeName) return `${base}：${row.scopeName}`
  if (row.scopeType === 'department') {
    const hit = deptOptions.value.find(opt => opt.id === row.scopeId)
    if (hit) return `${base}：${hit.label.trim()}`
  }
  const kind = row.scopeType === 'department' ? '部门' : '分类'
  return `${base}：${kind} #${row.scopeId}`
}

async function loadDetail() {
  if (stocktakeId.value === null) return
  if (detailLoading.value) return
  detailLoading.value = true
  detailError.value = ''
  try {
    const res = await stocktakesApi.get(stocktakeId.value)
    detail.value = res.data
  } catch {
    detailError.value = '盘点单加载失败，请稍后重试'
  } finally {
    detailLoading.value = false
  }
}

// ───────────── 明细 ─────────────
const lines = ref<StocktakeLine[]>([])
const linesLoading = ref(false)
const linesError = ref('')
let linesFallbackDone = false

const filters = reactive({ result: '' })

const pagination = reactive({
  page: 1,
  pageSize: 20,
  total: 0
})

const RESULT_FILTER_OPTIONS: { value: string; label: string }[] = [
  { value: '', label: '全部' },
  { value: 'pending', label: STOCKTAKE_RESULT_LABELS.pending },
  { value: 'match', label: STOCKTAKE_RESULT_LABELS.match },
  { value: 'missing', label: STOCKTAKE_RESULT_LABELS.missing },
  { value: 'moved', label: STOCKTAKE_RESULT_LABELS.moved }
]

async function fetchLines() {
  if (stocktakeId.value === null) return
  if (linesLoading.value) return
  linesLoading.value = true
  linesError.value = ''
  try {
    const res = await stocktakesApi.listItems(stocktakeId.value, {
      result: filters.result || undefined,
      page: pagination.page,
      pageSize: pagination.pageSize
    })
    const data = res.data
    lines.value = data?.items || []
    pagination.total = data?.total || 0
    if (lines.value.length === 0 && pagination.page > 1 && pagination.total > 0 && !linesFallbackDone) {
      linesFallbackDone = true
      pagination.page = Math.max(1, Math.min(pagination.page - 1, Math.ceil(pagination.total / pagination.pageSize)))
      linesLoading.value = false
      await fetchLines()
    }
  } catch {
    lines.value = []
    pagination.total = 0
    linesError.value = '盘点明细加载失败，请稍后重试'
  } finally {
    linesLoading.value = false
    linesFallbackDone = false
  }
}

function searchLines() {
  pagination.page = 1
  fetchLines()
}

function handleLineSizeChange() {
  pagination.page = 1
  fetchLines()
}

async function refreshAll() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    await Promise.all([loadDetail(), fetchLines()])
  } finally {
    refreshing.value = false
  }
}

// ───────────── 状态流转 ─────────────
async function handleStart() {
  if (actionBusy.value !== null || !detail.value || stocktakeId.value === null) return
  actionBusy.value = 'start'
  try {
    await stocktakesApi.start(stocktakeId.value)
    ElMessage.success('盘点已开始')
    await loadDetail()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    actionBusy.value = null
  }
}

async function handleComplete() {
  if (actionBusy.value !== null || !detail.value || stocktakeId.value === null) return
  const pending = stats.value.pending
  const message = pending > 0
    ? `仍有 ${pending} 项未盘点，确认完成？完成后不能再修改盘点结果。`
    : '确认完成本次盘点？完成后不能再修改盘点结果。'
  try {
    await ElMessageBox.confirm(message, '完成盘点', {
      type: 'warning',
      confirmButtonText: '完成盘点',
      cancelButtonText: '返回'
    })
  } catch {
    return
  }
  actionBusy.value = 'complete'
  try {
    await stocktakesApi.complete(stocktakeId.value)
    ElMessage.success('盘点已完成')
    await refreshAll()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    actionBusy.value = null
  }
}

async function handleCancel() {
  if (actionBusy.value !== null || !detail.value || stocktakeId.value === null) return
  try {
    await ElMessageBox.confirm(`确认取消盘点单「${detail.value.name}」？取消后不可恢复。`, '取消盘点', {
      type: 'warning',
      confirmButtonText: '取消盘点',
      cancelButtonText: '返回'
    })
  } catch {
    return
  }
  actionBusy.value = 'cancel'
  try {
    await stocktakesApi.cancel(stocktakeId.value)
    ElMessage.success('盘点单已取消')
    await loadDetail()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    actionBusy.value = null
  }
}

// ───────────── 登记盘点结果 ─────────────
interface FlatOption {
  id: number
  label: string
}
type TreeLike = { id: number; name: string; children?: TreeLike[] }

const deptOptions = ref<FlatOption[]>([])
const deptLoading = ref(false)
const deptLoaded = ref(false)
const deptDenied = ref(false)

const userOptions = ref<FlatOption[]>([])
const userLoading = ref(false)
const userLoaded = ref(false)
const userDenied = ref(false)

function flattenTree(nodes: TreeLike[] | null | undefined, depth = 0, out: FlatOption[] = []): FlatOption[] {
  for (const node of nodes || []) {
    out.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
    if (node.children?.length) flattenTree(node.children, depth + 1, out)
  }
  return out
}

async function ensureDeptOptions() {
  if (deptLoading.value || deptLoaded.value) return
  if (!has('departments:read')) {
    deptDenied.value = true
    deptLoaded.value = true
    return
  }
  deptLoading.value = true
  try {
    const res = await departmentsApi.getTree()
    deptOptions.value = flattenTree((res.data || []) as Department[] as TreeLike[])
    deptDenied.value = false
    deptLoaded.value = true
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    deptLoading.value = false
  }
}

async function ensureUserOptions() {
  if (userLoading.value || userLoaded.value) return
  if (!has('users:read')) {
    userDenied.value = true
    userLoaded.value = true
    return
  }
  userLoading.value = true
  try {
    const collected: FlatOption[] = []
    // 后端单页最多 100 条：循环翻页取全量（最多 10 页）
    for (let page = 1; page <= 10; page += 1) {
      const res = await usersApi.list({ page, page_size: 100 })
      const items = res.data?.items || []
      for (const user of items) {
        collected.push({ id: user.id, label: user.fullName || user.username })
      }
      const total = res.data?.total || 0
      if (items.length === 0 || collected.length >= total) break
    }
    userOptions.value = collected
    userDenied.value = false
    userLoaded.value = true
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    userLoading.value = false
  }
}

const checkVisible = ref(false)
const checkSubmitting = ref(false)
const checkFormRef = ref<FormInstance>()
const checkTarget = ref<StocktakeLine | null>(null)

const checkForm = reactive({
  result: '' as '' | CheckResult,
  actualStatus: '',
  actualDepartmentId: null as number | null,
  actualUserId: null as number | null,
  note: ''
})

const checkRules = computed<FormRules>(() => ({
  result: [{ required: true, message: '请选择盘点结果', trigger: 'change' }],
  note: [{ max: 1000, message: '备注不能超过 1000 个字符', trigger: 'blur' }]
}))

async function openCheckDialog(line: StocktakeLine) {
  if (!canEdit.value) return
  checkTarget.value = line
  const existing = String(line.result || '')
  checkForm.result = existing === 'match' || existing === 'missing' || existing === 'moved' ? existing : ''
  checkForm.actualStatus = line.actualStatus || ''
  checkForm.actualDepartmentId = line.actualDepartmentId ?? null
  checkForm.actualUserId = line.actualUserId ?? null
  checkForm.note = line.note || ''
  checkVisible.value = true
  ensureDeptOptions()
  ensureUserOptions()
  await nextTick()
  checkFormRef.value?.clearValidate()
}

function resetCheckForm() {
  checkFormRef.value?.resetFields()
  checkForm.result = ''
  checkForm.actualStatus = ''
  checkForm.actualDepartmentId = null
  checkForm.actualUserId = null
  checkForm.note = ''
  checkTarget.value = null
}

async function submitCheck() {
  if (checkSubmitting.value || !checkTarget.value || stocktakeId.value === null) return
  const valid = await checkFormRef.value?.validate().catch(() => false)
  if (!valid) return
  if (!checkForm.result) return
  checkSubmitting.value = true
  try {
    const payload: StocktakeLineUpdatePayload = {
      result: checkForm.result,
      // 显式传 null：后端会清空对应实盘字段（不传才是保持原值）
      actualStatus: checkForm.actualStatus || null,
      actualDepartmentId: checkForm.actualDepartmentId ?? null,
      actualUserId: checkForm.actualUserId ?? null,
      note: checkForm.note.trim() || null
    }
    await stocktakesApi.updateItem(stocktakeId.value, checkTarget.value.id, payload)
    ElMessage.success('盘点结果已登记')
    checkVisible.value = false
    await Promise.all([loadDetail(), fetchLines()])
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    checkSubmitting.value = false
  }
}

function goList() {
  router.push('/stocktakes')
}

watch(stocktakeId, (value, oldValue) => {
  if (value === oldValue) return
  detail.value = null
  detailError.value = ''
  lines.value = []
  linesError.value = ''
  pagination.page = 1
  pagination.total = 0
  filters.result = ''
  if (value !== null) refreshAll()
})

onMounted(async () => {
  loadAssetStatusLabels()
  if (stocktakeId.value !== null) {
    await refreshAll()
  }
})
</script>

<style scoped>
.stocktake-detail {
  max-width: 1400px;
  margin: 0 auto;
}

.top-bar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}

.info-card {
  margin-bottom: 16px;
  border-radius: var(--radius-lg) !important;
}

.info-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.info-card-title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.detail-code {
  font-size: 13px;
  color: var(--text-muted);
}

.detail-name {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  word-break: break-all;
}

.info-card-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.load-error {
  margin-bottom: 12px;
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 16px 12px;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.info-item--full {
  grid-column: 1 / -1;
}

.info-label {
  font-size: 12px;
  color: var(--text-muted);
  font-weight: 500;
}

.info-value {
  font-size: 14px;
  color: var(--text-primary);
  word-break: break-word;
}

.stats-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 16px;
}

.stat-card {
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  padding: 14px 12px;
  text-align: center;
}

.stat-value {
  font-size: 22px;
  font-weight: 700;
  color: var(--text-primary);
  line-height: 1.2;
}

.stat-label {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}

.stat-card.stat-muted .stat-value {
  color: var(--text-muted);
}

.stat-card.stat-success .stat-value {
  color: var(--el-color-success);
}

.stat-card.stat-danger .stat-value {
  color: var(--el-color-danger);
}

.stat-card.stat-warning .stat-value {
  color: var(--el-color-warning);
}

.table-card {
  border-radius: var(--radius-lg) !important;
}

.table-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.result-filter {
  flex-wrap: wrap;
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

.action-tip {
  display: inline-flex;
}

.form-static {
  font-size: 14px;
  color: var(--text-primary);
  word-break: break-word;
}

.form-static--muted {
  font-size: 13px;
  color: var(--text-muted);
}

.form-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.4;
}

@media (max-width: 992px) {
  .info-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .stats-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 768px) {
  .top-bar {
    flex-wrap: wrap;
  }
  .info-card-actions {
    width: 100%;
  }
  .stats-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .pagination-wrapper {
    justify-content: center;
  }
}
</style>
