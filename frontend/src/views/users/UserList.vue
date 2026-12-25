<template>
  <div class="user-list page-container">
    <el-card class="main-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <h3 class="page-title">用户管理</h3>
            <span class="item-count">共 {{ userStore.total }} 条</span>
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
            <el-button v-if="has('users:write')" type="primary" @click="showDialog('create')">
              <el-icon><Plus /></el-icon>
              新增用户
            </el-button>
          </div>
        </div>
      </template>

      <!-- Search -->
      <div class="search-bar">
        <el-input
          v-model="userStore.params.keyword"
          placeholder="搜索用户名/邮箱/姓名..."
          clearable
          class="search-input"
          @clear="search"
          @keyup.enter="search"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-button type="primary" @click="search">查询</el-button>
        <el-button @click="reset">重置</el-button>
      </div>

      <!-- Table -->
      <el-table :data="userStore.users" v-loading="userStore.loading" style="width: 100%" class="data-table">
        <template v-for="col in columns" :key="col.key">
          <el-table-column v-if="col.visible && col.key === 'username'" prop="username" label="用户名" width="120" />
          <el-table-column v-if="col.visible && col.key === 'email'" prop="email" label="邮箱" width="180" />
          <el-table-column v-if="col.visible && col.key === 'fullName'" prop="fullName" label="姓名" width="120">
            <template #default="{ row }">
              {{ row.fullName || '-' }}
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'isSuperuser'" prop="isSuperuser" label="角色" width="200">
            <template #default="{ row }">
              <div class="role-tags">
                <el-tag v-if="row.isSuperuser" type="danger" size="small">管理员</el-tag>
                <el-tag v-for="code in (row.roles || [])" :key="code" type="primary" size="small">
                  {{ roleLabelByCode(code) }}
                </el-tag>
                <el-tag v-if="!row.isSuperuser && !(row.roles && row.roles.length)" type="info" size="small">
                  普通用户
                </el-tag>
              </div>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'isActive'" prop="isActive" label="状态" width="80">
            <template #default="{ row }">
              <el-tag :type="row.isActive ? 'success' : 'info'">
                {{ row.isActive ? '启用' : '禁用' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column v-if="col.visible && col.key === 'createdAt'" prop="createdAt" label="创建时间" width="160">
            <template #default="{ row }">
              {{ dayjs(row.createdAt).format('YYYY-MM-DD HH:mm') }}
            </template>
          </el-table-column>
        </template>
        <el-table-column label="操作" min-width="200" fixed="right">
          <template #default="{ row }">
            <div v-if="has('users:write')" class="action-btn-group">
              <span
                class="action-link"
                role="button"
                tabindex="0"
                :aria-label="`编辑用户 ${row.username}`"
                @click="showDialog('edit', row)"
                @keydown.enter.prevent="showDialog('edit', row)"
              >
                <el-icon><Edit /></el-icon>
                <span>编辑</span>
              </span>
              <span
                class="action-link"
                :class="row.isActive ? 'action-link--warning' : 'action-link--success'"
                role="button"
                tabindex="0"
                :aria-label="`${row.isActive ? '禁用' : '启用'}用户 ${row.username}`"
                @click="handleToggleStatus(row)"
                @keydown.enter.prevent="handleToggleStatus(row)"
              >
                <el-icon><Switch /></el-icon>
                <span>{{ row.isActive ? '禁用' : '启用' }}</span>
              </span>
              <span
                class="action-link action-link--warning"
                role="button"
                tabindex="0"
                :aria-label="`重置 ${row.username} 的密码`"
                @click="handleResetPassword(row)"
                @keydown.enter.prevent="handleResetPassword(row)"
              >
                <el-icon><Key /></el-icon>
                <span>重置密码</span>
              </span>
              <span
                class="action-link action-link--danger"
                role="button"
                tabindex="0"
                :aria-label="`删除用户 ${row.username}`"
                @click="handleDelete(row.id)"
                @keydown.enter.prevent="handleDelete(row.id)"
              >
                <el-icon><Delete /></el-icon>
                <span>删除</span>
              </span>
            </div>
            <span v-else class="no-action">只读</span>
          </template>
        </el-table-column>
      </el-table>

      <div class="pagination-wrapper">
        <el-pagination
          v-model:current-page="userStore.params.page"
          v-model:page-size="userStore.params.page_size"
          :total="userStore.total"
          :page-sizes="[10, 20, 50, 100]"
          layout="total, sizes, prev, pager, next"
          @size-change="handleSizeChange"
          @current-change="handlePageChange"
        />
      </div>
    </el-card>

    <!-- User Dialog -->
    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="min(92vw, 560px)" class="custom-dialog">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item label="用户名" prop="username">
          <el-input id="user-username" name="username" v-model="form.username" placeholder="请输入用户名" :disabled="dialogMode === 'edit'" />
        </el-form-item>
        <el-form-item label="邮箱" prop="email">
          <el-input id="user-email" name="email" v-model="form.email" placeholder="请输入邮箱" />
        </el-form-item>
        <el-form-item label="姓名">
          <el-input id="user-fullname" name="full_name" v-model="form.full_name" placeholder="请输入姓名" />
        </el-form-item>
        <el-form-item v-if="dialogMode === 'create'" label="密码" prop="password">
          <el-input v-model="form.password" type="password" placeholder="请输入密码" show-password />
          <p class="password-policy-hint">{{ PASSWORD_POLICY_HINT }}</p>
        </el-form-item>
        <el-form-item label="管理员">
          <el-switch v-model="form.is_superuser" />
          <span class="field-hint">超级管理员拥有全部权限</span>
        </el-form-item>

        <!-- 角色分配（RBAC） -->
        <el-form-item label="角色">
          <el-select
            v-model="form.roleCodes"
            multiple
            collapse-tags-tooltip
            placeholder="请选择角色"
            style="width: 100%"
            :loading="rolesLoading"
          >
            <el-option v-for="role in roleOptions" :key="role.code" :label="roleLabel(role)" :value="role.code" />
          </el-select>
          <div v-if="!has('roles:read')" class="field-hint">没有角色查看权限（roles:read），仅可调整已有角色</div>
        </el-form-item>

        <!-- 每个角色的数据范围 -->
        <template v-if="form.roleCodes.length > 0">
          <el-divider content-position="left">角色数据范围</el-divider>
          <div class="role-scope-list">
            <div v-for="code in form.roleCodes" :key="code" class="role-scope-item">
              <template v-if="roleScopes[code]">
                <div class="role-scope-item__title">{{ roleLabelByCode(code) }}</div>
                <el-radio-group v-model="roleScopes[code].scopeType" size="small">
                  <el-radio-button label="global">全局</el-radio-button>
                  <el-radio-button label="department">指定部门</el-radio-button>
                </el-radio-group>
                <el-select
                  v-if="roleScopes[code].scopeType === 'department'"
                  v-model="roleScopes[code].scopeId"
                  placeholder="请选择部门"
                  filterable
                  clearable
                  style="width: 100%; margin-top: 6px"
                >
                  <el-option v-for="dept in flatDepartments" :key="dept.id" :label="dept.name" :value="dept.id" />
                </el-select>
              </template>
            </div>
          </div>
        </template>
      </el-form>
      <template #footer>
        <el-button :disabled="loading" @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="loading" :disabled="loading" @click="handleSubmit">确定</el-button>
      </template>
    </el-dialog>

    <!-- Password Dialog -->
    <el-dialog v-model="passwordDialogVisible" title="修改密码" width="min(92vw, 400px)" class="custom-dialog">
      <el-form>
        <el-form-item label="新密码">
          <el-input v-model="newPassword" type="password" placeholder="请输入新密码" show-password />
          <p class="password-policy-hint">{{ PASSWORD_POLICY_HINT }}</p>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="passwordSaving" @click="passwordDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="passwordSaving" :disabled="passwordSaving" @click="handleChangePassword">确定</el-button>
      </template>
    </el-dialog>

    <!-- Password Reset Dialog -->
    <el-dialog v-model="resetPasswordDialogVisible" title="重置密码" width="min(92vw, 420px)" class="custom-dialog">
      <div v-if="tempPassword" class="reset-password-result">
        <p class="reset-password-tip">临时密码（请复制保存）：</p>
        <el-input v-model="tempPassword" readonly click-to-select class="temp-password-input">
          <template #append>
            <el-button @click="copyTempPassword" :icon="CopyDocument">复制</el-button>
          </template>
        </el-input>
        <p class="reset-password-note">⚠️ 用户首次登录后必须修改密码</p>
      </div>
      <div v-else class="reset-password-loading">
        <el-icon class="is-loading"><Loading /></el-icon>
        <span>正在重置密码...</span>
      </div>
      <template #footer>
        <el-button @click="resetPasswordDialogVisible = false">关闭</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, watch } from 'vue'
import { useUserStore } from '@/stores/users'
import { useDepartmentStore } from '@/stores/departments'
import { usersApi } from '@/api/users'
import { rolesApi, ROLE_LABELS, type Role, type RoleAssignment, type ScopeType } from '@/api/roles'
import { usePermissions } from '@/composables/usePermissions'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import type { User } from '@/types'
import { useColumnSettings } from '@/composables/useColumnSettings'
import type { ColumnOption } from '@/composables/useColumnSettings'
import { CopyDocument, Loading } from '@element-plus/icons-vue'
import dayjs from 'dayjs'
import { PASSWORD_POLICY_HINT, validatePassword } from '@/utils/passwordPolicy'

const defaultColumns: ColumnOption[] = [
  { key: 'username', label: '用户名', visible: true },
  { key: 'email', label: '邮箱', visible: true },
  { key: 'fullName', label: '姓名', visible: true },
  { key: 'isSuperuser', label: '角色', visible: true },
  { key: 'isActive', label: '状态', visible: true },
  { key: 'createdAt', label: '创建时间', visible: true }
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
} = useColumnSettings('user-columns', defaultColumns)

const userStore = useUserStore()
const departmentStore = useDepartmentStore()
const { has } = usePermissions()
const formRef = ref<FormInstance>()
const loading = ref(false)
const passwordSaving = ref(false)
const resettingId = ref<number | null>(null)
const togglingId = ref<number | null>(null)
const deletingId = ref<number | null>(null)
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const currentId = ref<number | null>(null)
const passwordDialogVisible = ref(false)
const passwordUserId = ref<number | null>(null)
const resetPasswordDialogVisible = ref(false)
const tempPassword = ref('')
const resetPasswordUsername = ref('')
const newPassword = ref('')

// ── Roles / data scopes ──
const roles = ref<Role[]>([])
const rolesLoading = ref(false)
const rolesLoaded = ref(false)
const permissionLabels = ref<Record<string, string>>({})
const roleScopes = reactive<Record<string, { scopeType: ScopeType; scopeId: number | null }>>({})

const form = reactive({
  username: '',
  email: '',
  full_name: '',
  password: '',
  is_superuser: false,
  roleCodes: [] as string[]
})

// Role options = roles from GET /roles plus any role code already assigned to the user
// (so a manager without roles:read still sees existing assignments)
const roleOptions = computed<{ code: string; name?: string | null }[]>(() => {
  const list: { code: string; name?: string | null }[] = roles.value.map(r => ({ code: r.code, name: r.name }))
  for (const code of form.roleCodes) {
    if (!list.some(r => r.code === code)) list.push({ code, name: null })
  }
  return list
})

const flatDepartments = computed(() => {
  const result: any[] = []
  function flatten(depts: any[], level = 0) {
    for (const dept of depts) {
      result.push({ ...dept, level })
      if (dept.children?.length) flatten(dept.children, level + 1)
    }
  }
  flatten(departmentStore.tree.length ? departmentStore.tree : departmentStore.departments)
  return result
})

function roleLabel(role: { code: string; name?: string | null }) {
  return role.name || ROLE_LABELS[role.code] || role.code
}

function roleLabelByCode(code: string) {
  const role = roles.value.find(r => r.code === code)
  return role?.name || ROLE_LABELS[code] || code
}

function rolePermissionCodes(code: string): string[] {
  const role = roles.value.find(r => r.code === code)
  if (!role) return []
  return role.permissionCodes ?? role.permissions ?? []
}

// Labels come from GET /roles/permissions ({code: 中文说明}) — no hardcoded strings
function permissionLabel(code: string) {
  return permissionLabels.value[code] || code
}

// Keep a scope entry for every selected role
watch(() => form.roleCodes.slice(), (codes) => {
  for (const code of codes) {
    if (!roleScopes[code]) {
      roleScopes[code] = { scopeType: 'global', scopeId: null }
    }
  }
})

async function loadRoles() {
  if (rolesLoaded.value || rolesLoading.value) return
  if (!has('roles:read')) return
  rolesLoading.value = true
  try {
    roles.value = await rolesApi.list()
    rolesLoaded.value = true
  } catch {
    // Toast handled by the request interceptor — the dialog still works with the fallback labels
  } finally {
    rolesLoading.value = false
  }
  try {
    permissionLabels.value = await rolesApi.listPermissions()
  } catch {
    // Optional: labels fall back to raw permission codes
  }
}

async function loadDepartments() {
  if (departmentStore.tree.length || departmentStore.departments.length) return
  if (!has('departments:read')) return
  await departmentStore.fetchTree().catch(() => {})
}

function clearRoleScopes() {
  Object.keys(roleScopes).forEach(key => { delete roleScopes[key] })
}

function setRoleAssignments(assignments: Array<{ roleCode?: string; role_code?: string; scopeType?: ScopeType; scope_type?: ScopeType; scopeId?: number | null; scope_id?: number | null }>) {
  clearRoleScopes()
  form.roleCodes = []
  for (const item of assignments) {
    const code = item.roleCode || item.role_code
    if (!code) continue
    form.roleCodes.push(code)
    roleScopes[code] = {
      scopeType: (item.scopeType || item.scope_type || 'global') as ScopeType,
      scopeId: item.scopeId ?? item.scope_id ?? null
    }
  }
}

const rules: FormRules = {
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '请输入正确的邮箱格式', trigger: 'blur' }
  ],
  password: [
    { required: true, message: '请输入密码', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        const error = validatePassword(String(value || ''))
        if (error) callback(new Error(error))
        else callback()
      },
      trigger: 'blur'
    }
  ]
}

