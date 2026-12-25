<template>
  <div class="roles-page">
    <el-card shadow="never">
      <template #header>
        <div class="card-header">
          <div>
            <div class="card-title">角色权限矩阵</div>
            <div class="card-subtitle">
              内置角色及其权限由系统统一定义；如需调整某位用户的权限，请在「用户管理」中为其分配角色。
            </div>
          </div>
        </div>
      </template>

      <el-skeleton v-if="loading" :rows="8" animated />

      <el-empty v-else-if="rows.length === 0" description="暂无权限数据" />

      <el-table
        v-else
        :data="rows"
        border
        size="small"
        class="matrix-table"
        :span-method="spanMethod"
        max-height="70vh"
      >
        <el-table-column prop="moduleLabel" label="模块" width="130" fixed="left" />
        <el-table-column prop="label" label="权限" min-width="200" fixed="left" />
        <el-table-column
          v-for="role in roles"
          :key="role.code"
          :label="role.name || role.code"
          :prop="`role_${role.code}`"
          width="120"
          align="center"
        >
          <template #default="{ row }">
            <el-icon v-if="row.granted[role.code]" class="granted" :title="`${role.name || role.code} 拥有该权限`">
              <CircleCheck />
            </el-icon>
            <span v-else class="not-granted">—</span>
          </template>
        </el-table-column>
      </el-table>

      <div v-if="!loading && roles.length > 0" class="role-notes">
        <div v-for="role in roles" :key="role.code" class="role-note">
          <span class="role-name">{{ role.name || role.code }}</span>
          <span class="role-desc">{{ role.description || '—' }}</span>
          <el-tag size="small" type="info">{{ role.permissions?.length || 0 }} 项权限</el-tag>
        </div>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { CircleCheck } from '@element-plus/icons-vue'
import { rolesApi, type Role } from '@/api/roles'

interface MatrixRow {
  key: string
  module: string
  moduleLabel: string
  label: string
  granted: Record<string, boolean>
}

const MODULE_LABELS: Record<string, string> = {
  assets: '资产',
  categories: '分类',
  suppliers: '供应商',
  departments: '部门',
  purchases: '采购',
  approvals: '审批',
  transfers: '调拨',
  maintenance: '维保',
  depreciation: '折旧',
  reports: '报表',
  audit: '审计',
  users: '用户',
  settings: '设置',
  roles: '角色',
  attachments: '附件',
  disposals: '报废处置',
  stocktakes: '盘点',
  notifications: '通知',
  ai: '智能助手'
}

const loading = ref(true)
const roles = ref<Role[]>([])
const rows = ref<MatrixRow[]>([])

function moduleOf(code: string): string {
  const index = code.indexOf(':')
  return index > 0 ? code.slice(0, index) : code
}

/** Number of rows each module occupies (used to merge the first column) */
const moduleSpans = ref<Record<string, number>>({})

async function load() {
  loading.value = true
  try {
    const [roleList, permissionLabels] = await Promise.all([
      rolesApi.list(),
      rolesApi.listPermissions()
    ])

    roles.value = roleList

    const rolePermissions = new Map<string, Set<string>>()
    for (const role of roleList) {
      const codes = role.permissions ?? role.permissionCodes ?? []
      rolePermissions.set(role.code, new Set(codes))
    }

    const sortedCodes = Object.keys(permissionLabels).sort((a, b) => {
      const ma = moduleOf(a)
      const mb = moduleOf(b)
      return ma === mb ? a.localeCompare(b) : ma.localeCompare(mb)
    })

    const spans: Record<string, number> = {}
    rows.value = sortedCodes.map(code => {
      const module = moduleOf(code)
      spans[module] = (spans[module] || 0) + 1
      const granted: Record<string, boolean> = {}
      for (const role of roleList) {
        granted[role.code] = rolePermissions.get(role.code)?.has(code) === true
      }
      return {
        key: code,
        module,
        moduleLabel: MODULE_LABELS[module] || module,
        label: permissionLabels[code] || code,
        granted
      }
    })
    moduleSpans.value = spans
  } catch {
    ElMessage.error('加载角色权限失败')
  } finally {
    loading.value = false
  }
}

function spanMethod({ row, column, rowIndex }: { row: MatrixRow; column: any; rowIndex: number }) {
  if (column.property !== 'moduleLabel') return
  // Only the first row of a module keeps the cell
  const firstIndexOfModule = rows.value.findIndex(item => item.module === row.module)
  if (rowIndex === firstIndexOfModule) {
    return { rowspan: moduleSpans.value[row.module] || 1, colspan: 1 }
  }
  return { rowspan: 0, colspan: 0 }
}

onMounted(() => {
  load()
})
</script>

<style scoped>
.roles-page {
  max-width: 1400px;
}

.card-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.card-subtitle {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}

.matrix-table {
  width: 100%;
}

.granted {
  color: var(--el-color-success);
  font-size: 16px;
}

.not-granted {
  color: var(--text-muted);
}

.role-notes {
  margin-top: 16px;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
  gap: 8px;
}

.role-note {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card-bg);
  font-size: 12px;
}

.role-name {
  font-weight: 600;
  color: var(--text-primary);
  white-space: nowrap;
}

.role-desc {
  flex: 1;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
