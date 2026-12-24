import type { Directive, DirectiveBinding } from 'vue'
import { useAuthStore } from '@/stores/auth'

type PermissionValue = string | string[]

function resolveCodes(value: PermissionValue): string[] {
  return Array.isArray(value) ? value : [value]
}

/**
 * v-permission="'assets:write'" or v-permission="['assets:write', 'assets:delete']"
 * Removes the element when the current user lacks (any of) the given permission codes.
 * Requires the user profile to be loaded before render (the router guard guarantees this).
 */
export const permission: Directive<HTMLElement, PermissionValue> = {
  mounted(el: HTMLElement, binding: DirectiveBinding<PermissionValue>) {
    if (!binding.value) return
    const authStore = useAuthStore()
    const allowed = authStore.hasAnyPermission(resolveCodes(binding.value))
    if (!allowed) {
      el.parentNode?.removeChild(el)
    }
  }
}
