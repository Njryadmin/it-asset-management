<template>
  <div class="category-list page-container">
    <el-card class="main-card">
      <template #header>
        <div class="card-header">
          <div class="header-left">
            <h3 class="page-title">分类管理</h3>
            <span class="item-count">共 {{ categoryStore.categories.length }} 个分类</span>
          </div>
          <div class="header-actions">
            <el-dropdown trigger="click" :disabled="exporting" @command="handleExport">
              <el-button :loading="exporting">
                <el-icon><Download /></el-icon>
                导出
              </el-button>
              <template #dropdown>
                <el-dropdown-menu>
                  <el-dropdown-item command="all">导出全部</el-dropdown-item>
                </el-dropdown-menu>
              </template>
            </el-dropdown>
            <el-button v-if="has('categories:write')" @click="showImportDialog = true">
              <el-icon><Upload /></el-icon>
              导入
            </el-button>
            <el-button v-if="has('categories:write')" type="primary" @click="showDialog('create')">
              <el-icon><Plus /></el-icon>
              新增分类
            </el-button>
          </div>
        </div>
      </template>

      <!-- Search -->
      <div class="search-bar">
        <el-input
          v-model="searchKeyword"
          placeholder="搜索分类名称..."
          clearable
          class="search-input"
          @clear="handleSearch"
          @keyup.enter="handleSearch"
        >
          <template #prefix>
            <el-icon><Search /></el-icon>
          </template>
        </el-input>
        <el-button type="primary" @click="handleSearch">查询</el-button>
        <el-button @click="handleReset">重置</el-button>
      </div>

      <el-alert
        v-if="loadError"
        class="load-error"
        type="error"
        :title="loadError"
        :closable="false"
        show-icon
      >
        <template #default>
          <el-button type="primary" link @click="reload">重新加载</el-button>
        </template>
      </el-alert>

      <!-- Category Tree -->
      <div class="tree-container">
        <el-tree
          v-if="filteredCategories.length > 0"
          ref="treeRef"
          :data="filteredCategories"
          :props="{ label: 'name', children: 'children' }"
          default-expand-all
          node-key="id"
          class="category-tree"
          :expand-on-click-node="false"
          highlight-current
        >
          <template #default="{ node, data }">
            <div class="tree-node-wrapper">
              <div class="node-content">
                <div class="node-icon" :style="{ background: getCategoryColor(data.id) }">
                  <el-icon><Folder /></el-icon>
                </div>
                <div class="node-info">
                  <span class="node-name">{{ data.name }}</span>
                  <span class="node-meta" v-if="data.code">{{ data.code }}</span>
                </div>
              </div>
              <div v-if="has('categories:write')" class="node-actions">
                <span
                  class="action-link"
                  role="button"
                  tabindex="0"
                  @click="showDialog('create', data)"
                  @keydown.enter.prevent="showDialog('create', data)"
                  @keydown.space.prevent="showDialog('create', data)"
                >
                  <el-icon><Plus /></el-icon>
                  <span>添加子分类</span>
                </span>
                <span
                  class="action-link"
                  role="button"
                  tabindex="0"
                  @click="showDialog('edit', data)"
                  @keydown.enter.prevent="showDialog('edit', data)"
                  @keydown.space.prevent="showDialog('edit', data)"
                >
                  <el-icon><Edit /></el-icon>
                  <span>编辑</span>
                </span>
                <span
                  class="action-link action-link--danger"
                  role="button"
                  tabindex="0"
                  :aria-label="`删除分类 ${data.name}`"
                  @click="handleDelete(data.id)"
                  @keydown.enter.prevent="handleDelete(data.id)"
                  @keydown.space.prevent="handleDelete(data.id)"
                >
                  <el-icon><Delete /></el-icon>
                  <span>删除</span>
                </span>
              </div>
            </div>
          </template>
        </el-tree>

        <!-- Empty State -->
        <el-empty v-else-if="searchKeyword" description="未找到匹配的分类" />
        <el-empty v-else description="暂无分类数据" />
      </div>
    </el-card>

    <!-- Dialog -->
    <el-dialog v-model="dialogVisible" :title="dialogTitle" width="min(92vw, 500px)" class="custom-dialog">
      <el-form ref="formRef" :model="form" :rules="rules" label-width="100px">
        <el-form-item label="分类名称" prop="name">
          <el-input v-model="form.name" placeholder="请输入分类名称" />
        </el-form-item>
        <el-form-item label="分类编码" prop="code">
          <el-input v-model="form.code" placeholder="请输入分类编码（可选）" />
        </el-form-item>
        <el-form-item label="上级分类" v-if="form.parent_id && parentName">
          <el-tag type="info">{{ parentName }}</el-tag>
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="form.description" type="textarea" :rows="3" placeholder="请输入描述（可选）" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="loading" @click="handleSubmit">确定</el-button>
      </template>
    </el-dialog>

    <!-- Import Dialog -->
    <el-dialog v-model="showImportDialog" title="导入分类" width="min(92vw, 500px)" class="custom-dialog">
      <el-upload
        ref="uploadRef"
        class="upload-demo"
        drag
        :action="importUrl"
        :headers="uploadHeaders"
        :before-upload="beforeUpload"
        :on-success="handleImportSuccess"
        :on-error="handleImportError"
        :accept="CSV_ACCEPT"
        :disabled="importing"
        :limit="1"
        :auto-upload="false"
      >
        <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
        <div class="el-upload__text">拖拽CSV文件到此处 或 <em>点击上传</em></div>
        <template #tip>
          <div class="el-upload__tip">只能上传 CSV 文件（最大 {{ formatByteSize(IMPORT_MAX_SIZE) }}），请先下载模板</div>
          <el-button size="small" type="primary" @click="downloadTemplate">下载模板</el-button>
        </template>
      </el-upload>
      <template #footer>
        <el-button @click="showImportDialog = false">取消</el-button>
        <el-button type="primary" :loading="importing" @click="submitImport">确定导入</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { useCategoryStore } from '@/stores/categories'
