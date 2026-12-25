<template>
  <div class="workbench page-container">
    <div class="wb-head">
      <div class="wb-head__main">
        <h1 class="wb-title">工作台</h1>
        <p class="wb-sub">{{ greeting }}，{{ displayName }} · {{ todayText }}</p>
      </div>
      <el-button :icon="RefreshRight" :loading="refreshing" @click="refreshAll">刷新</el-button>
    </div>

    <!-- ── 顶部 KPI ── -->
    <section v-if="canViewAssets" class="kpi-grid" aria-label="资产概览">
      <template v-if="statsLoading && !statsReady">
        <div v-for="n in 4" :key="`kpi-sk-${n}`" class="kpi-card kpi-card--skeleton">
          <el-skeleton animated :rows="1" />
        </div>
      </template>
      <template v-else-if="statsError && !statsReady">
        <div class="kpi-card kpi-card--error">
          <span class="state-text">资产概览加载失败</span>
          <el-button type="primary" link :loading="statsLoading" @click="loadStats">重试</el-button>
        </div>
      </template>
      <template v-else>
        <div
          class="kpi-card kpi-card--link"
          role="button"
          tabindex="0"
          @click="go('/assets')"
          @keydown.enter.prevent="go('/assets')"
        >
          <div class="kpi-card__icon kpi-card__icon--primary"><el-icon><Box /></el-icon></div>
          <div class="kpi-card__body">
            <div class="kpi-card__value">{{ totalAssets }}</div>
            <div class="kpi-card__label">总资产</div>
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-card__icon kpi-card__icon--success"><el-icon><Checked /></el-icon></div>
          <div class="kpi-card__body">
            <div class="kpi-card__value">{{ inUseCount }}</div>
            <div class="kpi-card__label">在用</div>
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-card__icon kpi-card__icon--muted"><el-icon><Clock /></el-icon></div>
          <div class="kpi-card__body">
            <div class="kpi-card__value">{{ idleCount }}</div>
            <div class="kpi-card__label">闲置</div>
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-card__icon kpi-card__icon--warning"><el-icon><Tools /></el-icon></div>
          <div class="kpi-card__body">
            <div class="kpi-card__value">{{ maintenanceCount }}</div>
            <div class="kpi-card__label">维保中</div>
          </div>
        </div>
      </template>
    </section>

    <div class="wb-grid">
      <!-- ── 左列 ── -->
      <div class="wb-col">
        <!-- 待我审批 -->
        <section v-if="canActApprovals" class="panel">
          <div class="panel__head">
            <h2 class="panel__title">
              <el-icon><Document /></el-icon>
              待我审批
              <span v-if="pendingTotal > 0" class="count-badge">{{ pendingTotal }}</span>
            </h2>
            <el-button v-if="canOpenApproval" type="primary" link @click="go('/approvals')">查看全部</el-button>
          </div>
          <div class="panel__body">
            <el-skeleton v-if="pendingLoading && !pendingReady" :rows="3" animated />
            <div v-else-if="pendingError && !pendingReady" class="state-block">
              <span class="state-text">待办加载失败</span>
              <el-button type="primary" link :loading="pendingLoading" @click="loadPending">重试</el-button>
            </div>
            <el-empty v-else-if="pendingItems.length === 0" description="暂无待我审批的事项" :image-size="60" />
            <ul v-else class="item-list">
              <li
                v-for="item in pendingItems"
                :key="item.id"
                class="item"
                :class="{ 'item--clickable': canOpenApproval }"
                @click="goApproval(item)"
              >
                <div class="item__main">
                  <div class="item__title">{{ approvalTitle(item) }}</div>
                  <div class="item__meta">
                    <el-tag size="small" type="info" effect="plain">{{ bizTypeLabel(item.bizType) }}</el-tag>
                    <span>提交人：{{ item.applicantName || '—' }}</span>
                    <span>{{ formatDateTime(item.createdAt) }}</span>
                  </div>
                </div>
                <el-icon v-if="canOpenApproval" class="item__arrow"><ArrowRight /></el-icon>
              </li>
            </ul>
            <div v-if="pendingReady && pendingTotal > pendingItems.length" class="panel__foot">
              仅显示最新 {{ pendingItems.length }} 条，共 {{ pendingTotal }} 条
            </div>
          </div>
        </section>

        <!-- 我的申请 -->
        <section class="panel">
          <div class="panel__head">
            <h2 class="panel__title">
              <el-icon><Document /></el-icon>
              我的申请
              <span v-if="myAppsTotal > 0" class="count-badge count-badge--muted">{{ myAppsTotal }}</span>
            </h2>
            <el-button v-if="canOpenApproval" type="primary" link @click="go('/approvals')">查看全部</el-button>
          </div>
          <div class="panel__body">
            <div v-if="!canOpenApproval" class="panel__note">当前账号无审批详情查看权限（approvals:read），仅显示申请状态。</div>
            <el-skeleton v-if="myAppsLoading && !myAppsReady" :rows="3" animated />
            <div v-else-if="myAppsError && !myAppsReady" class="state-block">
              <span class="state-text">申请记录加载失败</span>
              <el-button type="primary" link :loading="myAppsLoading" @click="loadMyApplications">重试</el-button>
            </div>
            <el-empty v-else-if="myAppsItems.length === 0" description="暂无我提交的申请" :image-size="60" />
            <ul v-else class="item-list">
              <li
                v-for="item in myAppsItems"
                :key="item.id"
                class="item"
                :class="{ 'item--clickable': canOpenApproval }"
                @click="goApproval(item)"
              >
                <div class="item__main">
                  <div class="item__title">{{ approvalTitle(item) }}</div>
                  <div class="item__meta">
                    <el-tag size="small" type="info" effect="plain">{{ bizTypeLabel(item.bizType) }}</el-tag>
                    <span>{{ formatDateTime(item.createdAt) }}</span>
                  </div>
                </div>
                <div class="item__right">
                  <el-tag size="small" :type="approvalStatusTag(item.status)" effect="light">
                    {{ approvalStatusLabel(item.status) }}
                  </el-tag>
                  <el-icon v-if="canOpenApproval" class="item__arrow"><ArrowRight /></el-icon>
                </div>
              </li>
            </ul>
            <div v-if="myAppsReady && myAppsTotal > myAppsItems.length" class="panel__foot">
              仅显示最新 {{ myAppsItems.length }} 条，共 {{ myAppsTotal }} 条
            </div>
          </div>
        </section>

        <!-- 我的资产 -->
        <section v-if="canViewAssets" class="panel">
          <div class="panel__head">
            <h2 class="panel__title">
              <el-icon><Box /></el-icon>
              我的资产
            </h2>
            <el-button type="primary" link @click="go('/assets')">全部资产</el-button>
          </div>
          <div class="panel__body">
            <div class="panel__note">当前登记在你名下的资产（按使用人筛选）。</div>
            <el-skeleton v-if="assetsLoading && !assetsReady" :rows="3" animated />
            <div v-else-if="assetsError && !assetsReady" class="state-block">
              <span class="state-text">资产列表加载失败</span>
              <el-button type="primary" link :loading="assetsLoading" @click="loadMyAssets">重试</el-button>
            </div>
            <el-empty v-else-if="assetsItems.length === 0" description="你名下暂无资产" :image-size="60" />
            <el-table v-else :data="assetsItems" size="small" class="asset-table">
              <el-table-column label="名称" min-width="140" show-overflow-tooltip>
                <template #default="{ row }">
                  <router-link :to="`/assets/${row.id}`" class="link">{{ row.name || '—' }}</router-link>
                </template>
              </el-table-column>
              <el-table-column label="编号" width="120" show-overflow-tooltip>
                <template #default="{ row }">
                  <span class="mono">{{ row.assetCode || '—' }}</span>
                </template>
              </el-table-column>
              <el-table-column label="状态" width="92">
                <template #default="{ row }">
                  <el-tag size="small" :type="statusTagType(row.status)" effect="light">
                    {{ statusLabel(row.status) }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column label="位置" min-width="120" show-overflow-tooltip>
                <template #default="{ row }">{{ row.location || '—' }}</template>
              </el-table-column>
            </el-table>
          </div>
        </section>
      </div>

      <!-- ── 右列 ── -->
      <div class="wb-col">
        <!-- 提醒 -->
        <section class="panel">
          <div class="panel__head">
            <h2 class="panel__title">
              <el-icon><Bell /></el-icon>
              提醒
            </h2>
            <el-button type="primary" link @click="go('/reminders')">提醒中心</el-button>
          </div>
          <div class="panel__body">
            <el-skeleton v-if="remindersLoading && !remindersReady" :rows="4" animated />
            <div v-else-if="remindersError && !remindersReady" class="state-block">
              <span class="state-text">提醒数据加载失败</span>
              <el-button type="primary" link :loading="remindersLoading" @click="loadReminders">重试</el-button>
            </div>
            <div v-else class="reminder-grid">
              <button
                v-for="cell in reminderCells"
                :key="cell.key"
                type="button"
                class="reminder-cell"
                :class="{ 'reminder-cell--zero': !cell.value }"
                @click="go('/reminders')"
              >
                <span class="reminder-cell__value">{{ cell.value }}</span>
                <span class="reminder-cell__label">{{ cell.label }}</span>
              </button>
            </div>
          </div>
        </section>

        <!-- 快捷入口 -->
        <section class="panel">
          <div class="panel__head">
            <h2 class="panel__title">快捷入口</h2>
          </div>
          <div class="panel__body">
            <el-empty v-if="quickEntries.length === 0" description="暂无可用快捷入口" :image-size="60" />
            <div v-else class="quick-grid">
              <button
                v-for="entry in quickEntries"
                :key="entry.key"
                type="button"
                class="quick-entry"
                @click="go(entry.route)"
              >
                <span class="quick-entry__icon" :class="`quick-entry__icon--${entry.tone}`">
                  <el-icon><component :is="entry.icon" /></el-icon>
                </span>
                <span class="quick-entry__text">
                  <span class="quick-entry__label">{{ entry.label }}</span>
                  <span class="quick-entry__desc">{{ entry.desc }}</span>
                </span>
              </button>
            </div>
          </div>
        </section>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import type { Component } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from 'dayjs'
import {
  ArrowRight,
  Bell,
  Box,
  Checked,
  Clock,
  Cpu,
  Document,
  Plus,
  RefreshRight,
  ShoppingCart,
  Tools
} from '@element-plus/icons-vue'
import { useAuthStore } from '@/stores/auth'
import { usePermissions } from '@/composables/usePermissions'
import { dashboardApi } from '@/api/dashboard'
import { assetsApi } from '@/api/assets'
import { approvalApi, type ApprovalInstance } from '@/api/purchases'
import { remindersApi, type ReminderCenter } from '@/api/reminders'
import type { Asset, DashboardStats } from '@/types'

const router = useRouter()
const authStore = useAuthStore()
const { has } = usePermissions()

// 权限：dashboard/stats 与 /assets 都需要 assets:read，my-pending 需要 approvals:act
const canViewAssets = computed(() => has('assets:read'))
const canActApprovals = computed(() => has('approvals:act'))
const canOpenApproval = computed(() => has('approvals:read'))

const displayName = computed(() => authStore.user?.fullName || authStore.user?.username || '用户')
const todayText = computed(() => dayjs().format('YYYY-MM-DD'))
const greeting = computed(() => {
  const hour = dayjs().hour()
  if (hour < 5) return '凌晨好'
  if (hour < 12) return '上午好'
  if (hour < 14) return '中午好'
  if (hour < 18) return '下午好'
  return '晚上好'
})

function go(route: string) {
  router.push(route).catch(() => {})
}

// ───────────── 工具函数 ─────────────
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

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : '—'
}