const dialogTitle = computed(() => dialogMode.value === 'create' ? '新增用户' : '编辑用户')

async function showDialog(mode: 'create' | 'edit', data?: User) {
  dialogMode.value = mode
  if (mode === 'create') {
    currentId.value = null
    clearRoleScopes()
    Object.assign(form, {
      username: '',
      email: '',
      full_name: '',
      password: '',
      is_superuser: false,
      roleCodes: []
    })
  } else {
    currentId.value = data!.id
    clearRoleScopes()
    Object.assign(form, {
      username: data!.username,
      email: data!.email,
      full_name: data!.fullName || '',
      password: '',
      is_superuser: data!.isSuperuser,
      roleCodes: []
    })
    // Seed from the user object, then refresh the authoritative assignments from the API
    setRoleAssignments((data!.roles || []).map(code => ({ roleCode: code })))
    if (has('users:write')) {
      rolesLoading.value = true
      rolesApi.getUserRoles(data!.id)
        .then(list => { if (list.length > 0) setRoleAssignments(list) })
        .catch(() => {})
        .finally(() => { rolesLoading.value = false })
    }
  }
  dialogVisible.value = true
  loadRoles()
  loadDepartments()
}

function showPasswordDialog(user: User) {
  passwordUserId.value = user.id
  newPassword.value = ''
  passwordDialogVisible.value = true
}

