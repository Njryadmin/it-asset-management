<template>
  <div class="reminder-page page-container">
    <div class="page-header">
      <div class="page-header__main">
        <h1 class="page-title">提醒中心</h1>
        <p class="page-sub">保修、维保、审批、处置、盘点、归还与长期闲置提醒</p>
      </div>
      <el-button :icon="RefreshRight" :loading="loading" @click="load">刷新</el-button>
    </div>

    <!-- 顶部汇总 -->
    <el-card class="summary-card" shadow="never">
      <div v-if="loading && !data" class="summary-grid">
        <div v-for="n in 8" :key="`sum-sk-${n}`" class="summary-cell summary-cell--skeleton">
          <el-skeleton animated :rows="1" />
        </div>
      </div>
      <div v-else-if="error && !data" class="load-error-block">
        <span class="state-text">提醒数据加载失败</span>
        <el-button type="primary" link :loading="loading" @click="load">重试</el-button>
      </div>
      <div v-else class="summary-grid">
        <button
          v-for="cell in summaryCells"
          :key="cell.key"
          type="button"
          class="summary-cell"
          :class="{
            'summary-cell--zero': !cell.value,
            'summary-cell--active': activeTab === cell.target
          }"
          @click="activeTab = cell.target"
        >
          <span class="summary-cell__value">{{ cell.value }}</span>
          <span class="summary-cell__label">{{ cell.label }}</span>
        </button>
      </div>
    </el-card>

    <el-alert
      v-if="error && data"
      class="refresh-error"
      type="error"
      :closable="false"
      show-icon
    >
      <template #title>
        <span>刷新提醒数据失败，当前为上次加载结果</span>
        <el-button type="primary" link size="small" :loading="loading" @click="load">重试</el-button>
      </template>
    </el-alert>

    <!-- 分组明细 -->
    <el-card v-if="loading && !data" class="tabs-card" shadow="never">
      <el-skeleton :rows="6" animated />
    </el-card>

    <el-card v-else-if="data" class="tabs-card" shadow="never">
      <el-tabs v-model="activeTab" class="reminder-tabs">
        <el-tab-pane
          v-for="g in groupViews"
          :key="g.type"
          :name="g.type"
          :label="`${g.label}（${g.total}）`"
        >
          <div class="group-head">
            <span class="group-count">共 {{ g.total }} 条</span>
          </div>

          <el-alert v-if="g.truncated" type="info" :closable="false" show-icon class="truncated-alert">
            <template #title>
              <span class="truncated-text">仅显示前 20 条，共 {{ g.total }} 条</span>
              <el-button type="primary" link size="small" @click="go(g.listRoute)">
                {{ g.listLabel }}
              </el-button>
            </template>
          </el-alert>

          <el-empty v-if="g.items.length === 0" :description="g.empty" :image-size="70" />

          <!-- 保修到期 -->
          <el-table
            v-else-if="g.type === 'warranty'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="资产编号" width="140" fixed="left">
              <template #default="{ row }">
                <router-link :to="`/assets/${row.id}`" class="asset-link">
                  {{ row.assetCode || '查看资产' }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="资产名称" min-width="150" show-overflow-tooltip />
            <el-table-column label="状态" width="92" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTagType(row.status)" effect="light">
                  {{ statusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="保修到期日" width="120">
              <template #default="{ row }">{{ formatDate(row.warrantyExpireDate) }}</template>
            </el-table-column>
            <el-table-column label="剩余天数" width="100" align="center">
              <template #default="{ row }">
                <el-tag v-if="row.daysRemaining !== null && row.daysRemaining !== undefined" size="small" :type="daysTagType(row.daysRemaining)">
                  {{ row.daysRemaining }} 天
                </el-tag>
                <span v-else class="text-muted">—</span>
              </template>
            </el-table-column>
          </el-table>

          <!-- 维保到期 -->
          <el-table
            v-else-if="g.type === 'maintenance'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="资产编号" width="140" fixed="left">
              <template #default="{ row }">
                <router-link :to="`/assets/${row.id}`" class="asset-link">
                  {{ row.assetCode || '查看资产' }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="资产名称" min-width="150" show-overflow-tooltip />
            <el-table-column label="维保类型" width="110" show-overflow-tooltip>
              <template #default="{ row }">{{ row.maintenanceType || '—' }}</template>
            </el-table-column>
            <el-table-column label="下次维保日期" width="120">
              <template #default="{ row }">{{ formatDate(row.nextMaintenanceDate) }}</template>
            </el-table-column>
            <el-table-column label="剩余天数" width="100" align="center">
              <template #default="{ row }">
                <el-tag v-if="row.daysRemaining !== null && row.daysRemaining !== undefined" size="small" :type="daysTagType(row.daysRemaining)">
                  {{ row.daysRemaining }} 天
                </el-tag>
                <span v-else class="text-muted">—</span>
              </template>
            </el-table-column>
            <el-table-column label="上次维保日期" width="120">
              <template #default="{ row }">{{ formatDate(row.lastMaintenanceDate) }}</template>
            </el-table-column>
            <el-table-column label="上次服务商" width="130" show-overflow-tooltip>
              <template #default="{ row }">{{ row.lastMaintenanceVendor || '—' }}</template>
            </el-table-column>
          </el-table>

          <!-- 待审批 -->
          <el-table
            v-else-if="g.type === 'approvals'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="审批单号" width="170" fixed="left">
              <template #default="{ row }">
                <router-link :to="`/approval-instances/${row.id}`" class="asset-link">
                  {{ row.instanceNo || `#${row.id}` }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column label="业务类型" width="110">
              <template #default="{ row }">{{ bizTypeLabel(row.bizType) }}</template>
            </el-table-column>
            <el-table-column label="标题" min-width="160" show-overflow-tooltip>
              <template #default="{ row }">{{ row.bizTitle || '—' }}</template>
            </el-table-column>
            <el-table-column label="申请人" width="110" show-overflow-tooltip>
              <template #default="{ row }">{{ row.applicantName || '—' }}</template>
            </el-table-column>
            <el-table-column label="进度" width="90" align="center">
              <template #default="{ row }">
                {{ row.currentStep ?? '—' }} / {{ row.totalSteps ?? '—' }}
              </template>
            </el-table-column>
            <el-table-column label="状态" width="92" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="approvalStatusTag(row.status)" effect="light">
                  {{ approvalStatusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="提交时间" width="150">
              <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
            </el-table-column>
          </el-table>

          <!-- 待处置 -->
          <el-table
            v-else-if="g.type === 'disposals'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="资产编号" width="140" fixed="left">
              <template #default="{ row }">
                <router-link :to="`/assets/${row.assetId}`" class="asset-link">
                  {{ row.assetCode || '查看资产' }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column prop="assetName" label="资产名称" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.assetName || '—' }}</template>
            </el-table-column>
            <el-table-column label="状态" width="92" align="center">
              <template #default="{ row }">
                <el-tag size="small" type="warning" effect="light">
                  {{ disposalStatusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="reason" label="处置原因" min-width="180" show-overflow-tooltip>
              <template #default="{ row }">{{ row.reason || '—' }}</template>
            </el-table-column>
            <el-table-column label="申请人" width="120" show-overflow-tooltip>
              <template #default="{ row }">
                {{ row.requestedByName || (row.requestedBy ? `#${row.requestedBy}` : '—') }}
              </template>
            </el-table-column>
            <el-table-column label="申请时间" width="150">
              <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
            </el-table-column>
          </el-table>

          <!-- 盘点差异 -->
          <el-table
            v-else-if="g.type === 'stocktakes'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="盘点单" min-width="170" fixed="left" show-overflow-tooltip>
              <template #default="{ row }">
                <router-link :to="`/stocktakes/${row.stocktakeId}`" class="asset-link">
                  {{ row.name || row.code || `盘点 #${row.stocktakeId}` }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column label="单号" width="140" show-overflow-tooltip>
              <template #default="{ row }">{{ row.code || '—' }}</template>
            </el-table-column>
            <el-table-column label="状态" width="100" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="stocktakeStatusTag(row.status)" effect="light">
                  {{ stocktakeStatusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="总条目" width="90" align="center">
              <template #default="{ row }">{{ row.totalCount ?? 0 }}</template>
            </el-table-column>
            <el-table-column label="差异数" width="90" align="center">
              <template #default="{ row }">
                <span class="danger-text">{{ row.diffCount ?? 0 }}</span>
              </template>
            </el-table-column>
            <el-table-column label="盘亏" width="90" align="center">
              <template #default="{ row }">{{ row.missingCount ?? 0 }}</template>
            </el-table-column>
            <el-table-column label="位置不符" width="100" align="center">
              <template #default="{ row }">{{ row.movedCount ?? 0 }}</template>
            </el-table-column>
          </el-table>

          <!-- 逾期未归还 -->
          <el-table
            v-else-if="g.type === 'overdueReturns'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="资产编号" width="140" fixed="left">
              <template #default="{ row }">
                <router-link :to="`/assets/${row.assetId}`" class="asset-link">
                  {{ row.assetCode || '查看资产' }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column prop="assetName" label="资产名称" min-width="150" show-overflow-tooltip>
              <template #default="{ row }">{{ row.assetName || '—' }}</template>
            </el-table-column>
            <el-table-column label="借用人" width="120" show-overflow-tooltip>
              <template #default="{ row }">{{ row.borrowerName || '—' }}</template>
            </el-table-column>
            <el-table-column label="预计归还日" width="120">
              <template #default="{ row }">{{ formatDate(row.expectedReturnDate) }}</template>
            </el-table-column>
            <el-table-column label="逾期天数" width="100" align="center">
              <template #default="{ row }">
                <span class="danger-text">{{ row.overdueDays ?? '—' }} 天</span>
              </template>
            </el-table-column>
          </el-table>

          <!-- 长期闲置 -->
          <el-table
            v-else-if="g.type === 'idle'"
            :data="g.items"
            stripe
            size="small"
            class="group-table"
          >
            <el-table-column label="资产编号" width="140" fixed="left">
              <template #default="{ row }">
                <router-link :to="`/assets/${row.id}`" class="asset-link">
                  {{ row.assetCode || '查看资产' }}
                </router-link>
              </template>
            </el-table-column>
            <el-table-column prop="name" label="资产名称" min-width="150" show-overflow-tooltip />
            <el-table-column label="状态" width="92" align="center">
              <template #default="{ row }">
                <el-tag size="small" :type="statusTagType(row.status)" effect="light">
                  {{ statusLabel(row.status) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column label="所属部门" width="130" show-overflow-tooltip>
              <template #default="{ row }">{{ row.departmentName || '—' }}</template>
            </el-table-column>
            <el-table-column label="闲置天数" width="100" align="center">
              <template #default="{ row }">
                <span class="danger-text">{{ row.idleDays ?? '—' }} 天</span>
              </template>
            </el-table-column>
            <el-table-column label="最后活动时间" width="150">
              <template #default="{ row }">{{ formatDateTime(row.lastActivityAt) }}</template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <el-card v-else class="tabs-card" shadow="never">
      <el-empty description="暂无提醒数据">
        <el-button type="primary" :loading="loading" @click="load">重新加载</el-button>
      </el-empty>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from 'dayjs'
import { RefreshRight } from '@element-plus/icons-vue'
import { remindersApi, type ReminderCenter, type ReminderGroupType } from '@/api/reminders'
import {
  DISPOSAL_STATUS_LABELS,
  STOCKTAKE_STATUS_LABELS,
  type DisposalStatus,
  type StocktakeStatus
} from '@/api/lifecycle'

const router = useRouter()

const data = ref<ReminderCenter | null>(null)
const loading = ref(false)
const error = ref(false)
const activeTab = ref<ReminderGroupType>('warranty')

const GROUP_ORDER: ReminderGroupType[] = [
  'warranty',
  'maintenance',
  'approvals',
  'disposals',
  'stocktakes',
  'overdueReturns',
  'idle'
]

const GROUP_META: Record<
  ReminderGroupType,
  { label: string; empty: string; listRoute: string; listLabel: string }
> = {
  warranty: {
    label: '保修到期',
    empty: '暂无即将到期的保修',
    listRoute: '/assets',
    listLabel: '进入资产台账'
  },
  maintenance: {
    label: '维保到期',
    empty: '暂无即将到期的维保',
    listRoute: '/maintenance',
    listLabel: '进入维保管理'
  },
  approvals: {
    label: '待审批',
    empty: '暂无待审批的申请',
    listRoute: '/approvals',
    listLabel: '进入审批中心'
  },
  disposals: {
    label: '待处置',
    empty: '暂无待处置的报废申请',
    listRoute: '/disposals',
    listLabel: '进入报废与处置'
  },
  stocktakes: {
    label: '盘点差异',
    empty: '暂无盘点差异',
    listRoute: '/stocktakes',
    listLabel: '进入资产盘点'
  },
  overdueReturns: {
    label: '逾期未归还',
    empty: '暂无逾期未归还的资产',
    listRoute: '/asset-transfers',
    listLabel: '进入领用与调拨'
  },
  idle: {
    label: '长期闲置',
    empty: '暂无长期闲置的资产',
    listRoute: '/assets',
    listLabel: '进入资产台账'
  }
}

interface GroupView {
  type: ReminderGroupType
  label: string
  items: Array<Record<string, any>>
  total: number
  truncated: boolean
  empty: string
  listRoute: string
  listLabel: string
}

const groupViews = computed<GroupView[]>(() => {
  const source = data.value?.groups || []
  return GROUP_ORDER.map((type) => {
    const found = source.find(group => group?.type === type)
    const items = Array.isArray(found?.items) ? (found?.items as Array<Record<string, any>>) : []
    const meta = GROUP_META[type]
    return {
      type,
      label: meta.label,
      items,
      total: typeof found?.total === 'number' ? found.total : items.length,
      truncated: Boolean(found?.truncated),
      empty: meta.empty,
      listRoute: meta.listRoute,
      listLabel: meta.listLabel
    }
  })
})

interface SummaryCell {
  key: string
  label: string
  value: number
  target: ReminderGroupType
}

const summaryCells = computed<SummaryCell[]>(() => {
  const s = data.value?.summary
  return [
    { key: 'warranty7', label: '保修 7 天内', value: s?.warranty7 ?? 0, target: 'warranty' },
    { key: 'warranty30', label: '保修 30 天内', value: s?.warranty30 ?? 0, target: 'warranty' },
    { key: 'maintenance30', label: '30 天内维保', value: s?.maintenance30 ?? 0, target: 'maintenance' },
    { key: 'approvalsPending', label: '待审批', value: s?.approvalsPending ?? 0, target: 'approvals' },
    { key: 'disposalsPending', label: '待处置', value: s?.disposalsPending ?? 0, target: 'disposals' },
    { key: 'stocktakeDiffs', label: '盘点差异', value: s?.stocktakeDiffs ?? 0, target: 'stocktakes' },
    { key: 'overdueReturns', label: '逾期未归还', value: s?.overdueReturns ?? 0, target: 'overdueReturns' },
    { key: 'idleOver90', label: '闲置超 90 天', value: s?.idleOver90 ?? 0, target: 'idle' }
  ]
})

async function load() {
  if (loading.value) return
  loading.value = true
  error.value = false
  try {
    const res = await remindersApi.getCenter()
    data.value = res.data
  } catch {
    // 错误提示由请求拦截器统一处理，页面保留重试入口
    error.value = true
  } finally {
    loading.value = false
  }
}

function go(route: string) {
  router.push(route).catch(() => {})
}

// ───────────── 展示辅助 ─────────────
const STATUS_LABELS: Record<string, string> = {
  in_use: '使用中',
  idle: '闲置',
  maintenance: '维护中',
  retired: '已退役',
  scrapped: '已报废'
}

const STATUS_TAG_TYPES: Record<string, 'success' | 'info' | 'warning' | 'danger' | 'primary'> = {
  in_use: 'success',
  idle: 'info',
  maintenance: 'warning',
  retired: 'danger',
  scrapped: 'info'
}

function statusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return STATUS_LABELS[status] || status
}

function statusTagType(status: string | null | undefined): 'success' | 'info' | 'warning' | 'danger' | 'primary' {
  return STATUS_TAG_TYPES[status || ''] || 'info'
}

function daysTagType(days: number): 'success' | 'info' | 'warning' | 'danger' | 'primary' {
  if (days <= 7) return 'danger'
  if (days <= 30) return 'warning'
  return 'info'
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD') : '—'
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : '—'
}

const BIZ_TYPE_LABELS: Record<string, string> = {
  purchase_request: '采购申请',
  asset_disposal: '报废处置'
}

function bizTypeLabel(type: string | null | undefined): string {
  if (!type) return '—'
  return BIZ_TYPE_LABELS[type] || type
}

const APPROVAL_STATUS_LABELS: Record<string, string> = {
  pending: '待审批',
  approved: '已通过',
  rejected: '已拒绝'
}

function approvalStatusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return APPROVAL_STATUS_LABELS[status] || status
}

function approvalStatusTag(status: string | null | undefined): 'success' | 'info' | 'warning' | 'danger' | 'primary' {
  if (status === 'approved') return 'success'
  if (status === 'rejected') return 'danger'
  if (status === 'pending') return 'warning'
  return 'info'
}

function disposalStatusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return DISPOSAL_STATUS_LABELS[status as DisposalStatus] ?? status
}

function stocktakeStatusLabel(status: string | null | undefined): string {
  if (!status) return '—'
  return STOCKTAKE_STATUS_LABELS[status as StocktakeStatus] ?? status
}

function stocktakeStatusTag(status: string | null | undefined): 'success' | 'info' | 'warning' | 'danger' | 'primary' {
  const map: Record<string, 'success' | 'info' | 'warning' | 'danger' | 'primary'> = {
    draft: 'info',
    in_progress: 'warning',
    completed: 'success',
    cancelled: 'danger'
  }
  return map[status || ''] || 'info'
}

onMounted(() => {
  load()
})
</script>

<style scoped>
.reminder-page {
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

.summary-card,
.tabs-card {
  border-radius: var(--radius-md) !important;
}

.summary-grid {
  display: grid;
  grid-template-columns: repeat(8, minmax(0, 1fr));
  gap: var(--space-2);
}

.summary-cell {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 2px;
  padding: var(--space-2) var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--bg-hover);
  cursor: pointer;
  text-align: left;
  min-width: 0;
  transition: border-color var(--transition-fast), background-color var(--transition-fast);
}

.summary-cell:hover {
  border-color: var(--border-hover);
  background: var(--bg-active);
}

.summary-cell--skeleton {
  display: block;
  cursor: default;
}

.summary-cell--active {
  border-color: var(--primary);
  background: var(--primary-bg);
}

.summary-cell__value {
  font-size: 20px;
  font-weight: 700;
  line-height: 1.2;
  color: var(--el-color-danger);
}

.summary-cell--zero .summary-cell__value {
  color: var(--text-muted);
}

.summary-cell__label {
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.3;
  word-break: break-word;
}

.load-error-block {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-4) 0;
}

.state-text {
  font-size: 13px;
  color: var(--text-muted);
}

.refresh-error {
  border-radius: var(--radius-md);
}

.reminder-tabs {
  min-width: 0;
}

.group-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--space-2);
}

.group-count {
  font-size: 13px;
  color: var(--text-secondary);
}

.truncated-alert {
  margin-bottom: var(--space-3);
}

.truncated-text {
  margin-right: var(--space-2);
}

.group-table {
  width: 100%;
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

.danger-text {
  color: var(--el-color-danger);
  font-weight: 600;
}

@media (max-width: 1200px) {
  .summary-grid {
    grid-template-columns: repeat(4, minmax(0, 1fr));
  }
}

@media (max-width: 768px) {
  .reminder-page {
    gap: var(--space-3);
  }
  .page-header {
    flex-direction: column;
    align-items: flex-start;
  }
  .summary-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
