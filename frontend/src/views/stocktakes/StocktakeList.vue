<template>
  <div class="stocktake-page page-container">
    <div class="page-header">
      <h1 class="page-title">资产盘点</h1>
      <el-button v-if="has('stocktakes:write')" type="primary" @click="openCreateDialog">
        <el-icon><Plus /></el-icon>
        发起盘点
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
            v-for="(label, value) in STOCKTAKE_STATUS_LABELS"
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

      <el-table :data="list" v-loading="loading" stripe size="small" class="stocktake-table">
        <el-table-column prop="code" label="盘点单号" width="150" />
        <el-table-column prop="name" label="名称" min-width="160" show-overflow-tooltip />
        <el-table-column label="范围" min-width="140" show-overflow-tooltip>
          <template #default="{ row }">{{ scopeText(row) }}</template>
        </el-table-column>
        <el-table-column label="状态" width="90" align="center">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)" size="small">
              {{ statusLabel(row.status) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="进度" min-width="170">
          <template #default="{ row }">
            <div class="progress-cell">
              <el-progress
                :percentage="progressPercent(row)"
                :stroke-width="6"
                :show-text="false"
                class="progress-bar"
              />
              <span class="progress-text">已盘 {{ checkedCount(row) }} / 共 {{ statsOf(row).total }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="差异数" width="90" align="center">
          <template #default="{ row }">
            <span :class="diffCount(row) > 0 ? 'diff-nonzero' : 'text-muted'">{{ diffCount(row) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="创建人" width="100" show-overflow-tooltip>
          <template #default="{ row }">{{ row.creatorName || '—' }}</template>
        </el-table-column>
        <el-table-column label="创建时间" width="150">
          <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
        </el-table-column>
        <el-table-column label="操作" width="210" fixed="right">
          <template #default="{ row }">
            <div class="action-group">
              <el-button type="primary" link size="small" @click="goDetail(row)">查看</el-button>
              <template v-if="has('stocktakes:write')">
                <el-button
                  v-if="row.status === 'draft'"
                  type="primary"
                  link
                  size="small"
                  :loading="isBusy(row, 'start')"
                  :disabled="busyKey !== null"
                  @click="handleStart(row)"
                >开始盘点</el-button>
                <template v-else-if="row.status === 'in_progress'">
                  <el-button
                    type="success"
                    link
                    size="small"
                    :loading="isBusy(row, 'complete')"
                    :disabled="busyKey !== null"
                    @click="handleComplete(row)"
                  >完成盘点</el-button>
                  <el-button
                    type="danger"
                    link
                    size="small"
                    :loading="isBusy(row, 'cancel')"
                    :disabled="busyKey !== null"
                    @click="handleCancel(row)"
                  >取消</el-button>
                </template>
              </template>
            </div>
          </template>
        </el-table-column>
        <template #empty>
          <el-empty description="暂无盘点单" :image-size="80" />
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

    <!-- 发起盘点 -->
    <el-dialog
      v-model="createVisible"
      title="发起盘点"
      width="min(92vw, 560px)"
      :close-on-click-modal="!createSubmitting"
      :close-on-press-escape="!createSubmitting"
      @closed="resetCreateForm"
    >
      <el-form ref="createFormRef" :model="createForm" :rules="createRules" label-width="96px">
        <el-form-item label="盘点名称" prop="name">
          <el-input
            v-model="createForm.name"
            maxlength="200"
            show-word-limit
            placeholder="例如：2026 年第四季度固定资产盘点"
          />
        </el-form-item>
        <el-form-item label="盘点范围" prop="scopeType">
          <el-select v-model="createForm.scopeType" style="width: 100%" @change="onScopeTypeChange">
            <el-option
              v-for="(label, value) in STOCKTAKE_SCOPE_LABELS"
              :key="value"
              :label="label"
              :value="value"
            />
          </el-select>
        </el-form-item>
        <el-form-item
          v-if="createForm.scopeType !== 'all'"
          :label="createForm.scopeType === 'department' ? '选择部门' : '选择分类'"
          prop="scopeId"
        >
          <el-select
            v-model="createForm.scopeId"
            filterable
            :loading="scopeLoading"
            :disabled="scopeDenied"
            placeholder="请选择范围对象"
            style="width: 100%"
          >
            <el-option v-for="opt in scopeOptions" :key="opt.id" :label="opt.label" :value="opt.id" />
          </el-select>
          <div v-if="scopeDenied" class="form-hint">当前账号没有读取该列表的权限，无法选择范围对象</div>
          <div v-else-if="!scopeLoading && scopeOptions.length === 0" class="form-hint">暂无可选数据</div>
        </el-form-item>
        <el-form-item label="备注" prop="note">
          <el-input
            v-model="createForm.note"
            type="textarea"
            :rows="3"
            maxlength="2000"
            show-word-limit
            placeholder="选填，最多 2000 字"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="createSubmitting" @click="createVisible = false">取消</el-button>
        <el-button type="primary" :loading="createSubmitting" @click="submitCreate">提交</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from 'dayjs'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { usePermissions } from '@/composables/usePermissions'
import { departmentsApi } from '@/api/departments'
import { categoriesApi } from '@/api/categories'
import {
  stocktakesApi,
  STOCKTAKE_STATUS_LABELS,
  STOCKTAKE_SCOPE_LABELS,
  type StocktakeItem,
  type StocktakeScopeType,
  type StocktakeStats,
  type StocktakeStatus
} from '@/api/lifecycle'
import type { Department, Category } from '@/types'

const router = useRouter()
const { has } = usePermissions()

// ───────────── 列表 ─────────────
const list = ref<StocktakeItem[]>([])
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

function statusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return STOCKTAKE_STATUS_LABELS[status as StocktakeStatus] || status
}

function statusTagType(status: string | null | undefined): 'primary' | 'success' | 'info' | 'warning' | 'danger' {
  const map: Record<string, 'primary' | 'success' | 'info' | 'warning' | 'danger'> = {
    draft: 'info',
    in_progress: 'warning',
    completed: 'success',
    cancelled: 'danger'
  }
  return map[status || ''] || 'info'
}

function statsOf(row: StocktakeItem): StocktakeStats {
  if (row.stats) return row.stats
  const total = row.itemCount ?? 0
  return { total, pending: total, match: 0, missing: 0, moved: 0 }
}

function checkedCount(row: StocktakeItem): number {
  const s = statsOf(row)
  return s.match + s.missing + s.moved
}

function diffCount(row: StocktakeItem): number {
  const s = statsOf(row)
  return s.missing + s.moved
}

function progressPercent(row: StocktakeItem): number {
  const s = statsOf(row)
  if (!s.total) return 0
  return Math.min(100, Math.round((checkedCount(row) / s.total) * 100))
}

function isBusy(row: StocktakeItem, action: string): boolean {
  return busyKey.value === `${row.id}:${action}`
}

// ───────────── 范围选项（部门 / 分类） ─────────────
interface FlatOption {
  id: number
  label: string
}

const deptOptions = ref<FlatOption[]>([])
const categoryOptions = ref<FlatOption[]>([])
const deptLoading = ref(false)
const categoryLoading = ref(false)
const deptLoaded = ref(false)
const categoryLoaded = ref(false)
const deptDenied = ref(false)
const categoryDenied = ref(false)

type TreeLike = { id: number; name: string; children?: TreeLike[] }

function flattenTree(nodes: TreeLike[] | null | undefined, depth = 0, out: FlatOption[] = []): FlatOption[] {
  for (const node of nodes || []) {
    out.push({ id: node.id, label: `${'　'.repeat(depth)}${node.name}` })
    if (node.children?.length) flattenTree(node.children, depth + 1, out)
  }
  return out
}

async function ensureDeptOptions(force = false) {
  if (deptLoading.value) return
  if (deptLoaded.value && !force) return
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
    // 错误提示由请求拦截器统一处理，这里保持空列表
  } finally {
    deptLoading.value = false
  }
}

async function ensureCategoryOptions(force = false) {
  if (categoryLoading.value) return
  if (categoryLoaded.value && !force) return
  if (!has('categories:read')) {
    categoryDenied.value = true
    categoryLoaded.value = true
    return
  }
  categoryLoading.value = true
  try {
    const res = await categoriesApi.getTree()
    categoryOptions.value = flattenTree((res.data || []) as Category[] as TreeLike[])
    categoryDenied.value = false
    categoryLoaded.value = true
  } catch {
    // 错误提示由请求拦截器统一处理，这里保持空列表
  } finally {
    categoryLoading.value = false
  }
}

const scopeOptions = computed<FlatOption[]>(() => {
  if (createForm.scopeType === 'department') return deptOptions.value
  if (createForm.scopeType === 'category') return categoryOptions.value
  return []
})

const scopeLoading = computed(() => {
  if (createForm.scopeType === 'department') return deptLoading.value
  if (createForm.scopeType === 'category') return categoryLoading.value
  return false
})

const scopeDenied = computed(() => {
  if (createForm.scopeType === 'department') return deptDenied.value
  if (createForm.scopeType === 'category') return categoryDenied.value
  return false
})

function scopeText(row: StocktakeItem): string {
  const base = STOCKTAKE_SCOPE_LABELS[row.scopeType as StocktakeScopeType] || row.scopeType || '—'
  if (row.scopeType === 'all' || row.scopeId === null || row.scopeId === undefined) return base
  // 后端已解析范围名称时直接使用，无需为显示名称申请部门/分类读取权限
  if (row.scopeName) return `${base}：${row.scopeName}`
  const options = row.scopeType === 'department' ? deptOptions.value : row.scopeType === 'category' ? categoryOptions.value : []
  const hit = options.find(opt => opt.id === row.scopeId)
  if (hit) return `${base}：${hit.label.trim()}`
  const kind = row.scopeType === 'department' ? '部门' : '分类'
  return `${base}：${kind} #${row.scopeId}`
}

// ───────────── 列表加载 ─────────────
async function fetchList() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const res = await stocktakesApi.list({
      status: filters.status || undefined,
      page: pagination.page,
      pageSize: pagination.pageSize
    })
    const data = res.data
    list.value = data?.items || []
    pagination.total = data?.total || 0
    // 当前页被清空（例如最后一页的唯一一条已完成）时回到上一页
    if (list.value.length === 0 && pagination.page > 1 && pagination.total > 0 && !pageFallbackDone) {
      pageFallbackDone = true
      pagination.page = Math.max(1, Math.min(pagination.page - 1, Math.ceil(pagination.total / pagination.pageSize)))
      loading.value = false
      await fetchList()
    }
  } catch {
    list.value = []
    pagination.total = 0
    loadError.value = '盘点单加载失败，请稍后重试'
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

// ───────────── 行操作 ─────────────
function goDetail(row: StocktakeItem) {
  router.push(`/stocktakes/${row.id}`)
}

async function handleStart(row: StocktakeItem) {
  if (busyKey.value !== null) return
  busyKey.value = `${row.id}:start`
  try {
    await stocktakesApi.start(row.id)
    ElMessage.success('盘点已开始')
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    busyKey.value = null
  }
}

async function handleComplete(row: StocktakeItem) {
  if (busyKey.value !== null) return
  const pending = statsOf(row).pending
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
  busyKey.value = `${row.id}:complete`
  try {
    await stocktakesApi.complete(row.id)
    ElMessage.success('盘点已完成')
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    busyKey.value = null
  }
}

async function handleCancel(row: StocktakeItem) {
  if (busyKey.value !== null) return
  try {
    await ElMessageBox.confirm(`确认取消盘点单「${row.name}」？取消后不可恢复。`, '取消盘点', {
      type: 'warning',
      confirmButtonText: '取消盘点',
      cancelButtonText: '返回'
    })
  } catch {
    return
  }
  busyKey.value = `${row.id}:cancel`
  try {
    await stocktakesApi.cancel(row.id)
    ElMessage.success('盘点单已取消')
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    busyKey.value = null
  }
}

// ───────────── 发起盘点 ─────────────
const createVisible = ref(false)
const createSubmitting = ref(false)
const createFormRef = ref<FormInstance>()

const createForm = reactive({
  name: '',
  scopeType: 'all' as StocktakeScopeType,
  scopeId: null as number | null,
  note: ''
})

const createRules = computed<FormRules>(() => ({
  name: [
    { required: true, message: '请输入盘点名称', trigger: 'blur' },
    { max: 200, message: '盘点名称不能超过 200 个字符', trigger: 'blur' }
  ],
  scopeType: [{ required: true, message: '请选择盘点范围', trigger: 'change' }],
  scopeId:
    createForm.scopeType === 'all'
      ? []
      : [{ required: true, message: '请选择范围对象', trigger: 'change' }],
  note: [{ max: 2000, message: '备注不能超过 2000 个字符', trigger: 'blur' }]
}))

function openCreateDialog() {
  createVisible.value = true
  if (createForm.scopeType === 'department') ensureDeptOptions()
  if (createForm.scopeType === 'category') ensureCategoryOptions()
}

function onScopeTypeChange() {
  createForm.scopeId = null
  createFormRef.value?.clearValidate('scopeId')
  if (createForm.scopeType === 'department') ensureDeptOptions()
  if (createForm.scopeType === 'category') ensureCategoryOptions()
}

function resetCreateForm() {
  createFormRef.value?.resetFields()
  createForm.name = ''
  createForm.scopeType = 'all'
  createForm.scopeId = null
  createForm.note = ''
}

async function submitCreate() {
  if (createSubmitting.value || !createFormRef.value) return
  const valid = await createFormRef.value.validate().catch(() => false)
  if (!valid) return
  createSubmitting.value = true
  try {
    await stocktakesApi.create({
      name: createForm.name.trim(),
      scopeType: createForm.scopeType,
      scopeId: createForm.scopeType === 'all' ? null : createForm.scopeId,
      note: createForm.note.trim() || undefined
    })
    ElMessage.success('盘点单已创建')
    createVisible.value = false
    pagination.page = 1
    await fetchList()
  } catch {
    // 错误提示由请求拦截器统一处理
  } finally {
    createSubmitting.value = false
  }
}

onMounted(async () => {
  // 预取范围名称，便于列表直接显示部门/分类名称（无权限时跳过，不发起必然 403 的请求）
  ensureDeptOptions()
  ensureCategoryOptions()
  await fetchList()
})
</script>

<style scoped>
.stocktake-page {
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

.progress-cell {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.progress-bar {
  width: 100%;
}

.progress-text {
  font-size: 12px;
  color: var(--text-muted);
  white-space: nowrap;
}

.diff-nonzero {
  color: var(--el-color-danger);
  font-weight: 600;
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

.pagination-wrapper {
  display: flex;
  justify-content: flex-end;
  padding: 16px 0 4px;
}

.form-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.4;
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
