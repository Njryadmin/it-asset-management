import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import type { Asset, AssetForm, Category, Supplier, Department } from '@/types'
import { assetsApi } from '@/api/assets'
import { categoriesApi } from '@/api/categories'
import { suppliersApi } from '@/api/suppliers'
import { departmentsApi } from '@/api/departments'

export const useAssetStore = defineStore('assets', () => {
  const assets = ref<Asset[]>([])
  const total = ref(0)
  const loading = ref(false)
  const categories = ref<Category[]>([])
  const suppliers = ref<Supplier[]>([])
  const departments = ref<Department[]>([])

  const params = ref({
    page: 1,
    page_size: 20,
    keyword: '',
    category_id: undefined as number | undefined,
    status: '',
    department_id: undefined as number | undefined,
    region: '',
    // 智能助手建议 / 提醒中心跳转带来的筛选条件
    assigned_to: undefined as number | undefined,
    missing: '',
    idle_days: undefined as number | undefined
  })

  async function fetchAssets() {
    loading.value = true
    try {
      const response = await assetsApi.list(params.value)
      assets.value = response.data.items
      total.value = response.data.total
    } finally {
      loading.value = false
    }
  }

  async function fetchOptions() {
    // allSettled: a 403 on one lookup must not blank the other dropdowns
    const [catRes, supRes, deptRes] = await Promise.allSettled([
      categoriesApi.getTree(),
      suppliersApi.list({ page_size: 100 }),
      departmentsApi.getTree()
    ])
    categories.value = catRes.status === 'fulfilled' ? catRes.value.data || [] : []
    suppliers.value = supRes.status === 'fulfilled' ? supRes.value.data.items || [] : []
    departments.value = deptRes.status === 'fulfilled' ? deptRes.value.data || [] : []
  }

  async function createAsset(data: AssetForm) {
    const response = await assetsApi.create(data)
    return response.data
  }

  async function updateAsset(id: number, data: Partial<AssetForm>) {
    const response = await assetsApi.update(id, data)
    return response.data
  }

  async function deleteAsset(id: number) {
    await assetsApi.delete(id)
  }

  function setParams(newParams: Partial<typeof params.value>) {
    params.value = { ...params.value, ...newParams }
    params.value.page = 1
  }

  function resetParams() {
    params.value = {
      page: 1,
      page_size: 20,
      keyword: '',
      category_id: undefined,
      status: '',
      department_id: undefined,
      region: '',
      assigned_to: undefined,
      missing: '',
      idle_days: undefined
    }
  }

  return {
    assets,
    total,
    loading,
    categories,
    suppliers,
    departments,
    params,
    fetchAssets,
    fetchOptions,
    createAsset,
    updateAsset,
    deleteAsset,
    setParams,
    resetParams
  }
})
