<template>
  <el-dialog
    v-model="visible"
    :show-close="false"
    :close-on-click-modal="true"
    append-to-body
    align-center
    width="min(92vw, 640px)"
    class="global-search-dialog"
    @opened="onDialogOpened"
    @closed="onDialogClosed"
  >
    <div class="gs" @keydown="onKeydown">
      <div class="gs__search">
        <el-input
          ref="inputRef"
          v-model="query"
          size="large"
          clearable
          :prefix-icon="Search"
          placeholder="搜索资产、采购申请、供应商、部门、用户（至少 2 个字符）"
          aria-label="全局搜索关键词"
        />
      </div>

      <div ref="resultsRef" class="gs__results">
        <!-- 关键词不足 -->
        <div v-if="term.length < 2" class="gs__hint">
          <el-icon><Search /></el-icon>
          <span>输入至少 2 个字符开始搜索</span>
        </div>

        <!-- 加载中 -->
        <div v-else-if="loading" class="gs__skeleton">
          <el-skeleton :rows="3" animated />
        </div>

        <!-- 失败 -->
        <div v-else-if="error" class="gs__state">
          <span class="gs__state-text">搜索失败，请稍后重试</span>
          <el-button type="primary" link :loading="loading" @click="retrySearch">重试</el-button>
        </div>

        <!-- 无结果 -->
        <el-empty
          v-else-if="searched && flatCount === 0"
          description="未找到匹配结果"
          :image-size="60"
        />

        <!-- 分组结果 -->
        <template v-else-if="searched">
          <div v-for="group in renderedGroups" :key="group.type" class="gs__group">
            <div class="gs__group-title">{{ group.label }}</div>
            <div
              v-for="entry in group.items"
              :key="entry.key"
              :data-idx="entry.flatIndex"
              class="gs__item"
              :class="{ 'gs__item--active': entry.flatIndex === activeIndex }"
              role="option"
              :aria-selected="entry.flatIndex === activeIndex"
              @mouseenter="activeIndex = entry.flatIndex"
              @click="go(entry)"
            >
              <div class="gs__item-main">
                <div class="gs__item-title">{{ entry.title }}</div>
                <div v-if="entry.subtitle" class="gs__item-sub">{{ entry.subtitle }}</div>
              </div>
              <el-icon class="gs__item-arrow"><ArrowRight /></el-icon>
            </div>
          </div>
        </template>
      </div>

      <div class="gs__footer">
        <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
        <span><kbd>Enter</kbd> 打开</span>
        <span><kbd>Esc</kbd> 关闭</span>
      </div>
    </div>
  </el-dialog>
</template>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { ArrowRight, Search } from '@element-plus/icons-vue'
import {
  searchApi,
  SEARCH_GROUP_LABELS,
  type SearchGroup
} from '@/api/search'

const visible = defineModel<boolean>('visible', { default: false })

const router = useRouter()

const inputRef = ref<{ focus: () => void } | null>(null)
const resultsRef = ref<HTMLElement | null>(null)

const query = ref('')
const groups = ref<SearchGroup[]>([])
const loading = ref(false)
const searched = ref(false)
const error = ref(false)
const activeIndex = ref(-1)

const term = computed(() => query.value.trim())

const PURCHASE_STATUS_LABELS: Record<string, string> = {
  draft: '草稿',
  pending: '待审批',
  approved: '已批准',
  rejected: '已拒绝',
  purchased: '已采购'
}

interface SearchEntry {
  key: string
  groupType: string
  title: string
  subtitle: string
  route: string
}

function describeEntry(groupType: string, item: any): Omit<SearchEntry, 'key' | 'groupType'> {
  switch (groupType) {
    case 'assets':
      return {
        title: item?.name || item?.assetCode || '未命名资产',
        subtitle: item?.assetCode || '',
        route: `/assets/${item?.id}`
      }
    case 'purchases':
      return {
        title: item?.title || `采购申请 #${item?.id}`,
        subtitle: PURCHASE_STATUS_LABELS[item?.status] || item?.status || '',
        route: '/purchases'
      }
    case 'suppliers':
      return {
        title: item?.name || '未命名供应商',
        subtitle: '供应商',
        route: '/suppliers'
      }
    case 'departments':
      return {
        title: item?.name || '未命名部门',
        subtitle: '部门',
        route: '/departments'
      }
    case 'users':
      return {
        title: item?.fullName || item?.username || '未命名用户',
        subtitle: item?.username || '',
        route: '/users'
      }
    default:
      return {
        title: item?.name || item?.title || `#${item?.id}`,
        subtitle: '',
        route: '/dashboard'
      }
  }
}

const renderedGroups = computed(() => {
  const result: Array<{
    type: string
    label: string
    items: Array<SearchEntry & { flatIndex: number }>
  }> = []
  let index = 0
  for (const group of groups.value || []) {
    const type = String(group?.type || '')
    const items = (group?.items || []).map((raw) => {
      const item = raw as any
      return {
        ...describeEntry(type, item),
        key: `${type}-${item?.id}`,
        groupType: type,
        flatIndex: index++
      }
    })
    if (items.length > 0) {
      result.push({ type, label: SEARCH_GROUP_LABELS[type] || type, items })
    }
  }
  return result
})

const flatEntries = computed<SearchEntry[]>(() =>
  renderedGroups.value.flatMap(group => group.items)
)