function buildAssignments(): RoleAssignment[] {
  return form.roleCodes.map(code => {
    const scope = roleScopes[code] || { scopeType: 'global' as ScopeType, scopeId: null }
    return {
      role_code: code,
      scope_type: scope.scopeType,
      scope_id: scope.scopeType === 'department' ? (scope.scopeId ?? null) : null
    }
  })
}

async function handleSubmit() {
  if (!formRef.value || loading.value) return

  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  // Validate department scopes before calling the API
  const assignments = buildAssignments()
  const missingScope = assignments.find(a => a.scope_type === 'department' && !a.scope_id)
  if (missingScope) {
    ElMessage.warning(`请为「${roleLabelByCode(missingScope.role_code)}」选择数据范围部门`)
    return
  }

  loading.value = true
  try {
    let userId = currentId.value
    if (dialogMode.value === 'create') {
      const created = await userStore.createUser({
        username: form.username,
        email: form.email,
        full_name: form.full_name,
        password: form.password,
        is_superuser: form.is_superuser
      })
      userId = created?.id ?? null
      ElMessage.success('创建成功')
    } else {
      await userStore.updateUser(currentId.value!, {
        email: form.email,
        full_name: form.full_name,
        is_superuser: form.is_superuser
      })
      userId = currentId.value
      ElMessage.success('保存成功')
    }

    // Role assignments are a separate endpoint: PUT /users/{id}/roles {assignments}
    if (userId !== null && has('users:write')) {
      await rolesApi.setUserRoles(userId, assignments)
      await userStore.fetchUsers()
    }
    dialogVisible.value = false
  } catch {
    // Toast handled by the request interceptor (409 conflicts show the server detail)
  } finally {
    loading.value = false
  }
}