import { categoriesApi } from '@/api/categories'
import { useAuthStore } from '@/stores/auth'
import { usePermissions } from '@/composables/usePermissions'
import { IMPORT_MAX_SIZE, formatByteSize, validateUploadFile } from '@/utils/upload'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import type { Category } from '@/types'
import dayjs from 'dayjs'

const categoryStore = useCategoryStore()
const authStore = useAuthStore()
const { has } = usePermissions()
const formRef = ref<FormInstance>()
const treeRef = ref()
const loading = ref(false)
const exporting = ref(false)
const importing = ref(false)
const loadError = ref('')
const dialogVisible = ref(false)
const dialogMode = ref<'create' | 'edit'>('create')
const currentId = ref<number | null>(null)
const searchKeyword = ref('')
const CSV_ACCEPT = '.csv'
const importUrl = '/api/v1/categories/import'
const uploadRef = ref()
const showImportDialog = ref(false)

// Headers for el-upload (which does not use the axios instance)
const uploadHeaders = computed(() => ({ Authorization: `Bearer ${authStore.token || ''}` }))

const form = reactive({
  name: '',
  code: '',
  parent_id: undefined as number | undefined,
  description: ''
})

const rules: FormRules = {
  name: [{ required: true, message: '请输入分类名称', trigger: 'blur' }]
}

const dialogTitle = computed(() => dialogMode.value === 'create' ? '新增分类' : '编辑分类')

const filteredCategories = computed(() => {
  if (!searchKeyword.value) return categoryStore.categories
  
  function filterTree(cats: Category[]): Category[] {
    return cats.reduce((acc: Category[], cat) => {
      const nameMatch = cat.name.toLowerCase().includes(searchKeyword.value.toLowerCase())
      const codeMatch = cat.code?.toLowerCase().includes(searchKeyword.value.toLowerCase())
      
      let children = cat.children ? filterTree(cat.children) : []
      
      if (nameMatch || codeMatch || children.length > 0) {
        acc.push({ ...cat, children })
      }
      return acc
    }, [])
  }
  
  return filterTree(categoryStore.categories)
})

