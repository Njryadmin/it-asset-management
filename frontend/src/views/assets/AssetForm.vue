<template>
  <div class="asset-form">
    <el-card v-loading="mountedLoading">
      <template #header>
        <span>{{ isEdit ? '编辑资产' : '新增资产' }}</span>
      </template>
      <div v-if="mountedLoading" class="loading-placeholder">
        <el-skeleton :rows="8" animated />
      </div>
      <el-form v-show="!mountedLoading"
        ref="formRef"
        :model="form"
        :rules="rules"
        label-width="120px"
        class="form-container"
      >
        <el-form-item label="资产名称" prop="name">
          <el-input v-model="form.name" placeholder="请输入资产名称" />
        </el-form-item>
        <el-form-item label="资产编号" prop="asset_code">
          <el-input v-model="form.asset_code" placeholder="请输入资产编号" />
        </el-form-item>
        <el-form-item label="序列号" prop="serial_number">
          <el-input v-model="form.serial_number" placeholder="请输入序列号" />
        </el-form-item>
        <el-form-item label="资产分类" prop="category_id">
          <el-select v-model="form.category_id" placeholder="请选择分类">
            <el-option v-for="cat in flatCategories" :key="cat.id" :label="cat.name" :value="cat.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="供应商" prop="supplier_id">
          <el-select v-model="form.supplier_id" placeholder="请选择供应商" clearable>
            <el-option v-for="sup in assetStore.suppliers.filter(s => s.isActive)" :key="sup.id" :label="sup.name" :value="sup.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="使用部门" prop="department_id">
          <el-select v-model="form.department_id" placeholder="请选择部门" clearable>
            <el-option v-for="dept in flatDepartments" :key="dept.id" :label="dept.name" :value="dept.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="使用人" prop="assigned_to">
          <el-select
            v-model="form.assigned_to"
            placeholder="输入姓名搜索并选择使用人"
            clearable
            filterable
            remote
            :remote-method="searchUsers"
            :loading="userLoading"
            :disabled="!canReadUsers"
            style="width: 100%"
          >
            <el-option
              v-for="user in assignedUserOptions"
              :key="user.id"
              :label="userLabel(user)"
              :value="user.id"
            />
          </el-select>
          <div v-if="!canReadUsers" class="form-hint">当前账号没有用户列表查看权限，无法选择使用人</div>
        </el-form-item>
        <el-form-item label="资产状态" prop="status">
          <el-select
            v-model="form.status"
            placeholder="请选择状态"
            :loading="transitionsLoading"
            :disabled="statusLocked"
            style="width: 100%"
          >
            <el-option
              v-for="opt in statusOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
              :disabled="opt.disabled"
            />
          </el-select>
          <div class="form-hint" :class="{ 'form-hint--warning': statusLocked }">{{ statusHint }}</div>
        </el-form-item>
        <el-form-item label="购买日期" prop="purchase_date">
          <el-date-picker
            v-model="form.purchase_date"
            type="date"
            placeholder="选择日期"
            format="YYYY-MM-DD"
            value-format="YYYY-MM-DD"
          />
        </el-form-item>
        <el-form-item label="购买价格" prop="purchase_price">
          <el-input-number v-model="form.purchase_price" :min="0" :precision="2" placeholder="请输入购买价格" />
        </el-form-item>
        <el-form-item label="保修到期日" prop="warranty_expire_date">
          <el-date-picker
            v-model="form.warranty_expire_date"
            type="date"
            placeholder="选择日期"
            format="YYYY-MM-DD"
            value-format="YYYY-MM-DD"
          />
        </el-form-item>
        <el-form-item label="备注" prop="description">
          <el-input v-model="form.description" type="textarea" :rows="3" placeholder="请输入备注" />
        </el-form-item>
        <el-form-item label="品牌" prop="brand">
          <el-input v-model="form.brand" placeholder="请输入品牌" maxlength="100" />
        </el-form-item>
        <el-form-item label="型号" prop="model">
          <el-input v-model="form.model" placeholder="请输入型号" maxlength="100" />
        </el-form-item>
        <el-form-item label="存放地点" prop="location">
          <el-input v-model="form.location" placeholder="请输入存放地点" maxlength="200" />
        </el-form-item>
        <el-form-item label="规格参数" prop="specs">
          <el-input v-model="form.specs" placeholder="请输入规格参数" maxlength="500" />
        </el-form-item>
        <el-form-item label="地区" prop="region">
          <el-input v-model="form.region" placeholder="请输入地区" maxlength="100" />
        </el-form-item>
        <el-form-item label="重要程度" prop="importance_level">
          <el-select v-model="form.importance_level" placeholder="请选择重要程度" clearable>
            <el-option label="高重要" value="critical" />
            <el-option label="中重要" value="important" />
            <el-option label="一般" value="normal" />
            <el-option label="低重要" value="low" />
          </el-select>
        </el-form-item>
        <el-form-item label="折旧年限" prop="depreciation_years">
          <el-input-number v-model="form.depreciation_years" :min="1" :max="30" placeholder="请输入折旧年限" />
        </el-form-item>
        <el-form-item label="折旧方法" prop="depreciation_method">
          <el-select v-model="form.depreciation_method" placeholder="请选择折旧方法" clearable>
            <el-option label="直线法" value="straight-line" />
            <el-option label="双倍余额递减法" value="declining-balance" />
          </el-select>
        </el-form-item>
        <el-form-item label="残值率(%)" prop="salvage_rate">
          <el-input-number v-model="form.salvage_rate" :min="0" :max="100" :precision="2" placeholder="请输入残值率" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="loading" :disabled="loading" @click="handleSubmit">
            {{ isEdit ? '保存' : '创建' }}
          </el-button>
          <el-button :disabled="loading" @click="$router.back()">取消</el-button>
        </el-form-item>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, onBeforeUnmount } from 'vue'