function approvalTitle(item: ApprovalInstance): string {
  return item.bizTitle || item.instanceNo || `申请 #${item.id}`
}

function goApproval(item: ApprovalInstance) {
  if (!canOpenApproval.value) return
  go(`/approval-instances/${item.id}`)
}

// ───────────── 顶部 KPI ─────────────
const statsData = ref<DashboardStats | null>(null)
const statsLoading = ref(false)
const statsReady = ref(false)
const statsError = ref(false)

async function loadStats() {
  if (!canViewAssets.value || statsLoading.value) return
  statsLoading.value = true
  statsError.value = false
  try {
    const res = await dashboardApi.getStats()
    statsData.value = res.data
    statsReady.value = true
  } catch {
    // 错误提示由请求拦截器统一处理，页面保留重试入口
    statsError.value = true
  } finally {
    statsLoading.value = false
  }
}

const totalAssets = computed(() => statsData.value?.totalAssets ?? 0)

function readStatusCount(...keys: string[]): number {
  const map = (statsData.value?.assetsByStatus || {}) as Record<string, number | undefined>
  for (const key of keys) {
    const value = map[key]
    if (typeof value === 'number') return value
  }
  return 0
}

const inUseCount = computed(() => readStatusCount('inUse', 'in_use'))
const idleCount = computed(() => readStatusCount('idle', 'IDLE'))
const maintenanceCount = computed(() => readStatusCount('maintenance'))