const parentName = computed(() => {
  if (!form.parent_id) return ''
  function findName(cats: Category[], id: number): string {
    for (const cat of cats) {
      if (cat.id === id) return cat.name
      if (cat.children?.length) {
        const found = findName(cat.children, id)
        if (found) return found
      }
    }
    return ''
  }
  return findName(categoryStore.categories, form.parent_id)
})

// Generate consistent color for category based on id
function getCategoryColor(id: number): string {
  const colors = [
    '#1AAD19', '#07C160', '#33B520', '#409EFF', '#67C23A',
    '#E6A23C', '#F56C6C', '#A371F7', '#909399', '#2EB872'
  ]
  return colors[id % colors.length]
}

function showDialog(mode: 'create' | 'edit', data?: Category) {
  dialogMode.value = mode
  if (mode === 'create') {
    currentId.value = null
    Object.assign(form, {
      name: '',
      code: '',
      parent_id: data?.id ?? undefined,
      description: ''
    })
  } else {
    currentId.value = data!.id
    Object.assign(form, {
      name: data!.name,
      code: data!.code || '',
      parent_id: data!.parentId ?? undefined,
      description: data!.description || ''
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
      await categoryStore.create(form as any)
      ElMessage.success('创建成功')
    } else {
      await categoryStore.update(currentId.value!, form as any)
      ElMessage.success('保存成功')
    }
    dialogVisible.value = false
  } catch (error) {
    // Error handled by interceptor
  } finally {
    loading.value = false
  }
}

async function handleDelete(id: number) {
  try {
    await ElMessageBox.confirm('确定要删除该分类吗？', '提示', {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      type: 'warning'
    })
  } catch {
    return // user cancelled
  }
  try {
    await categoryStore.remove(id)
    ElMessage.success('删除成功')
  } catch (error) {
    // Error handled by interceptor (e.g. 409 分类下仍有资产/子分类)
  }
}

async function handleExport(command: string) {
  if (exporting.value) return
  exporting.value = true
  try {
    await categoriesApi.exportFile(`categories_${dayjs().format('YYYYMMDD_HHmmss')}.csv`)
    ElMessage.success('导出成功')
  } catch (error) {
    // Error handled by interceptor
  } finally {
    exporting.value = false
  }
}

function beforeUpload(file: File) {
  const error = validateUploadFile(file, [CSV_ACCEPT], IMPORT_MAX_SIZE, 'CSV')
  if (error) {
    ElMessage.error(error)
    return false
  }
  importing.value = true
  return true
}

function handleImportSuccess(response: any) {
  importing.value = false
  const imported = response?.imported ?? response?.data?.imported
  if (imported === undefined) return
  ElMessage.success(`导入完成：成功${imported}条，跳过${response?.skipped ?? response?.data?.skipped ?? 0}条`)
  showImportDialog.value = false
  reload()
}

function handleImportError(error: any) {
  importing.value = false
  // Error toast handled by the request interceptor for axios calls; el-upload bypasses it
  let detail = ''
  try {
    detail = JSON.parse(error?.message || '{}')?.detail || ''
  } catch {
    detail = ''
  }
  ElMessage.error(detail || '导入失败')
}

function submitImport() {
  if (importing.value) return
  uploadRef.value?.submit()
}

function downloadTemplate() {
  const template = '\ufeff分类名称,编码,上级分类名称,描述\n'
  const example = '电脑设备,,,办公用电脑设备\n台式机,DESKTOP,电脑设备,台式机分类\n笔记本,NOTEBOOK,电脑设备,笔记本分类'
  const blob = new Blob([template + example], { type: 'text/csv;charset=utf-8' })
  const url = window.URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = 'category_template.csv'
  document.body.appendChild(a)
  a.click()
  document.body.removeChild(a)
  window.URL.revokeObjectURL(url)
}

function handleSearch() {
  // filteredCategories is computed, no explicit fetch needed
}

function handleReset() {
  searchKeyword.value = ''
}

async function reload() {
  loadError.value = ''
  try {
    await categoryStore.fetchTree()
  } catch (error) {
    loadError.value = '分类数据加载失败，请稍后重试'
  }
}

onMounted(() => {
  reload()
})
</script>

<style scoped>
.category-list {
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

.tree-container {
  min-height: 300px;
}

.category-tree {
  padding: 4px 0;
  background: transparent;
}

.category-tree :deep(.el-tree-node) {
  padding: 2px 0;
}

.category-tree :deep(.el-tree-node__content) {
  height: auto !important;
  padding: 0 12px;
  align-items: stretch;
  border-radius: var(--radius-md);
  margin: 2px 0;
  transition: background-color var(--transition-fast);
}

.category-tree :deep(.el-tree-node__content:hover) {
  background-color: var(--bg-page) !important;
}

.category-tree :deep(.el-tree-node.is-current > .el-tree-node__content) {
  background-color: var(--sidebar-bg-active) !important;
}

.category-tree :deep(.el-tree-node__expand-icon) {
  padding: 20px 8px;
  font-size: 14px;
  color: var(--text-secondary);
}

.category-tree :deep(.el-tree-node__expand-icon.is-leaf) {
  color: transparent;
}

.tree-node-wrapper {
  display: flex;
  justify-content: space-between;
  align-items: center;
  width: 100%;
  padding: 12px 8px;
  box-sizing: border-box;
  min-height: 56px;
}

.node-content {
  display: flex;
  align-items: center;
  gap: 12px;
  flex: 1;
  min-width: 0;
}

.node-icon {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 16px;
  flex-shrink: 0;
}

.node-info {
  display: flex;
  flex-direction: column;
  gap: 2px;
  min-width: 0;
}

.node-name {
  font-weight: 500;
  color: var(--text-primary);
  font-size: 14px;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.node-meta {
  font-size: 12px;
  color: var(--text-secondary);
}

.node-actions {
  display: flex;
  gap: 4px;
  flex-shrink: 0;
  padding-left: 12px;
}

.custom-dialog :deep(.el-dialog) {
  border-radius: var(--radius-lg) !important;
}

.upload-demo {
  text-align: center;
}

/* ── Responsive: 768px ── */
@media (max-width: 768px) {
  .card-header {
    padding: 10px 12px;
  }

  .header-actions {
    gap: 6px;
  }

  .search-bar {
    margin-bottom: 12px;
  }

  .search-input {
    min-width: 0;
    max-width: 100%;
    flex: 1;
  }

  .tree-node-wrapper {
    padding: 10px 4px;
    flex-wrap: wrap;
    gap: 8px;
  }

  .node-content {
    flex: 1 1 calc(100% - 120px);
  }

  .node-actions {
    flex-wrap: wrap;
    gap: 2px;
    padding-left: 0;
  }

  .action-link {
    font-size: 12px;
    padding: 3px 6px;
  }

  .action-link .el-icon {
    font-size: 12px;
  }

  .action-link span {
    display: inline;
  }
}

/* ── Responsive: 480px ── */
@media (max-width: 480px) {
  .card-header {
    flex-direction: column;
    align-items: flex-start;
  }

  .header-actions {
    width: 100%;
    justify-content: flex-start;
  }

  .search-bar {
    flex-wrap: wrap;
  }

  .search-input {
    width: 100%;
    max-width: 100%;
  }

  .tree-node-wrapper {
    flex-direction: column;
    align-items: flex-start;
    gap: 8px;
  }

  .node-actions {
    width: 100%;
    padding-left: 48px;
    justify-content: flex-start;
  }

  .action-link span {
    display: inline;
  }
}

/* ── Tablet ── */
@media (max-width: 1024px) {
  .category-page { padding: 14px; }
}

</style>
