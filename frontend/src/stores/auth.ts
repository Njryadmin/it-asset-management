import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import type { User, LoginRequest } from '@/types'
import { authApi } from '@/api/auth'

export const useAuthStore = defineStore('auth', () => {
  const user = ref<User | null>(null)
  const token = ref<string | null>(localStorage.getItem('token'))
  const loading = ref(false)

  const isSuperuser = computed(() => user.value?.isSuperuser === true)
  const permissionCodes = computed<string[]>(() => user.value?.permissions ?? [])
  const roleCodes = computed<string[]>(() => user.value?.roles ?? [])

  function setToken(value: string | null) {
    token.value = value
    if (value) {
      localStorage.setItem('token', value)
    } else {
      localStorage.removeItem('token')
    }
  }

  async function login(credentials: LoginRequest) {
    if (loading.value) return null
    loading.value = true
    try {
      const response = await authApi.login(credentials)
      const data = response.data
      setToken(data.accessToken)
      user.value = null
      try {
        await fetchUser()
      } catch (error) {
        // /auth/me failed — never keep a half-logged-in token in localStorage
        clearSession()
        throw error
      }
      return data
    } finally {
      loading.value = false
    }
  }

  async function fetchUser() {
    if (!token.value) return null
    const response = await authApi.getMe()
    user.value = response.data
    return response.data
  }

  /** Clear local session state only (no server call). */
  function clearSession() {
    user.value = null
    setToken(null)
  }

  /** Revoke the token server-side, then clear local state. */
  async function logout() {
    try {
      if (token.value) {
        await authApi.logout()
      }
    } catch {
      // Token may already be expired/revoked — local state is cleared either way
    }
    clearSession()
  }

  /** Store a rotated token (e.g. after change-password) without dropping the session. */
  function applyToken(newToken: string | null) {
    setToken(newToken)
  }

  function isLoggedIn() {
    return !!token.value
  }

  function isAdmin() {
    return isSuperuser.value
  }

  /** Permission check against the codes returned by GET /auth/me. */
  function hasPermission(code: string) {
    return isSuperuser.value || permissionCodes.value.includes(code)
  }

  function hasAnyPermission(codes: string[]) {
    return isSuperuser.value || codes.some(code => permissionCodes.value.includes(code))
  }

  return {
    user,
    token,
    loading,
    isSuperuser,
    permissionCodes,
    roleCodes,
    login,
    logout,
    clearSession,
    fetchUser,
    applyToken,
    isLoggedIn,
    isAdmin,
    hasPermission,
    hasAnyPermission
  }
})