async function handleChangePassword() {
  if (passwordSaving.value) return
  const error = validatePassword(newPassword.value)
  if (error) {
    ElMessage.error(error)
    return
  }
  passwordSaving.value = true
  try {
    // Admin can change password without old password
    await usersApi.changePassword(passwordUserId.value!, undefined, newPassword.value)
    ElMessage.success('密码修改成功')
    passwordDialogVisible.value = false
  } catch {
    // Toast handled by the request interceptor
  } finally {
    passwordSaving.value = false
  }
}

async function handleResetPassword(row: User) {
  if (resettingId.value !== null) return
  try {
    await ElMessageBox.confirm(
      `确定要重置用户「${row.username}」的密码吗？重置后将生成新的临时密码。`,
      '重置密码',
      { confirmButtonText: '确定重置', cancelButtonText: '取消', type: 'warning' }
    )
  } catch {
    return // user cancelled
  }
  resettingId.value = row.id
  try {
    resetPasswordUsername.value = row.username
    tempPassword.value = ''
    resetPasswordDialogVisible.value = true
    const res = await usersApi.resetPassword(row.id)
    // Response keys are camelCased by the interceptor: temp_password -> tempPassword
    tempPassword.value = res.data.tempPassword || ''
  } catch {
    resetPasswordDialogVisible.value = false
    // Toast handled by the request interceptor
  } finally {
    resettingId.value = null
  }
}

