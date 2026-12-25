<template>
  <div class="purchase-list page-container">
    <el-card class="main-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <h3 class="page-title">采购管理</h3>
            <span class="item-count">共 {{ purchaseStore.total }} 条</span>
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
            <el-button v-if="has('purchases:create')" type="primary" @click="showDialog('create')">
              <el-icon><Plus /></el-icon>
              新增采购申请
            </el-button>
          </div>
        </div>
      </template>

      <!-- Search -->
      <div class="search-bar">
        <el-input
          v-model="purchaseStore.params.keyword"
          placeholder="搜索标题/描述..."
          clearable
          class="search-input"
          @clear="search"
          @keyup.enter="search"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-select v-model="purchaseStore.params.status" placeholder="选择状态" clearable style="width: 150px" @change="search">
          <el-option label="草稿" value="draft" />
          <el-option label="待审批" value="pending" />
          <el-option label="已通过" value="approved" />
          <el-option label="已拒绝" value="rejected" />
          <el-option label="已采购" value="purchased" />
        </el-select>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="reset">重置</el-button>
      </div>

      <!-- 价格语义说明：后端按单价入库到每一条资产 -->
      <div class="price-note">
        <el-icon><InfoFilled /></el-icon>
        <span>价格均按「单价」录入与入库：合计 = 单价 × 数量（金额保留两位小数）。</span>
      </div>

      <!-- 从资产详情跳转过来时定位到的采购申请 -->
      <el-alert
        v-if="focusRequest"
        type="info"
        show-icon
        :closable="true"
        class="focus-alert"
        @close="clearFocus"
      >
        <template #title>
          采购申请 #{{ focusRequest.id }}：{{ focusRequest.title }}
          <span v-if="!focusOnPage" class="focus-note">（不在当前页，已单独查出）</span>
        </template>
        <div class="focus-actions">
          <el-button size="small" type="primary" link @click="openAssetDialog(focusRequest)">
            查看入库资产
          </el-button>
          <el-button size="small" link @click="clearFocus">取消定位</el-button>
        </div>
      </el-alert>
      <el-alert
        v-else-if="focusMissing"
        type="warning"
        show-icon
        :closable="true"
        class="focus-alert"
        title="未找到要定位的采购申请（可能已删除或无权限查看）"
        @close="clearFocus"
      />

      <!-- Table -->
      <el-table
        :data="purchaseStore.requests"
        v-loading="purchaseStore.loading"
        style="width: 100%"
        class="data-table"
        :row-class-name="rowClassName"
      >
        <template v-for="col in columns" :key="col.key">
          <el-table-column v-if="col.visible && col.key === 'title'" prop="title" label="标题" min-width="150" />
          <el-table-column v-if="col.visible && col.key === 'quantity'" prop="quantity" label="数量" width="80" />
          <el-table-column v-if="col.visible && col.key === 'estimatedPrice'" prop="estimatedPrice" label="单价" width="110">
            <template #default="{ row }">
              {{ formatMoney(row.estimatedPrice) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'totalPrice'" label="合计" width="130">
            <template #default="{ row }">
              <el-tooltip :content="rowTotalHint(row)" placement="top" :disabled="!rowTotalHint(row)">
                <span class="total-cell">{{ formatMoney(rowTotal(row)) }}</span>
              </el-tooltip>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'actualPrice'" prop="actualPrice" label="实际单价" width="110">
            <template #default="{ row }">
              {{ formatMoney(row.actualPrice) }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'status'" prop="status" label="状态" width="100">
            <template #default="{ row }">
              <el-tag :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'approverComment'" prop="approverComment" label="审批意见" width="150" show-overflow-tooltip>
            <template #default="{ row }">
              {{ row.approverComment || '-' }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'region'" prop="region" label="地区" width="120">
            <template #default="{ row }">
              {{ row.region || '-' }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'createdAt'" prop="createdAt" label="申请时间" width="160">
            <template #default="{ row }">
              {{ dayjs(row.createdAt).format('YYYY-MM-DD HH:mm') }}
            </template>
          </el-table-column>
        </template>
        <el-table-column label="操作" width="280" fixed="right">
          <template #default="{ row }">
            <div class="action-btn-group">
              <span
                v-if="has('purchases:create')"
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`编辑 ${row.title}`"
                @click="showDialog('edit', row)"
                @keydown.enter.prevent="showDialog('edit', row)"
              >
                <el-icon><Edit /></el-icon>
                <span>编辑</span>
              </span>
              <span
                v-if="has('purchases:create') && row.status === 'draft'"
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`提交 ${row.title}`"
                @click="handleSubmitRequest(row.id)"
                @keydown.enter.prevent="handleSubmitRequest(row.id)"
              >
                <el-icon><Promotion /></el-icon>
                <span>提交</span>
              </span>
              <span
                v-if="has('purchases:purchase') && row.status === 'approved'"
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`标记 ${row.title} 已采购`"
                @click="handlePurchase(row)"
                @keydown.enter.prevent="handlePurchase(row)"
              >
                <el-icon><ShoppingCart /></el-icon>
                <span>标记已采购</span>
              </span>
              <span
                v-if="row.status === 'purchased'"
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`查看 ${row.title} 的入库资产`"
                @click="openAssetDialog(row)"
                @keydown.enter.prevent="openAssetDialog(row)"
              >
                <el-icon><Box /></el-icon>
                <span>入库资产</span>
              </span>
              <span
                v-if="has('purchases:create')"
                class="action-link action-link--danger"
                role="button"
                tabindex="0"
                :aria-label="`删除 ${row.title}`"
                @click="handleDelete(row.id)"
                @keydown.enter.prevent="handleDelete(row.id)"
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
          v-model:current-page="purchaseStore.params.page"
          v-model:page-size="purchaseStore.params.page_size"
          :total="purchaseStore.total"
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
        <el-form-item label="标题" prop="title">
          <el-input v-model="form.title" placeholder="请输入标题" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" placeholder="请输入描述" />
        </el-form-item>
        <el-form-item label="数量" prop="quantity">
          <el-input-number v-model="form.quantity" :min="1" />
        </el-form-item>
        <el-form-item label="单价">
          <el-input-number v-model="form.estimated_price" :min="0" :precision="2" placeholder="请输入单价" />
          <div class="field-hint">录入的是单价，入库时按单价写入每一条资产</div>
        </el-form-item>
        <el-form-item label="合计">
          <div class="readonly-total">{{ formTotalText }}</div>
          <div class="field-hint">合计 = 单价 × 数量（只读，自动计算）</div>
        </el-form-item>
        <el-form-item label="供应商">
          <el-select v-model="form.supplier_id" placeholder="请选择供应商" clearable style="width: 100%">
            <el-option v-for="sup in purchaseStore.suppliers.filter(s => s.isActive)" :key="sup.id" :label="sup.name" :value="sup.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="地区">
          <el-input v-model="form.region" placeholder="请输入地区" maxlength="100" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="loading" @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="loading" :disabled="loading" @click="handleSubmit">确定</el-button>
      </template>
    </el-dialog>

    <!-- Purchase Dialog -->
    <el-dialog v-model="purchaseDialogVisible" title="标记已采购" width="min(92vw, 440px)" class="custom-dialog">
      <el-form label-width="90px">
        <el-form-item label="采购申请">
          <div class="purchase-target">{{ purchaseTarget?.title || '-' }}（数量 {{ purchaseQuantity }}）</div>
        </el-form-item>
        <el-form-item label="实际单价">
          <el-input-number v-model="actualPrice" :min="0" :precision="2" placeholder="请输入实际单价" />
        </el-form-item>
        <el-form-item label="合计">
          <div class="readonly-total">{{ purchaseTotalText }}</div>
          <div class="field-hint">合计 = 实际单价 × 数量（只读，自动计算）</div>
        </el-form-item>
      </el-form>
      <el-alert
        type="warning"
        :closable="false"
        show-icon
        class="purchase-alert"
        :title="`将按数量 ${purchaseQuantity} 生成 ${purchaseQuantity} 条资产（名称为「${purchaseTarget?.title || '标题'}」「标题 #2」…），每条资产的采购价都等于该单价。`"
      />
      <template #footer>
        <el-button :disabled="purchaseSubmitting" @click="purchaseDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="purchaseSubmitting" :disabled="purchaseSubmitting" @click="confirmPurchase">确定</el-button>
      </template>
    </el-dialog>

    <!-- 入库资产 Dialog（入库结果 / 已采购单据的关联资产） -->
    <el-dialog v-model="assetDialogVisible" :title="assetDialogTitle" width="min(92vw, 660px)" class="custom-dialog">
      <div class="asset-dialog-summary">{{ assetDialogSummary }}</div>
      <div v-loading="assetDialogLoading" class="asset-dialog-body">
        <el-table v-if="assetDialogAssets.length > 0" :data="assetDialogAssets" size="small" style="width: 100%">
          <el-table-column prop="assetCode" label="资产编号" min-width="150">
            <template #default="{ row }">
              <router-link :to="`/assets/${row.id}`" class="asset-link">{{ row.assetCode }}</router-link>
            </template>
          </el-table-column>
          <el-table-column prop="name" label="名称" min-width="150" show-overflow-tooltip />
          <el-table-column label="采购价" width="110">
            <template #default="{ row }">{{ formatMoney(row.purchasePrice) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="100">
            <template #default="{ row }">{{ assetStatusLabel(row.status) }}</template>
          </el-table-column>
          <el-table-column label="详情" width="80" align="center">
            <template #default="{ row }">
              <span
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`查看资产 ${row.assetCode}`"
                @click="goAssetDetail(row.id)"
                @keydown.enter.prevent="goAssetDetail(row.id)"
              >
                <el-icon><View /></el-icon>
                <span>查看</span>
              </span>
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else-if="!assetDialogLoading" description="该采购单暂无关联资产" :image-size="60" />
      </div>
      <template #footer>
        <el-button @click="assetDialogVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { usePurchaseStore } from '@/stores/purchases'
import { purchasesApi } from '@/api/purchases'
import { purchaseAssetsApi, type PurchaseAssetSummary } from '@/api/lifecycle'
import { usePermissions } from '@/composables/usePermissions'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import type { PurchaseRequest } from '@/types'
import { useColumnSettings } from '@/composables/useColumnSettings'
import type { ColumnOption } from '@/composables/useColumnSettings'
import dayjs from 'dayjs'

// 价格列名统一为「单价」：后端按单价入库到每一条资产，合计 = 单价 × 数量（只读计算）
const defaultColumns: ColumnOption[] = [
  { key: 'title', label: '标题', visible: true },
  { key: 'quantity', label: '数量', visible: true },
  { key: 'estimatedPrice', label: '单价', visible: true },
  { key: 'totalPrice', label: '合计', visible: true },
  { key: 'actualPrice', label: '实际单价', visible: false },
  { key: 'status', label: '状态', visible: true },
  { key: 'approverComment', label: '审批意见', visible: false },
  { key: 'region', label: '地区', visible: true },
  { key: 'createdAt', label: '申请时间', visible: true }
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
} = useColumnSettings('purchase-columns', defaultColumns)

const purchaseStore = usePurchaseStore()
const router = useRouter()
const route = useRoute()
const { has } = usePermissions()
const formRef = ref<FormInstance>()
const loading = ref(false)
const submittingId = ref<number | null>(null)
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const currentId = ref<number | null>(null)

// NOTE: approvals are handled exclusively by the approval-instance engine
// (src/views/approvals, /approval-instances/{id}/approve|reject). This page has no
// ad-hoc approve/reject path.
const purchaseDialogVisible = ref(false)
const purchaseSubmitting = ref(false)
const actualPrice = ref<number | undefined>()
const purchaseRequestId = ref<number | null>(null)
const purchaseTarget = ref<PurchaseRequest | null>(null)

// 入库结果 / 关联资产
const assetDialogVisible = ref(false)
const assetDialogLoading = ref(false)
const assetDialogTitle = ref('采购入库资产')
const assetDialogSummary = ref('')
const assetDialogAssets = ref<PurchaseAssetSummary[]>([])

const form = reactive({
  title: '',
  description: '',
  quantity: 1,
  estimated_price: undefined as number | undefined,
  supplier_id: undefined as number | undefined,
  region: ''
})

const rules: FormRules = {
  title: [{ required: true, message: '请输入标题', trigger: 'blur' }],
  quantity: [{ required: true, message: '请输入数量', trigger: 'blur' }]
}

const dialogTitle = computed(() => dialogMode.value === 'create' ? '新增采购申请' : '编辑采购申请')

// ── 价格语义：单价 × 数量 = 合计（金额两位小数） ──
function formatMoney(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '-'
  const n = Number(value)
  return Number.isFinite(n) ? `¥${n.toFixed(2)}` : '-'
}

/** 生效单价：实际单价优先，其次为单价 */
function rowUnitPrice(row: PurchaseRequest): number | null {
  const raw = row.actualPrice ?? row.estimatedPrice
  if (raw === null || raw === undefined) return null
  const n = Number(raw)
  return Number.isFinite(n) ? n : null
}

/** 合计 = 单价 × 数量 */
function rowTotal(row: PurchaseRequest): number | null {
  const unit = rowUnitPrice(row)
  if (unit === null) return null
  const qty = Number(row.quantity)
  return Number.isFinite(qty) ? unit * qty : null
}

/** 合计的计算口径说明（实际单价优先，其次单价） */
function rowTotalHint(row: PurchaseRequest): string {
  const unit = rowUnitPrice(row)
  if (unit === null) return ''
  const qty = Number(row.quantity) || 0
  const label = row.actualPrice !== null && row.actualPrice !== undefined ? '实际单价' : '单价'
  return `${label} ${formatMoney(unit)} × 数量 ${qty} = ${formatMoney(unit * qty)}`
}

// 弹窗里的只读合计
const formTotalText = computed(() => {
  const price = form.estimated_price
  const qty = Number(form.quantity)
  if (price === null || price === undefined || !Number.isFinite(qty) || qty <= 0) return '-'
  return formatMoney(Number(price) * qty)
})

const purchaseQuantity = computed(() => Math.max(Number(purchaseTarget.value?.quantity) || 1, 1))

const purchaseTotalText = computed(() => {
  const unit = actualPrice.value ?? purchaseTarget.value?.estimatedPrice ?? null
  if (unit === null || unit === undefined) return '-'
  return formatMoney(Number(unit) * purchaseQuantity.value)
})

// ── 资产状态 / 入库资产 ──
const assetStatusMap: Record<string, string> = {
  in_use: '在用',
  idle: '闲置',
  maintenance: '维保中',
  retired: '已退役',
  scrapped: '已报废'
}

function assetStatusLabel(status: string): string {
  return assetStatusMap[status] || status || '-'
}

function goAssetDetail(id: number) {
  assetDialogVisible.value = false
  router.push(`/assets/${id}`)
}

/** 已采购单据：用 purchaseAssetsApi.list(requestId) 读取关联资产 */
async function openAssetDialog(row: PurchaseRequest) {
  assetDialogTitle.value = `入库资产 · ${row.title}`
  assetDialogSummary.value = '正在加载该采购单关联的资产…'
  assetDialogAssets.value = []
  assetDialogVisible.value = true
  assetDialogLoading.value = true
  try {
    const res = await purchaseAssetsApi.list(row.id)
    const list = Array.isArray(res.data) ? res.data : []
    assetDialogAssets.value = list
    assetDialogSummary.value = `该采购单关联 ${list.length} 条资产（数量 ${row.quantity}）`
  } catch {
    // Toast handled by the request interceptor
    assetDialogSummary.value = '加载关联资产失败'
  } finally {
    assetDialogLoading.value = false
  }
}

const statusMap: Record<string, string> = {
  draft: '草稿',
  pending: '待审批',
  approved: '已通过',
  rejected: '已拒绝',
  purchased: '已采购'
}

function statusLabel(status: string) {
  return statusMap[status] || status
}

function statusTagType(status: string) {
  const map: Record<string, any> = {
    draft: 'info',
    pending: 'warning',
    approved: 'success',
    rejected: 'danger',
    purchased: 'success'
  }
  return map[status] || 'info'
}

function showDialog(mode: 'create' | 'edit', data?: PurchaseRequest) {
  dialogMode.value = mode
  if (mode === 'create') {
    currentId.value = null
    Object.assign(form, {
      title: '',
      description: '',
      quantity: 1,
      estimated_price: undefined,
      supplier_id: undefined,
      region: ''
    })
  } else {
    currentId.value = data!.id
    Object.assign(form, {
      title: data!.title,
      description: data!.description || '',
      quantity: data!.quantity,
      estimated_price: data!.estimatedPrice,
      supplier_id: data!.supplierId ?? undefined,
      region: data!.region || ''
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
      await purchaseStore.create(form as any)
      ElMessage.success('创建成功')
    } else {
      await purchaseStore.update(currentId.value!, form as any)
      ElMessage.success('保存成功')
    }
    dialogVisible.value = false
  } catch {
    // Toast handled by the request interceptor
  } finally {
    loading.value = false
  }
}

async function handleSubmitRequest(id: number) {
  if (submittingId.value !== null) return
  try {
    await ElMessageBox.confirm('确定要提交此采购申请吗？提交后将进入审批流程。', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  submittingId.value = id
  try {
    await purchaseStore.submit(id)
    ElMessage.success('提交成功')
  } catch {
    // Toast handled by the request interceptor
  } finally {
    submittingId.value = null
  }
}

function handlePurchase(row: PurchaseRequest) {
  if (purchaseSubmitting.value) return
  purchaseRequestId.value = row.id ?? null
  purchaseTarget.value = row
  actualPrice.value = row.actualPrice ?? row.estimatedPrice ?? undefined
  purchaseDialogVisible.value = true
}

async function confirmPurchase() {
  if (purchaseRequestId.value === null || purchaseSubmitting.value) return
  const requestId = purchaseRequestId.value
  purchaseSubmitting.value = true
  try {
    // POST /purchase-requests/{id}/purchase 返回 { purchase_request, assets: [...] }
    // —— 按 quantity 生成 N 条资产，不能假设只有一条。
    const res: any = await purchasesApi.markPurchased(requestId, actualPrice.value ?? undefined)
    const data = res?.data || {}
    let assets: PurchaseAssetSummary[] = Array.isArray(data.assets) ? data.assets : []
    if (assets.length === 0) {
      // 响应未带资产时回退到关联资产接口
      try {
        const fallback = await purchaseAssetsApi.list(requestId)
        assets = Array.isArray(fallback.data) ? fallback.data : []
      } catch {
        assets = []
      }
    }
    purchaseDialogVisible.value = false
    await purchaseStore.fetchRequests().catch(() => {})
    if (assets.length > 0) {
      ElMessage.success(`已标记为已采购，已生成 ${assets.length} 条资产`)
    } else {
      ElMessage.warning('已标记为已采购，但未查询到生成的资产')
    }
    assetDialogTitle.value = '采购入库结果'
    assetDialogSummary.value = `已生成 ${assets.length} 条资产（采购数量 ${purchaseTarget.value?.quantity ?? assets.length}），点击编号可跳转资产详情`
    assetDialogAssets.value = assets
    assetDialogVisible.value = true
  } catch {
    // Toast handled by the request interceptor
  } finally {
    purchaseSubmitting.value = false
  }
}

async function handleDelete(id: number) {
  if (submittingId.value !== null) return
  try {
    await ElMessageBox.confirm('确定要删除此采购申请吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  submittingId.value = id
  try {
    await purchaseStore.remove(id)
    ElMessage.success('删除成功')
  } catch {
    // Toast handled by the request interceptor
  } finally {
    submittingId.value = null
  }
}

async function search() {
  purchaseStore.params.page = 1
  await purchaseStore.fetchRequests()
}

async function reset() {
  purchaseStore.params.keyword = ''
  purchaseStore.params.status = ''
  purchaseStore.params.page = 1
  await purchaseStore.fetchRequests()
}

async function handlePageChange(page: number) {
  purchaseStore.params.page = page
  await purchaseStore.fetchRequests()
}

async function handleSizeChange(size: number) {
  purchaseStore.params.page_size = size
  purchaseStore.params.page = 1
  await purchaseStore.fetchRequests()
}

onMounted(() => {
  // Toasts are owned by the interceptor — swallow rejections so they do not bubble as unhandled
  purchaseStore
    .fetchRequests()
    .catch(() => {})
    .then(() => applyRouteFocus())
  purchaseStore.fetchSuppliers().catch(() => {})
})

// ───────────── 从资产详情跳转定位（/purchases?id=N） ─────────────
const focusId = ref<number | null>(null)
const focusRequest = ref<PurchaseRequest | null>(null)
const focusMissing = ref(false)

const focusOnPage = computed(() =>
  Boolean(focusId.value && purchaseStore.requests.some(row => row.id === focusId.value))
)

function rowClassName({ row }: { row: PurchaseRequest }) {
  return focusId.value && row.id === focusId.value ? 'focus-row' : ''
}

function clearFocus() {
  focusId.value = null
  focusRequest.value = null
  focusMissing.value = false
  // 去掉地址栏里的 id，避免刷新后再次定位
  const query = { ...route.query }
  delete query.id
  router.replace({ path: route.path, query }).catch(() => {})
}

async function applyRouteFocus() {
  const raw = route.query.id
  const text = Array.isArray(raw) ? raw[0] : raw
  const id = Number(text)
  if (!text || !Number.isFinite(id) || id <= 0) return
  focusId.value = Math.trunc(id)

  const hit = purchaseStore.requests.find(row => row.id === focusId.value)
  if (hit) {
    focusRequest.value = hit
    return
  }
  // 不在当前页：单独查一次，拿到标题与关联资产入口
  try {
    const res = await purchasesApi.get(focusId.value)
    focusRequest.value = res.data
  } catch {
    focusMissing.value = true
  }
}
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

.focus-alert {
  margin-bottom: 12px;
}

.focus-actions {
  display: flex;
  gap: 8px;
  margin-top: 4px;
}

.focus-note {
  font-size: 12px;
  color: var(--text-secondary);
}

/* el-table 的行在子组件里渲染，需要穿透 scoped 样式 */
:deep(.el-table__row.focus-row > td.el-table__cell) {
  background-color: var(--el-color-primary-light-9);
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

.no-action {
  color: var(--text-muted);
  font-size: 12px;
}

.price-note {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: var(--radius-sm, 6px);
  background: var(--bg-page);
  border: 1px solid var(--border);
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 1.5;
}

.readonly-total {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  font-variant-numeric: tabular-nums;
}

.total-cell {
  font-variant-numeric: tabular-nums;
}

.field-hint {
  width: 100%;
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.5;
  margin-top: 4px;
}

.purchase-target {
  font-size: 13px;
  color: var(--text-primary);
  word-break: break-all;
}

.purchase-alert {
  margin-top: 4px;
}

.asset-dialog-summary {
  font-size: 13px;
  color: var(--text-secondary);
  margin-bottom: 10px;
  line-height: 1.5;
}

.asset-dialog-body {
  min-height: 90px;
}

.asset-link {
  color: var(--primary);
  font-weight: 500;
  text-decoration: none;
}

.asset-link:hover {
  text-decoration: underline;
}

.custom-dialog :deep(.el-dialog) {
  border-radius: var(--radius-lg) !important;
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

/* ── Tablet ── */
@media (max-width: 1024px) {
  .purchase-page { padding: 14px; }
}
/* ── Small Mobile ── */
@media (max-width: 480px) {
  .purchase-page { padding: 8px; }
  .card-header { flex-direction: column; align-items: flex-start; gap: 8px; }
  .search-bar { flex-wrap: wrap; gap: 8px; }
  .search-input { width: 100%; min-width: 0; }
  .pagination { justify-content: center; flex-wrap: wrap; gap: 8px; }
}

</style>