import { useRouter, useRoute } from 'vue-router'
import { useAssetStore } from '@/stores/assets'
import { assetsApi } from '@/api/assets'
import { assetStatusApi } from '@/api/lifecycle'
import { usersApi } from '@/api/users'
import { usePermissions } from '@/composables/usePermissions'
import type { User } from '@/types'
import { ElMessage } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'

const router = useRouter()
const route = useRoute()
const assetStore = useAssetStore()
const { has } = usePermissions()
const formRef = ref<FormInstance>()
const loading = ref(false)
const mountedLoading = ref(true)  // Show skeleton until options are loaded
const assetId = computed(() => Number(route.params.id))
const isEdit = computed(() => !!assetId.value)

const form = reactive({
  name: '',
  asset_code: '',
  serial_number: '',
  category_id: undefined as number | undefined,
  supplier_id: undefined as number | undefined,
  department_id: undefined as number | undefined,
  assigned_to: undefined as number | undefined,
  status: 'idle' as string,
  purchase_date: undefined as string | undefined,
  purchase_price: undefined as number | undefined,
  warranty_expire_date: undefined as string | undefined,
  description: '',
  region: '',
  brand: '',
  model: '',
  location: '',
  specs: '',
  importance_level: '' as '' | 'critical' | 'important' | 'normal' | 'low',
  depreciation_years: undefined as number | undefined,
  depreciation_method: '' as '' | 'straight-line' | 'declining-balance',
  salvage_rate: undefined as number | undefined
})

const rules: FormRules = {
  name: [{ required: true, message: '请输入资产名称', trigger: 'blur' }],
  asset_code: [{ required: true, message: '请输入资产编号', trigger: 'blur' }],
  category_id: [{ required: true, message: '请选择资产分类', trigger: 'change' }],
  status: [{ required: true, message: '请选择资产状态', trigger: 'change' }],
  depreciation_years: [{ type: 'number', min: 1, max: 30, message: '折旧年限需在1-30之间', trigger: 'blur' }],
  salvage_rate: [{ type: 'number', min: 0, max: 100, message: '残值率需在0-100之间', trigger: 'blur' }]
}

// ───────────────────────── 资产状态机（GET /asset-status/transitions） ─────────────────────────

const FALLBACK_STATUS_LABELS: Record<string, string> = {
  in_use: '使用中',
  idle: '闲置',
  maintenance: '维护中',
  retired: '已退役',
  scrapped: '已报废'
}

const transitionsMap = ref<Record<string, string[]>>({})
const statusLabelMap = ref<Record<string, string>>({})
const transitionsLoading = ref(false)
const transitionsError = ref(false)
/** 编辑时后端返回的原始状态；新建时为空 */
const currentStatus = ref('')

function labelForStatus(value: string): string {
  return statusLabelMap.value[value] || FALLBACK_STATUS_LABELS[value] || value
}