// ───────────── 待我审批 ─────────────
const pendingItems = ref<ApprovalInstance[]>([])
const pendingTotal = ref(0)
const pendingLoading = ref(false)
const pendingReady = ref(false)
const pendingError = ref(false)

async function loadPending() {
  if (!canActApprovals.value || pendingLoading.value) return
  pendingLoading.value = true
  pendingError.value = false
  try {
    const res = await approvalApi.myPending({ page: 1, page_size: 5 })
    pendingItems.value = res.data?.items || []
    pendingTotal.value = res.data?.total || 0
    pendingReady.value = true
  } catch {
    pendingError.value = true
  } finally {
    pendingLoading.value = false
  }
}

// ───────────── 我的申请 ─────────────
const myAppsItems = ref<ApprovalInstance[]>([])
const myAppsTotal = ref(0)
const myAppsLoading = ref(false)
const myAppsReady = ref(false)
const myAppsError = ref(false)

async function loadMyApplications() {
  if (myAppsLoading.value) return
  myAppsLoading.value = true
  myAppsError.value = false
  try {
    const res = await approvalApi.myApplications({ page: 1, page_size: 5 })
    myAppsItems.value = res.data?.items || []
    myAppsTotal.value = res.data?.total || 0
    myAppsReady.value = true
  } catch {
    myAppsError.value = true
  } finally {
    myAppsLoading.value = false
  }
}