const flatCount = computed(() => flatEntries.value.length)

// ───────────── 防抖搜索 + 请求序号（丢弃过期响应） ─────────────
let debounceTimer: ReturnType<typeof setTimeout> | null = null
let requestSeq = 0

function clearDebounce() {
  if (debounceTimer) {
    clearTimeout(debounceTimer)
    debounceTimer = null
  }
}

async function runSearch(keyword: string) {
  const current = (requestSeq += 1)
  loading.value = true
  error.value = false
  try {
    const res = await searchApi.query(keyword, 10)
    if (current !== requestSeq) return
    groups.value = Array.isArray(res.data) ? res.data : []
    searched.value = true
    activeIndex.value = flatCount.value > 0 ? 0 : -1
  } catch {
    if (current !== requestSeq) return
    groups.value = []
    searched.value = true
    error.value = true
    activeIndex.value = -1
  } finally {
    if (current === requestSeq) loading.value = false
  }
}

function retrySearch() {
  const keyword = term.value
  if (keyword.length < 2) return
  clearDebounce()
  runSearch(keyword)
}

watch(query, (raw) => {
  const keyword = (raw || '').trim()
  // Invalidate any in-flight request as soon as the query changes
  requestSeq += 1
  clearDebounce()
  error.value = false
  activeIndex.value = -1
  if (keyword.length < 2) {
    loading.value = false
    searched.value = false
    groups.value = []
    return
  }
  loading.value = true
  debounceTimer = setTimeout(() => {
    debounceTimer = null
    runSearch(keyword)
  }, 300)
})

// ───────────── 键盘操作 ─────────────
function scrollActiveIntoView() {
  nextTick(() => {
    const container = resultsRef.value
    if (!container || activeIndex.value < 0) return
    const el = container.querySelector<HTMLElement>(`[data-idx="${activeIndex.value}"]`)
    el?.scrollIntoView({ block: 'nearest' })
  })
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape') {
    event.preventDefault()
    visible.value = false
    return
  }
  const count = flatCount.value
  if (event.key === 'ArrowDown') {
    event.preventDefault()
    if (count === 0) return
    activeIndex.value = activeIndex.value < 0 ? 0 : (activeIndex.value + 1) % count
    scrollActiveIntoView()
  } else if (event.key === 'ArrowUp') {
    event.preventDefault()
    if (count === 0) return
    activeIndex.value = activeIndex.value <= 0 ? count - 1 : activeIndex.value - 1
    scrollActiveIntoView()
  } else if (event.key === 'Enter') {
    if (count === 0 || loading.value) return
    event.preventDefault()
    const target = flatEntries.value[activeIndex.value] || flatEntries.value[0]
    if (target) go(target)
  }
}

function go(entry: SearchEntry) {
  if (!entry?.route) return
  visible.value = false
  router.push(entry.route).catch(() => {})
}

// ───────────── 打开 / 关闭 ─────────────
function onDialogOpened() {
  nextTick(() => {
    inputRef.value?.focus()
  })
}

function onDialogClosed() {
  clearDebounce()
  requestSeq += 1
  query.value = ''
  groups.value = []
  loading.value = false
  searched.value = false
  error.value = false
  activeIndex.value = -1
}

watch(visible, (value) => {
  if (!value) {
    clearDebounce()
    requestSeq += 1
    loading.value = false
  }
})

onBeforeUnmount(() => {
  clearDebounce()
  requestSeq += 1
})
</script>

<style scoped>
.gs {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.gs__search :deep(.el-input__wrapper) {
  border-radius: var(--radius-md);
}

.gs__results {
  min-height: 180px;
  max-height: min(56vh, 420px);
  overflow-y: auto;
  overflow-x: hidden;
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
  background: var(--card-bg);
}

.gs__hint,
.gs__state {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-8) var(--space-4);
  color: var(--text-muted);
  font-size: 13px;
  text-align: center;
}

.gs__skeleton {
  padding: var(--space-4);
}

.gs__group + .gs__group {
  border-top: 1px solid var(--border);
}

.gs__group-title {
  padding: var(--space-2) var(--space-3);
  font-size: 12px;
  font-weight: 600;
  color: var(--text-muted);
  background: var(--bg-hover);
}

.gs__item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  padding: var(--space-2) var(--space-3);
  cursor: pointer;
  transition: background-color var(--transition-fast);
}

.gs__item--active {
  background: var(--primary-bg);
}

.gs__item-main {
  min-width: 0;
  flex: 1;
}

.gs__item-title {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.gs__item-sub {
  margin-top: 2px;
  font-size: 12px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.gs__item-arrow {
  flex-shrink: 0;
  color: var(--text-muted);
  font-size: 14px;
}

.gs__item--active .gs__item-arrow {
  color: var(--primary);
}

.gs__footer {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  font-size: 12px;
  color: var(--text-muted);
}

.gs__footer kbd {
  display: inline-block;
  padding: 1px 5px;
  margin-right: 3px;
  border: 1px solid var(--border);
  border-radius: var(--radius-xs);
  background: var(--bg-hover);
  font-size: 11px;
  font-family: inherit;
  color: var(--text-secondary);
}

@media (max-width: 768px) {
  .gs__results {
    max-height: 50vh;
  }
  .gs__footer {
    gap: var(--space-2);
  }
}
</style>
