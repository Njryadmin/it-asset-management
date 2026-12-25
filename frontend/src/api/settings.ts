import request from './request'

export interface SystemSettings {
  system_name: string
  site_title: string
  site_description: string
  company_name: string
  contact_email: string
  contact_phone: string
  asset_code_prefix: string
  auto_backup: boolean
  backup_retention_days: number
  logo_url: string
  favicon_url: string
  announcement: string
  announcement_enabled: boolean
}

export interface UserProfile {
  id: number
  username: string
  email: string
  full_name: string | null
  is_superuser: boolean
}

export const settingsApi = {
  /** Requires settings:read — full settings for the admin page */
  get() {
    return request.get<SystemSettings>('/settings')
  },

  /**
   * Public branding settings — no authentication required.
   * Use on the login page and in the layout so branding renders without a session
   * or without the settings:read permission.
   */
  getPublic() {
    return request.get<Partial<SystemSettings>>('/settings/public')
  },
  
  update(data: Partial<SystemSettings>) {
    return request.put('/settings', data)
  },
  
  getAssetCodeConfig() {
    return request.get<{ prefix: string; example: string }>('/settings/asset-codes')
  },
  
  getThemes() {
    return request.get<Record<string, any>>('/settings/themes')
  },
  
  getProfile() {
    return request.get<UserProfile>('/settings/profile')
  },
  
  updateProfile(data: { email?: string; full_name?: string }) {
    return request.put('/settings/profile', data)
  },

  /**
   * Voluntary password change for the signed-in user.
   * Returns a fresh access token — every other session is invalidated server-side.
   */
  changePassword(data: { old_password: string; new_password: string }) {
    return request.put<{ accessToken: string; passwordChangeRequired: boolean }>('/settings/password', data)
  },
  
  uploadLogo(file: File) {
    const formData = new FormData()
    formData.append('file', file)
    return request.post<{ url: string }>('/settings/upload-logo', formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
  },
  
  uploadFavicon(file: File) {
    const formData = new FormData()
    formData.append('file', file)
    return request.post<{ url: string }>('/settings/upload-favicon', formData, {
      headers: { 'Content-Type': 'multipart/form-data' }
    })
  }
}