// ───────────── 我的资产 ─────────────
const assetsItems = ref<Asset[]>([])
const assetsLoading = ref(false)
const assetsReady = ref(false)
const assetsError = ref(false)

async function loadMyAssets() {
  if (!canViewAssets.value || assetsLoading.value) return
  const myId = authStore.user?.id
  if (myId === undefined || myId === null) {
    assetsItems.value = []
    assetsReady.value = true
    return
  }
  assetsLoading.value = true
  assetsError.value = false
  try {
    // v3.1 起 GET /assets 支持 assigned_to 过滤（仍受数据范围限制）
    const res = await assetsApi.list({ assigned_to: myId, page: 1, page_size: 8 })
    assetsItems.value = res.data?.items || []
    assetsReady.value = true
  } catch {
    assetsError.value = true
  } finally {
    assetsLoading.value = false
  }
}

// ───────────── 提醒 ─────────────
const reminderCenter = ref<ReminderCenter | null>(null)
const remindersLoading = ref(false)
const remindersReady = ref(false)
const remindersError = ref(false)

async function loadReminders() {
  if (remindersLoading.value) return
  remindersLoading.value = true
  remindersError.value = false
  try {
    const res = await remindersApi.getCenter()
    reminderCenter.value = res.data
    remindersReady.value = true
  } catch {
    remindersError.value = true
  } finally {
    remindersLoading.value = false
  }
}

