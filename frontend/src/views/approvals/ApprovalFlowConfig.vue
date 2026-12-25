<template>
  <div class="flow-config-page page-container">
    <el-card class="main-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <h3 class="page-title">审批流程配置</h3>
            <span class="item-count">共 {{ total }} 条</span>
          </div>
          <el-button type="primary" @click="openCreateDialog">
            <el-icon><Plus /></el-icon>
            新建流程
          </el-button>
        </div>
      </template>

      <el-alert
        v-if="loadError"
        class="load-error"
        type="error"
        :title="loadError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="fetchFlows">重新加载</el-button>
        </template>
      </el-alert>

      <div v-loading="loading">
        <el-table :data="flows" stripe class="flow-table">
          <el-table-column prop="name" label="流程名称" min-width="160" />
          <el-table-column prop="flowCode" label="流程编号" min-width="160" show-overflow-tooltip />
          <el-table-column prop="applicableTo" label="适用对象" width="140">
            <template #default="{ row }">
              {{ applicableToLabel(row.applicableTo) }}
            </template>
          </el-table-column>
          <el-table-column prop="isActive" label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="row.isActive ? 'success' : 'info'" size="small">
                {{ row.isActive ? '启用' : '禁用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="步骤数" width="90">
            <template #default="{ row }">
              {{ row.steps?.length || 0 }} 步
            </template>
          </el-table-column>
          <el-table-column label="操作" min-width="120" fixed="right">
            <template #default="{ row }">
              <div class="action-btn-group">
                <span
                  class="action-link"
                  role="button"
                  tabindex="0"
                  @click="openEditDialog(row)"
                  @keydown.enter.prevent="openEditDialog(row)"
                  @keydown.space.prevent="openEditDialog(row)"
                >
                  <el-icon><Edit /></el-icon>
                  <span>编辑</span>
                </span>
                <span
                  class="action-link action-link--danger"
                  role="button"
                  tabindex="0"
                  :aria-label="`删除流程 ${row.name}`"
                  @click="handleDelete(row)"
                  @keydown.enter.prevent="handleDelete(row)"
                  @keydown.space.prevent="handleDelete(row)"
                >
                  <el-icon><Delete /></el-icon>
                  <span>删除</span>
                </span>
              </div>
            </template>
          </el-table-column>
        </el-table>
      </div>

      <div class="pagination-wrapper">
        <el-pagination
          v-model:current-page="page"
          v-model:page-size="pageSize"
          :total="total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="onSizeChange"
        />
      </div>
    </el-card>

    <!-- Create / Edit Dialog -->
    <el-dialog
      v-model="dialogVisible"
      :title="isEdit ? '编辑流程' : '新建流程'"
      width="min(92vw, 600px)"
      @close="resetForm"
    >
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item label="流程名称" prop="name">
          <el-input v-model="form.name" placeholder="如：采购申请审批流程" />
        </el-form-item>
        <el-form-item label="流程编号" prop="flowCode">
          <el-input v-model="form.flowCode" placeholder="如：PR_FLOW_001" :disabled="isEdit" />
        </el-form-item>
        <el-form-item label="适用对象" prop="applicableTo">
          <el-select v-model="form.applicableTo" placeholder="选择适用业务类型" style="width: 100%">
            <el-option label="采购申请" value="purchase_request" />
          </el-select>
        </el-form-item>
        <el-form-item label="启用状态" prop="isActive">
          <el-switch v-model="form.isActive" />
        </el-form-item>

        <!-- Steps -->
        <el-form-item label="审批步骤" prop="steps">
          <div class="steps-editor">
            <div
              v-for="(step, index) in form.steps"
              :key="index"
              class="step-row"
            >
              <span class="step-num">{{ index + 1 }}</span>
              <el-input
                v-model="step.name"
                placeholder="步骤名称"
                style="flex: 1"
              />
              <el-input
                v-model="step.role"
                placeholder="审批角色"
                style="flex: 1"
              />
              <el-button
                type="danger"
                :icon="Delete"
                circle
                size="small"
                @click="removeStep(index)"
                :disabled="form.steps.length <= 1"
              />
            </div>
            <el-button type="default" @click="addStep" style="margin-top: 8px">
              <el-icon><Plus /></el-icon>
              添加步骤
            </el-button>
          </div>
        </el-form-item>
      </el-form>

      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="submitting" @click="handleSubmit">
          {{ isEdit ? '保存' : '创建' }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { flowsApi, type ApprovalFlow, type ApprovalFlowForm, type ApprovalStep } from '@/api/purchases'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus, Delete } from '@element-plus/icons-vue'

const loading = ref(false)
const loadError = ref('')
/** 后端 /approval-flows 不分页，一次取全量；分页在前端做 */
const allFlows = ref<ApprovalFlow[]>([])
const total = ref(0)
const page = ref(1)
const pageSize = ref(20)
const dialogVisible = ref(false)
const submitting = ref(false)
const isEdit = ref(false)
const editingId = ref<number | null>(null)
const formRef = ref()

const flows = computed(() => {
  const start = (page.value - 1) * pageSize.value
  return allFlows.value.slice(start, start + pageSize.value)
})

function onSizeChange() {
  page.value = 1
}

const form = reactive<ApprovalFlowForm>({
  name: '',
  flowCode: '',
  applicableTo: 'purchase_request',
  steps: [{ step: 1, name: '', role: '' }],
  isActive: true,
})

const rules = {
  name: [{ required: true, message: '请输入流程名称', trigger: 'blur' }],
  flowCode: [{ required: true, message: '请输入流程编号', trigger: 'blur' }],
  applicableTo: [{ required: true, message: '请选择适用对象', trigger: 'change' }],
}

function applicableToLabel(val: string) {
  const map: Record<string, string> = {
    purchase_request: '采购申请',
  }
  return map[val] || val
}

function addStep() {
  form.steps.push({ step: form.steps.length + 1, name: '', role: '' })
}

function removeStep(index: number) {
  form.steps.splice(index, 1)
  // Re-number
  form.steps.forEach((s, i) => { s.step = i + 1 })
}

async function fetchFlows() {
  if (loading.value) return
  loading.value = true
  loadError.value = ''
  try {
    const res = await flowsApi.list()
    const data: any = res.data
    allFlows.value = data?.items || []
    total.value = data?.total ?? allFlows.value.length
    // 删除后当前页可能已空：回退到最后一页
    const maxPage = Math.max(1, Math.ceil(total.value / pageSize.value))
    if (page.value > maxPage) page.value = maxPage
  } catch {
    // Error toast handled by the request interceptor
    allFlows.value = []
    total.value = 0
    loadError.value = '流程列表加载失败，请稍后重试'
  } finally {
    loading.value = false
  }
}

function openCreateDialog() {
  isEdit.value = false
  editingId.value = null
  resetForm()
  dialogVisible.value = true
}

function openEditDialog(row: ApprovalFlow) {
  isEdit.value = true
  editingId.value = row.id
  form.name = row.name
  form.flowCode = row.flowCode
  form.applicableTo = row.applicableTo
  form.isActive = row.isActive
  form.steps = (row.steps && row.steps.length > 0)
    ? row.steps.map((s: any, i: number) => ({ step: i + 1, name: s.name || '', role: s.role || '' }))
    : [{ step: 1, name: '', role: '' }]
  dialogVisible.value = true
}

function resetForm() {
  form.name = ''
  form.flowCode = ''
  form.applicableTo = 'purchase_request'
  form.steps = [{ step: 1, name: '', role: '' }]
  form.isActive = true
  formRef.value?.resetFields()
}

async function handleSubmit() {
  if (submitting.value) return
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return

  // Filter out empty steps
  const steps = form.steps.filter(s => s.name.trim() || s.role.trim())
  if (steps.length === 0) {
    ElMessage.warning('请至少填写一个有效的审批步骤')
    return
  }

  submitting.value = true
  try {
    const payload = {
      ...form,
      steps: steps.map((s, i) => ({ ...s, step: i + 1 })),
    }
    if (isEdit.value && editingId.value) {
      await flowsApi.update(editingId.value, payload)
      ElMessage.success('保存成功')
    } else {
      await flowsApi.create(payload)
      ElMessage.success('创建成功')
    }
    dialogVisible.value = false
    await fetchFlows()
  } catch (e) {
    // Error toast handled by the request interceptor
  } finally {
    submitting.value = false
  }
}

async function handleDelete(row: ApprovalFlow) {
  try {
    await ElMessageBox.confirm(`确定删除流程「${row.name}」？`, '提示', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return // user cancelled
  }
  try {
    await flowsApi.delete(row.id)
    ElMessage.success('删除成功')
    await fetchFlows()
  } catch {
    // Error toast handled by the request interceptor
  }
}

onMounted(() => {
  fetchFlows()
})
</script>

<style scoped>
.flow-config-page {
  max-width: 1200px;
  margin: 0 auto;
}

.main-card {
  border-radius: var(--radius-lg) !important;
  overflow: hidden;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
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

.flow-table {
  border-radius: var(--radius-md);
}

.steps-editor {
  width: 100%;
}

.step-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}

.step-num {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--primary);
  color: #fff;
  font-size: 12px;
  font-weight: 600;
  flex-shrink: 0;
}

.pagination-wrapper {
  margin-top: 16px;
  display: flex;
  justify-content: flex-end;
}

/* ── Responsive ── */
@media (max-width: 1024px) {
  .flow-config-page { padding: 14px; }
}
@media (max-width: 768px) {
  .flow-config-page { padding: 10px; }
  .card-header { flex-direction: column; align-items: flex-start; gap: 10px; }
  .header-left { flex-direction: column; align-items: flex-start; gap: 4px; }
  .flow-list { }
  .flow-item { padding: 14px 12px; }
  .flow-item__meta { flex-wrap: wrap; gap: 6px; }
  .pagination-wrapper { justify-content: center; }
  .steps-editor .step-row { flex-wrap: wrap; gap: 8px; }
  .steps-editor .step-row .el-input { min-width: 0; }
}
@media (max-width: 480px) {
  .flow-config-page { padding: 8px; }
  .pagination-wrapper { justify-content: center; flex-wrap: wrap; gap: 8px; }
  .steps-editor .step-row { flex-direction: column; }
  .steps-editor .step-row .step-num { display: none; }
}

</style>