async function copyTempPassword() {
  try {
    await navigator.clipboard.writeText(tempPassword.value)
    ElMessage.success('临时密码已复制到剪贴板')
  } catch {
    ElMessage.error('复制失败，请手动选择文本复制')
  }
}

async function handleDelete(id: number) {
  if (deletingId.value !== null) return
  try {
    await ElMessageBox.confirm('确定要删除该用户吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  deletingId.value = id
  try {
    await userStore.deleteUser(id)
    ElMessage.success('删除成功')
  } catch {
    // Toast handled by the request interceptor (409 shows the server detail)
  } finally {
    deletingId.value = null
  }
}

async function handleToggleStatus(row: User) {
  if (togglingId.value !== null) return
  const action = row.isActive ? '禁用' : '启用'
  try {
    await ElMessageBox.confirm(`确定要${action}该用户吗？`, '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  togglingId.value = row.id
  try {
    await usersApi.toggleStatus(row.id)
    ElMessage.success(`${action}成功`)
    await userStore.fetchUsers()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    togglingId.value = null
  }
}

async function search() {
  userStore.params.page = 1
  await userStore.fetchUsers()
}

async function reset() {
  userStore.params.keyword = ''
  userStore.params.page = 1
  await userStore.fetchUsers()
}

async function handlePageChange(page: number) {
  userStore.params.page = page
  await userStore.fetchUsers()
}

async function handleSizeChange(size: number) {
  userStore.params.page_size = size
  userStore.params.page = 1
  await userStore.fetchUsers()
}

onMounted(() => {
  userStore.fetchUsers().catch(() => {})
  // Preload roles so the 角色 column can show labels instead of raw codes
  loadRoles()
})
</script>

<style scoped>
.password-policy-hint {
  margin: 4px 0 0;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary, #909399);
}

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
  .user-page { padding: 14px; }
}
/* ── Small Mobile ── */
@media (max-width: 480px) {
  .user-page { padding: 8px; }
  .card-header { flex-direction: column; align-items: flex-start; gap: 8px; }
  .search-bar { flex-wrap: wrap; gap: 8px; }
  .search-input { width: 100%; min-width: 0; }
  .pagination { justify-content: center; flex-wrap: wrap; gap: 8px; }
}

.reset-password-result { display: flex; flex-direction: column; gap: 12px; }
.reset-password-tip { font-size: 14px; color: var(--text-primary); margin: 0; }
.temp-password-input { font-family: 'SF Mono','Monaco',monospace; font-size: 18px; }
.reset-password-note { font-size: 12px; color: var(--text-secondary); margin: 0; }
.reset-password-loading { display: flex; align-items: center; justify-content: center; gap: 8px; padding: 20px 0; color: var(--text-secondary); }

</style>
