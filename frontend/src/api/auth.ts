import request from './request'
import type { User, LoginRequest, Token } from '@/types'

export const authApi = {
  login(data: LoginRequest) {
    const params = new URLSearchParams()
    params.append('username', data.username)
    params.append('password', data.password)
    return request.post<Token>('/auth/login', params)
  },

  register(data: { username: string; email: string; password: string; full_name?: string }) {
    return request.post<User>('/auth/register', data)
  },

  getMe() {
    return request.get<User>('/auth/me')
  },

  logout() {
    return request.post('/auth/logout')
  },

  /**
   * POST /auth/change-password (JSON body).
   * oldPassword may be omitted only while password_change_required is true.
   * The response carries a rotated access token that must be stored to keep the session.
   */
  changePassword(oldPassword: string | undefined, newPassword: string) {
    const payload: Record<string, string> = { new_password: newPassword }
    if (oldPassword) payload.old_password = oldPassword
    return request.post<Token>('/auth/change-password', payload)
  }
}