const reminderCells = computed(() => {
  const s = reminderCenter.value?.summary
  return [
    { key: 'warranty7', label: '保修 7 天内到期', value: s?.warranty7 ?? 0 },
    { key: 'warranty30', label: '保修 30 天内到期', value: s?.warranty30 ?? 0 },
    { key: 'maintenance30', label: '30 天内维保到期', value: s?.maintenance30 ?? 0 },
    { key: 'approvalsPending', label: '待审批', value: s?.approvalsPending ?? 0 },
    { key: 'disposalsPending', label: '待处置', value: s?.disposalsPending ?? 0 },
    { key: 'stocktakeDiffs', label: '盘点差异', value: s?.stocktakeDiffs ?? 0 },
    { key: 'overdueReturns', label: '逾期未归还', value: s?.overdueReturns ?? 0 },
    { key: 'idleOver90', label: '闲置超 90 天', value: s?.idleOver90 ?? 0 }
  ]
})

// ───────────── 快捷入口 ─────────────
interface QuickEntry {
  key: string
  label: string
  desc: string
  route: string
  icon: Component
  tone: 'primary' | 'warning' | 'success' | 'info'
}

const quickEntries = computed<QuickEntry[]>(() => {
  const list: QuickEntry[] = []
  if (has('assets:write')) {
    list.push({
      key: 'asset',
      label: '新增资产',
      desc: '登记一台新设备',
      route: '/assets/create',
      icon: Plus,
      tone: 'primary'
    })
  }
  if (has('purchases:create')) {
    list.push({
      key: 'purchase',
      label: '发起采购',
      desc: '提交采购申请',
      route: '/purchases',
      icon: ShoppingCart,
      tone: 'warning'
    })
  }
  if (has('stocktakes:write')) {
    list.push({
      key: 'stocktake',
      label: '发起盘点',
      desc: '创建盘点任务',
      route: '/stocktakes',
      icon: Checked,
      tone: 'success'
    })
  }
  if (has('ai:use')) {
    list.push({
      key: 'ai',
      label: '智能助手',
      desc: '自然语言查询与分析',
      route: '/ai',
      icon: Cpu,
      tone: 'info'
    })
  }
  return list
})

// ───────────── 刷新 ─────────────
const refreshing = ref(false)

async function refreshAll() {
  if (refreshing.value) return
  refreshing.value = true
  try {
    const tasks: Array<Promise<void>> = [loadReminders(), loadMyApplications()]
    if (canViewAssets.value) {
      tasks.push(loadStats(), loadMyAssets())
    }
    if (canActApprovals.value) {
      tasks.push(loadPending())
    }
    await Promise.all(tasks)
  } finally {
    refreshing.value = false
  }
}

onMounted(() => {
  loadReminders()
  loadMyApplications()
  if (canViewAssets.value) {
    loadStats()
    loadMyAssets()
  }
  if (canActApprovals.value) {
    loadPending()
  }
})
</script>

<style scoped>
.workbench {
  max-width: 1400px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.wb-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}

.wb-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
}

.wb-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-muted);
}

/* ── KPI ── */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-3);
}

.kpi-card {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-4);
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  min-width: 0;
}

.kpi-card--link {
  cursor: pointer;
  transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
}

.kpi-card--link:hover {
  border-color: var(--border-hover);
  box-shadow: var(--shadow-sm);
}

.kpi-card--skeleton {
  display: block;
}

.kpi-card--error {
  grid-column: 1 / -1;
  justify-content: center;
  color: var(--text-muted);
}

.kpi-card__icon {
  width: 40px;
  height: 40px;
  border-radius: var(--radius-md);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 18px;
  flex-shrink: 0;
}

.kpi-card__icon--primary {
  background: var(--primary-bg);
  color: var(--primary);
}

.kpi-card__icon--success {
  background: rgba(103, 194, 58, 0.12);
  color: #67c23a;
}

.kpi-card__icon--muted {
  background: var(--bg-hover);
  color: var(--text-muted);
}

.kpi-card__icon--warning {
  background: rgba(230, 162, 60, 0.14);
  color: #e6a23c;
}

.kpi-card__body {
  min-width: 0;
}

.kpi-card__value {
  font-size: 24px;
  font-weight: 700;
  line-height: 1.2;
  color: var(--text-primary);
}