async function loadTransitions() {
  transitionsLoading.value = true
  transitionsError.value = false
  try {
    const res = await assetStatusApi.getTransitions()
    const map: Record<string, string[]> = {}
    for (const t of res.data.transitions || []) {
      map[t.from] = Array.isArray(t.to) ? t.to : []
    }
    const labels: Record<string, string> = {}
    for (const l of res.data.labels || []) {
      labels[l.value] = l.label
    }
    transitionsMap.value = map
    statusLabelMap.value = labels
  } catch {
    // 兜底：规则拿不到时只允许保留当前状态（新建固定闲置）
    transitionsError.value = true
  } finally {
    transitionsLoading.value = false
  }
}

/** 已报废资产的状态只能由报废处置流程变更 */
const statusLocked = computed(() => isEdit.value && currentStatus.value === 'scrapped')

const statusOptions = computed<Array<{ value: string; label: string; disabled?: boolean }>>(() => {
  if (!isEdit.value) {
    // 新建：只允许后端默认的初始状态「闲置」，不提供「已报废」
    return [{ value: 'idle', label: labelForStatus('idle') }]
  }
  const cur = currentStatus.value
  if (!cur) return []
  if (cur === 'scrapped') {
    return [{ value: 'scrapped', label: labelForStatus(cur), disabled: true }]
  }
  const options: Array<{ value: string; label: string; disabled?: boolean }> = [
    { value: cur, label: `${labelForStatus(cur)}（当前）` }
  ]
  if (transitionsError.value) return options
  // 永远不提供「已报废」：只有报废处置完成才会置 scrapped
  const targets = (transitionsMap.value[cur] || []).filter(v => v !== 'scrapped')
  for (const t of targets) {
    options.push({ value: t, label: labelForStatus(t) })
  }
  return options
})

const statusHint = computed(() => {
  if (statusLocked.value) return '已报废资产的状态只能由报废处置流程变更'
  if (!isEdit.value) {
    return '新建资产状态固定为「闲置」；「已报废」只能由报废处置流程产生，不能在此设置。'
  }
  if (transitionsError.value) {
    return '状态流转规则加载失败，当前仅可保留原状态，请刷新页面后重试。'
  }
  return '状态流转规则：闲置 / 使用中 可转为 使用中、闲置、维护中、已退役；维护中、已退役 只能转为 闲置、使用中；「已报废」只能由报废处置流程产生。'
})

// ───────────────────────── 使用人远程搜索 ─────────────────────────

const canReadUsers = computed(() => has('users:read'))
const userOptions = ref<User[]>([])
const userLabels = ref<Record<number, string>>({})
const userLoading = ref(false)
const assignedUserName = ref('')
let userSearchTimer: ReturnType<typeof setTimeout> | null = null
let userSearchSeq = 0

function userLabel(user: User): string {
  return user.fullName || user.username || `用户 #${user.id}`
}

function makeUserOption(id: number, name?: string | null): User {
  return {
    id,
    username: '',
    email: '',
    fullName: name || `用户 #${id}`,
    isActive: true,
    isSuperuser: false,
    createdAt: ''
  }
}

const assignedUserOptions = computed<User[]>(() => {
  const list = [...userOptions.value]
  const current = form.assigned_to
  if (current != null && !list.some(u => u.id === current)) {
    // 已选过的用户即使不在当前搜索结果里也要保留姓名标签，避免回退成数字 ID
    list.unshift(makeUserOption(current, userLabels.value[current] || assignedUserName.value))
  }
  return list
})

async function loadUsers(keyword: string) {
  if (!canReadUsers.value) return
  const seq = ++userSearchSeq
  userLoading.value = true
  try {
    const res = await usersApi.list({
      page: 1,
      page_size: 20,
      keyword: keyword || undefined
    })
    if (seq !== userSearchSeq) return
    const items = res.data.items || []
    userOptions.value = items
    const labels = { ...userLabels.value }
    for (const user of items) {
      labels[user.id] = userLabel(user)
    }
    userLabels.value = labels
  } catch {
    if (seq === userSearchSeq) userOptions.value = []
  } finally {
    if (seq === userSearchSeq) userLoading.value = false
  }
}

function searchUsers(keyword: string) {
  if (userSearchTimer) clearTimeout(userSearchTimer)
  userSearchTimer = setTimeout(() => {
    loadUsers((keyword || '').trim())
  }, 300)
}

