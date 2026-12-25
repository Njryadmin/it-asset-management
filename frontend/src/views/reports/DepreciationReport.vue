<template>
  <div class="depreciation-page">
    <div class="page-header">
      <h2>资产折旧报表</h2>
      <el-tag type="info">截止日期: {{ asOfDate }}</el-tag>
    </div>

    <!-- Summary Cards -->
    <el-row :gutter="12" class="summary-row">
      <el-col :xs="12" :sm="6">
        <div class="summary-card">
          <div class="summary-label">资产原值</div>
          <div class="summary-value">¥{{ formatNumber(summary.totalOriginalValue) }}</div>
        </div>
      </el-col>
      <el-col :xs="12" :sm="6">
        <div class="summary-card">
          <div class="summary-label">当前净值</div>
          <div class="summary-value highlight">¥{{ formatNumber(summary.totalCurrentValue) }}</div>
        </div>
      </el-col>
      <el-col :xs="12" :sm="6">
        <div class="summary-card">
          <div class="summary-label">累计折旧</div>
          <div class="summary-value danger">{{ formatAccumulated(summary.totalAccumulatedDepreciation) }}</div>
        </div>
      </el-col>
      <el-col :xs="12" :sm="6">
        <div class="summary-card">
          <div class="summary-label">平均折旧率</div>
          <div class="summary-value">{{ summary.totalDepreciationRate }}%</div>
        </div>
      </el-col>
    </el-row>

    <!-- Filter -->
    <el-card class="filter-card">
      <el-form class="filter-form" inline>
        <el-form-item label="截止日期">
          <el-date-picker v-model="asOfDate" type="date" placeholder="选择日期" value-format="YYYY-MM-DD" @change="fetchData" />
        </el-form-item>
        <el-form-item label="关键词">
          <el-input v-model="filters.keyword" placeholder="资产名称/编号" clearable @clear="handleSearch" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleSearch">搜索</el-button>
          <el-button @click="resetFilters">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- Table -->
    <el-card>
      <el-alert
        v-if="loadError"
        class="load-error"
        type="error"
        :title="loadError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="fetchData">重新加载</el-button>
        </template>
      </el-alert>
      <div class="table-scroll">
      <el-table :data="depreciations" v-loading="loading" stripe>
        <el-table-column prop="assetName" label="资产名称" min-width="150">
          <template #default="{ row }">
            <router-link :to="`/assets/${row.assetId}`" class="asset-link">{{ row.assetName }}</router-link>
          </template>
        </el-table-column>
        <el-table-column prop="assetCode" label="资产编号" width="130" />
        <el-table-column prop="purchaseDate" label="购买日期" width="110" />
        <el-table-column prop="method" label="折旧方法" width="120">
          <template #default="{ row }">
            <el-tag size="small">{{ row.method === 'straight-line' ? '直线法' : '双倍余额' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="originalValue" label="原值(元)" width="120" align="right">
          <template #default="{ row }">{{ formatNumber(row.originalValue) }}</template>
        </el-table-column>
        <el-table-column prop="accumulatedDepreciation" label="累计折旧" width="120" align="right">
          <template #default="{ row }">
            <span class="text-danger">{{ formatAccumulated(row.accumulatedDepreciation) }}</span>
          </template>
        </el-table-column>
        <el-table-column prop="currentValue" label="当前净值" width="120" align="right">
          <template #default="{ row }">
            <strong>{{ formatNumber(row.currentValue) }}</strong>
          </template>
        </el-table-column>
        <el-table-column prop="depreciationRate" label="折旧率" width="80" align="right">
          <template #default="{ row }">
            <el-progress :percentage="Math.min(row.depreciationRate, 100)" :stroke-width="10" :show-text="false" />
            <span class="progress-text">{{ row.depreciationRate }}%</span>
          </template>
        </el-table-column>
        <el-table-column prop="usedYears" label="已用年限" width="80" align="right">
          <template #default="{ row }">{{ row.usedYears }}年</template>
        </el-table-column>
        <el-table-column prop="remainingYears" label="剩余年限" width="80" align="right">
          <template #default="{ row }">{{ row.remainingYears }}年</template>
        </el-table-column>
      </el-table>
      </div>

      <div class="pagination">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.pageSize"
          :total="pagination.total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="handleSizeChange"
          @current-change="fetchData"
        />
      </div>
    </el-card>

    <!-- 折旧快照：某一期间（YYYY-MM）冻结下来的折旧结果，可查看与导出 -->
    <el-card class="snapshot-card">
      <template #header>
        <div class="snapshot-header">
          <span class="snapshot-title">折旧快照</span>
          <div class="snapshot-actions">
            <el-date-picker
              v-model="snapshotPeriod"
              type="month"
              placeholder="全部期间"
              value-format="YYYY-MM"
              clearable
              style="width: 150px"
              @change="handleSnapshotSearch"
            />
            <el-button :loading="snapshotsLoading" @click="fetchSnapshots">刷新</el-button>
            <el-button type="primary" :loading="snapshotsExporting" @click="handleExportSnapshots">
              <el-icon><Download /></el-icon>
              导出 CSV
            </el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="snapshotsError"
        class="load-error"
        type="error"
        :title="snapshotsError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="fetchSnapshots">重新加载</el-button>
        </template>
      </el-alert>

      <div class="table-scroll">
        <el-table :data="snapshots" v-loading="snapshotsLoading" stripe>
          <el-table-column prop="period" label="期间" width="100" />
          <el-table-column prop="assetCode" label="资产编号" width="130" />
          <el-table-column prop="assetName" label="资产名称" min-width="150">
            <template #default="{ row }">
              <router-link :to="`/assets/${row.assetId}`" class="asset-link">{{ row.assetName }}</router-link>
            </template>
          </el-table-column>
          <el-table-column prop="purchasePrice" label="购入原值" width="120" align="right">
            <template #default="{ row }">{{ row.purchasePrice == null ? '—' : formatNumber(row.purchasePrice) }}</template>
          </el-table-column>
          <el-table-column prop="accumulated" label="累计折旧" width="120" align="right">
            <template #default="{ row }">
              <span class="text-danger">{{ formatAccumulated(row.accumulated) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="bookValue" label="账面价值" width="120" align="right">
            <template #default="{ row }"><strong>{{ formatNumber(row.bookValue) }}</strong></template>
          </el-table-column>
          <el-table-column prop="method" label="折旧方法" width="110">
            <template #default="{ row }">
              <el-tag v-if="row.method" size="small">{{ methodLabel(row.method) }}</el-tag>
              <span v-else>—</span>
            </template>
          </el-table-column>
          <el-table-column prop="years" label="折旧年限" width="90" align="right">
            <template #default="{ row }">{{ row.years == null ? '—' : `${row.years}年` }}</template>
          </el-table-column>
          <el-table-column prop="salvageRate" label="残值率" width="90" align="right">
            <template #default="{ row }">{{ row.salvageRate == null ? '—' : `${row.salvageRate}%` }}</template>
          </el-table-column>
          <el-table-column prop="computedAt" label="生成时间" width="170">
            <template #default="{ row }">{{ formatDateTime(row.computedAt) }}</template>
          </el-table-column>
          <template #empty>
            <el-empty description="暂无折旧快照" :image-size="80">
              <span class="snapshot-empty-hint">在资产详情页生成折旧快照后，可在此查看并导出。</span>
            </el-empty>
          </template>
        </el-table>
      </div>

      <div class="pagination">
        <el-pagination
          v-model:current-page="snapshotPagination.page"
          v-model:page-size="snapshotPagination.pageSize"
          :total="snapshotPagination.total"
          :page-sizes="[20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="handleSnapshotSizeChange"
          @current-change="fetchSnapshots"
        />
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Download } from '@element-plus/icons-vue'
import { depreciationApi, type DepreciationItem, type DepreciationSummary } from '@/api/depreciation'
import { depreciationSnapshotsApi, type DepreciationSnapshotItem } from '@/api/lifecycle'
import dayjs from 'dayjs'

const loading = ref(false)
const loadError = ref('')
const depreciations = ref<DepreciationItem[]>([])
const summary = ref<DepreciationSummary>({ totalOriginalValue: 0, totalCurrentValue: 0, totalAccumulatedDepreciation: 0, totalDepreciationRate: 0 })

const filters = reactive({ keyword: '' })
const pagination = reactive({ page: 1, pageSize: 20, total: 0 })
const asOfDate = ref(dayjs().format('YYYY-MM-DD'))

function formatNumber(num: number) {
  return num?.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) || '0.00'
}

/** 累计折旧带负号展示；金额为 0 时不加负号，避免出现「-¥0.00」 */
function formatAccumulated(num: number | null | undefined) {
  const value = Number(num) || 0
  const amount = formatNumber(Math.abs(value))
  return value === 0 ? `¥${amount}` : `-¥${amount}`
}

function methodLabel(method: string | null | undefined) {
  if (method === 'straight-line') return '直线法'
  if (method === 'declining-balance') return '双倍余额'
  return method || '—'
}

function formatDateTime(value: string | null) {
  if (!value) return '—'
  const parsed = dayjs(value)
  return parsed.isValid() ? parsed.format('YYYY-MM-DD HH:mm:ss') : value
}

const emptySummary: DepreciationSummary = {
  totalOriginalValue: 0,
  totalCurrentValue: 0,
  totalAccumulatedDepreciation: 0,
  totalDepreciationRate: 0
}

async function fetchData() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const res = await depreciationApi.list({
      page: pagination.page,
      page_size: pagination.pageSize,
      keyword: filters.keyword || undefined,
      as_of_date: asOfDate.value
    })
    const data: any = res.data || {}
    depreciations.value = data.items || []
    pagination.total = data.total || 0
    summary.value = { ...emptySummary, ...(data.summary || {}) }
  } catch (e) {
    // Error toast handled by the request interceptor
    depreciations.value = []
    pagination.total = 0
    summary.value = { ...emptySummary }
    loadError.value = '折旧数据加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function handleSearch() {
  pagination.page = 1
  fetchData()
}

function resetFilters() {
  filters.keyword = ''
  pagination.page = 1
  fetchData()
}

function handleSizeChange() {
  pagination.page = 1
  fetchData()
}

// ───────────────────────── 折旧快照 ─────────────────────────

const snapshots = ref<DepreciationSnapshotItem[]>([])
const snapshotsLoading = ref(false)
const snapshotsError = ref('')
const snapshotsExporting = ref(false)
/** 期间筛选（YYYY-MM）；空 = 全部期间 */
const snapshotPeriod = ref('')
const snapshotPagination = reactive({ page: 1, pageSize: 20, total: 0 })

async function fetchSnapshots() {
  if (snapshotsLoading.value) return
  snapshotsLoading.value = true
  snapshotsError.value = ''
  try {
    const res = await depreciationSnapshotsApi.list({
      period: snapshotPeriod.value || undefined,
      page: snapshotPagination.page,
      pageSize: snapshotPagination.pageSize
    })
    const data: any = res.data || {}
    snapshots.value = data.items || []
    snapshotPagination.total = data.total || 0
  } catch {
    // Error toast handled by the request interceptor
    snapshots.value = []
    snapshotPagination.total = 0
    snapshotsError.value = '折旧快照加载失败，请稍后重试'
  } finally {
    snapshotsLoading.value = false
  }
}

function handleSnapshotSearch() {
  snapshotPagination.page = 1
  fetchSnapshots()
}

function handleSnapshotSizeChange() {
  snapshotPagination.page = 1
  fetchSnapshots()
}

async function handleExportSnapshots() {
  if (snapshotsExporting.value) return
  snapshotsExporting.value = true
  try {
    // exportCsv 只在成功时 resolve，失败由 request 拦截器提示
    await depreciationSnapshotsApi.exportCsv(snapshotPeriod.value || undefined)
    ElMessage.success('导出成功')
  } catch {
    // Toast handled by the request interceptor
  } finally {
    snapshotsExporting.value = false
  }
}

onMounted(() => {
  fetchData()
  fetchSnapshots()
})
</script>

<style scoped>
.depreciation-page { padding: 16px; }
.page-header { display: flex; align-items: center; gap: 12px; margin-bottom: 16px; }
.page-header h2 { margin: 0; font-size: 18px; }
.summary-row { margin-bottom: 12px; }
.summary-card { background: var(--card-bg, #fff); border-radius: 8px; padding: 14px 10px; text-align: center; }
.summary-label { font-size: 11px; color: #888; margin-bottom: 6px; }
.summary-value { font-size: 18px; font-weight: 700; }
.summary-value.highlight { color: var(--el-color-success); }
.summary-value.danger { color: var(--el-color-danger); }
.filter-card { margin-bottom: 12px; }
.snapshot-card { margin-top: 12px; }
.snapshot-header { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.snapshot-title { font-size: 15px; font-weight: 600; }
.snapshot-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.snapshot-empty-hint { font-size: 12px; color: #888; }
.asset-link { color: var(--el-color-primary); text-decoration: none; }
.asset-link:hover { text-decoration: underline; }
.text-danger { color: var(--el-color-danger); }
.progress-text { font-size: 11px; color: #888; margin-top: 2px; display: block; }
.pagination { margin-top: 16px; display: flex; justify-content: flex-end; }
.load-error { margin-bottom: 12px; }
.table-scroll { overflow-x: auto; -webkit-overflow-scrolling: touch; }
.table-scroll :deep(.el-table) { min-width: 900px; }
@media (max-width: 768px) {
  .depreciation-page { padding: 12px; }
  .page-header h2 { font-size: 16px; }
  .filter-form { display: flex; flex-direction: column; gap: 8px; }
  .filter-form .el-form-item { margin-bottom: 0; }
  .summary-value { font-size: 16px; }
}
@media (max-width: 480px) {
  .depreciation-page { padding: 8px; }
  .page-header { flex-wrap: wrap; }
  .page-header h2 { font-size: 15px; }
  .summary-card { padding: 12px 8px; }
  .summary-value { font-size: 15px; }
  .pagination { justify-content: center; }
}

/* ── Tablet ── */
@media (max-width: 1024px) {
  .depreciation-page { padding: 14px; }
  .summary-cards { grid-template-columns: repeat(3, 1fr); gap: 12px; }
}

</style>