.kpi-card__label {
  margin-top: 2px;
  font-size: 12px;
  color: var(--text-muted);
}

/* ── 两列布局 ── */
.wb-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr);
  gap: var(--space-4);
  align-items: start;
}

.wb-col {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  min-width: 0;
}

/* ── 通用面板 ── */
.panel {
  background: var(--card-bg);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  overflow: hidden;
  min-width: 0;
}

.panel__head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  border-bottom: 1px solid var(--border);
}

.panel__title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  margin: 0;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  min-width: 0;
}

.count-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 20px;
  height: 20px;
  padding: 0 6px;
  border-radius: var(--radius-full);
  background: var(--primary);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
}

.count-badge--muted {
  background: var(--bg-active);
  color: var(--text-secondary);
}

.panel__body {
  padding: var(--space-3) var(--space-4);
  min-height: 96px;
}

.panel__note {
  margin-bottom: var(--space-2);
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.5;
}

.panel__foot {
  margin-top: var(--space-2);
  font-size: 12px;
  color: var(--text-muted);
}

.state-block {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-6) var(--space-3);
}

.state-text {
  font-size: 13px;
  color: var(--text-muted);
}

/* ── 审批列表 ── */
.item-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
}

.item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-2) 0;
  border-bottom: 1px solid var(--border);
  min-width: 0;
}

.item:last-child {
  border-bottom: none;
}

.item--clickable {
  cursor: pointer;
}

.item--clickable:hover .item__title {
  color: var(--primary);
}

.item__main {
  min-width: 0;
  flex: 1;
}

.item__title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  transition: color var(--transition-fast);
}

.item__meta {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}

.item__right {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-shrink: 0;
}

.item__arrow {
  flex-shrink: 0;
  color: var(--text-muted);
  font-size: 14px;
}

/* ── 资产表 ── */
.asset-table {
  width: 100%;
}

.link {
  color: var(--el-color-primary);
  text-decoration: none;
}

.link:hover {
  text-decoration: underline;
}

.mono {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  color: var(--text-secondary);
}

/* ── 提醒 ── */
.reminder-grid {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: var(--space-2);
}

.reminder-cell {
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

.reminder-cell:hover {
  border-color: var(--border-hover);
  background: var(--bg-active);
}

.reminder-cell__value {
  font-size: 18px;
  font-weight: 700;
  color: var(--el-color-danger);
  line-height: 1.2;
}

.reminder-cell--zero .reminder-cell__value {
  color: var(--text-muted);
}

.reminder-cell__label {
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.3;
  word-break: break-word;
}

/* ── 快捷入口 ── */
.quick-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--space-2);
}

.quick-entry {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card-bg);
  cursor: pointer;
  text-align: left;
  min-width: 0;
  transition: border-color var(--transition-fast), background-color var(--transition-fast);
}

.quick-entry:hover {
  border-color: var(--border-hover);
  background: var(--bg-hover);
}

.quick-entry__icon {
  width: 34px;
  height: 34px;
  border-radius: var(--radius-md);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 16px;
  flex-shrink: 0;
}

.quick-entry__icon--primary {
  background: var(--primary-bg);
  color: var(--primary);
}

.quick-entry__icon--warning {
  background: rgba(230, 162, 60, 0.14);
  color: #e6a23c;
}

.quick-entry__icon--success {
  background: rgba(103, 194, 58, 0.12);
  color: #67c23a;
}

.quick-entry__icon--info {
  background: var(--bg-active);
  color: var(--text-secondary);
}

.quick-entry__text {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.quick-entry__label {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
}

.quick-entry__desc {
  font-size: 12px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* ── 响应式 ── */
@media (max-width: 1024px) {
  .wb-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}

@media (max-width: 768px) {
  .workbench {
    gap: var(--space-3);
  }
  .wb-head {
    flex-direction: column;
    align-items: flex-start;
  }
  .kpi-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .reminder-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .quick-grid {
    grid-template-columns: minmax(0, 1fr);
  }
  .panel__body {
    padding: var(--space-3);
  }
}
</style>