const flatCategories = computed(() => {
  const result: any[] = []
  function flatten(cats: any[], level = 0) {
    for (const cat of cats) {
      result.push({ ...cat, level })
      if (cat.children?.length) {
        flatten(cat.children, level + 1)
      }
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
      if (dept.children?.length) {
        flatten(dept.children, level + 1)
      }
    }
  }
  flatten(assetStore.departments)
  return result
})

/** Plain YYYY-MM-DD, or undefined — a datetime string is rejected by the backend date field */
function toPlainDate(value?: string | null): string | undefined {
  if (!value) return undefined
  return String(value).slice(0, 10)
}

function buildPayload() {
  return {
    name: form.name,
    asset_code: form.asset_code,
    serial_number: form.serial_number || undefined,
    category_id: form.category_id,
    supplier_id: form.supplier_id,
    department_id: form.department_id,
    // 显式 null 表示清空使用人；不传则后端保持原值
    assigned_to: form.assigned_to ?? null,
    status: form.status,
    purchase_date: toPlainDate(form.purchase_date),
    purchase_price: form.purchase_price,
    warranty_expire_date: toPlainDate(form.warranty_expire_date),
    description: form.description || undefined,
    region: form.region || undefined,
    brand: form.brand || undefined,
    model: form.model || undefined,
    location: form.location || undefined,
    specs: form.specs || undefined,
    // Enum fields: send undefined instead of '' so the server never 422s on an empty enum
    importance_level: form.importance_level || undefined,
    depreciation_years: form.depreciation_years,
    depreciation_method: form.depreciation_method || undefined,
    salvage_rate: form.salvage_rate
  }
}

async function handleSubmit() {
  if (!formRef.value || loading.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return
  loading.value = true
  try {
    const payload = buildPayload()
    if (isEdit.value) {
      await assetStore.updateAsset(assetId.value, payload as any)
      ElMessage.success('保存成功')
    } else {
      await assetStore.createAsset(payload as any)
      ElMessage.success('创建成功')
    }
    router.push('/assets')
  } catch (error) {
    // Error handled by interceptor
  } finally {
    loading.value = false
  }
}

onMounted(async () => {
  try {
    await assetStore.fetchOptions()

    const tasks: Promise<unknown>[] = [loadTransitions()]
    if (canReadUsers.value) {
      tasks.push(loadUsers(''))
    }

    if (isEdit.value) {
      tasks.push((async () => {
        const response = await assetsApi.get(assetId.value)
        const data = response.data
        currentStatus.value = data.status || ''
        assignedUserName.value = data.assignedUserName || ''
        Object.assign(form, {
          name: data.name,
          asset_code: data.assetCode,
          serial_number: data.serialNumber,
          category_id: data.categoryId,
          supplier_id: data.supplierId,
          department_id: data.departmentId,
          assigned_to: data.assignedTo ?? undefined,
          status: data.status,
          purchase_date: toPlainDate(data.purchaseDate),
          purchase_price: data.purchasePrice,
          warranty_expire_date: toPlainDate(data.warrantyExpireDate),
          description: data.description,
          region: data.region || '',
          brand: data.brand || '',
          model: data.model || '',
          location: data.location || '',
          specs: data.specs || '',
          importance_level: data.importanceLevel || '',
          depreciation_years: data.depreciationYears,
          depreciation_method: data.depreciationMethod || '',
          salvage_rate: data.salvageRate
        })
      })())
    }

    await Promise.all(tasks)
  } catch (error) {
    // Toast handled by the request interceptor
    if (isEdit.value) {
      router.push('/assets')
    }
  } finally {
    mountedLoading.value = false
  }
})

onBeforeUnmount(() => {
  if (userSearchTimer) clearTimeout(userSearchTimer)
})
</script>

<style scoped>
.asset-form {
  max-width: 800px;
  margin: 0 auto;
}

.form-container {
  max-width: 600px;
}

.form-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary);
}

.form-hint--warning {
  color: var(--el-color-warning);
}

/* ── Responsive ── */
@media (max-width: 1024px) {
  .asset-form { padding: 14px; }
  .form-container { max-width: 100%; }
}
@media (max-width: 768px) {
  .asset-form { padding: 10px; }
  .form-container { padding: 0; }
  .el-form { }
  .el-form-item { margin-bottom: 16px; }
}
@media (max-width: 480px) {
  .asset-form { padding: 8px; }
  .el-form-item { margin-bottom: 14px; }
}

</style>
