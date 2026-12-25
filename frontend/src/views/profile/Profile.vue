<template>
  <div class="profile-page">
    <el-row :gutter="16">
      <!-- 个人资料 -->
      <el-col :xs="24" :md="12">
        <el-card class="profile-card" shadow="never">
          <template #header>
            <div class="card-title">个人资料</div>
          </template>

          <el-form
            ref="profileFormRef"
            :model="profileForm"
            :rules="profileRules"
            label-position="top"
            @submit.prevent="submitProfile"
          >
            <el-form-item label="用户名">
              <el-input :model-value="profile.username" disabled />
            </el-form-item>

            <el-form-item label="姓名" prop="fullName">
              <el-input v-model="profileForm.fullName" placeholder="请输入姓名" maxlength="50" clearable />
            </el-form-item>

            <el-form-item label="邮箱" prop="email">
              <el-input v-model="profileForm.email" placeholder="请输入邮箱" maxlength="100" clearable />
            </el-form-item>

            <el-form-item label="角色">
              <div class="tag-row">
                <el-tag v-for="role in roleLabels" :key="role" size="small">{{ role }}</el-tag>
                <span v-if="roleLabels.length === 0" class="muted">未分配角色</span>
              </div>
            </el-form-item>

            <el-button type="primary" native-type="submit" :loading="savingProfile">保存资料</el-button>
          </el-form>
        </el-card>
      </el-col>

      <!-- 修改密码 -->
      <el-col :xs="24" :md="12">
        <el-card class="profile-card" shadow="never">
          <template #header>
            <div class="card-title">修改密码</div>
          </template>

          <el-alert
            type="info"
            :closable="false"
            show-icon
            class="policy-alert"
            title="密码至少 7 位，且需包含大写字母、小写字母、数字、符号中的至少三类。"
          />

          <el-form
            ref="passwordFormRef"
            :model="passwordForm"
            :rules="passwordRules"
            label-position="top"
            @submit.prevent="submitPassword"
          >
            <el-form-item label="当前密码" prop="oldPassword">
              <el-input
                v-model="passwordForm.oldPassword"
                type="password"
                show-password
                autocomplete="current-password"
                placeholder="请输入当前密码"
              />
            </el-form-item>

            <el-form-item label="新密码" prop="newPassword">
              <el-input
                v-model="passwordForm.newPassword"
                type="password"
                show-password
                autocomplete="new-password"
                placeholder="请输入新密码"
              />
            </el-form-item>

            <el-form-item label="确认新密码" prop="confirmPassword">
              <el-input
                v-model="passwordForm.confirmPassword"
                type="password"
                show-password
                autocomplete="new-password"
                placeholder="请再次输入新密码"
              />
            </el-form-item>

            <el-button type="primary" native-type="submit" :loading="savingPassword">修改密码</el-button>
          </el-form>

          <p class="muted hint">
            修改密码后，其他设备上的登录会话会立即失效，当前设备会自动续期。
          </p>
        </el-card>
      </el-col>
    </el-row>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { settingsApi } from '@/api/settings'
import { ROLE_LABELS } from '@/api/roles'
import { useAuthStore } from '@/stores/auth'

const authStore = useAuthStore()

const profileFormRef = ref<FormInstance>()
const passwordFormRef = ref<FormInstance>()
const savingProfile = ref(false)
const savingPassword = ref(false)

const profile = reactive({
  username: '',
  email: '',
  fullName: '' as string | null
})

const profileForm = reactive({
  fullName: '',
  email: ''
})

const passwordForm = reactive({
  oldPassword: '',
  newPassword: '',
  confirmPassword: ''
})

const roleLabels = computed(() =>
  (authStore.user?.roles ?? []).map(code => ROLE_LABELS[code] || code)
)

/** Mirrors app.core.security.validate_password_strength (server is authoritative) */
function passwordClassCount(value: string): number {
  return [
    /[a-z]/.test(value),
    /[A-Z]/.test(value),
    /\d/.test(value),
    /[^A-Za-z0-9]/.test(value)
  ].filter(Boolean).length
}

const profileRules: FormRules = {
  fullName: [{ max: 50, message: '姓名不能超过 50 个字符', trigger: 'blur' }],
  email: [
    { required: true, message: '请输入邮箱', trigger: 'blur' },
    { type: 'email', message: '邮箱格式不正确', trigger: 'blur' }
  ]
}

const passwordRules: FormRules = {
  oldPassword: [{ required: true, message: '请输入当前密码', trigger: 'blur' }],
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (!value) return callback()
        if (value.length < 7) return callback(new Error('密码长度至少 7 位'))
        if (passwordClassCount(value) < 3) {
          return callback(new Error('需包含大写字母、小写字母、数字、符号中的至少三类'))
        }
        callback()
      },
      trigger: 'blur'
    }
  ],
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value: string, callback) => {
        if (value !== passwordForm.newPassword) return callback(new Error('两次输入的密码不一致'))
        callback()
      },
      trigger: 'blur'
    }
  ]
}

async function loadProfile() {
  const res = await settingsApi.getProfile()
  const data = (res.data || {}) as any
  profile.username = data.username || ''
  profile.email = data.email || ''
  profile.fullName = data.fullName ?? null
  profileForm.fullName = data.fullName || ''
  profileForm.email = data.email || ''
}

async function submitProfile() {
  if (!profileFormRef.value) return
  const valid = await profileFormRef.value.validate().catch(() => false)
  if (!valid) return

  savingProfile.value = true
  try {
    await settingsApi.updateProfile({
      full_name: profileForm.fullName.trim() || undefined,
      email: profileForm.email.trim()
    })
    ElMessage.success('个人资料已保存')
    await loadProfile()
    await authStore.fetchUser().catch(() => {})
  } finally {
    savingProfile.value = false
  }
}

async function submitPassword() {
  if (!passwordFormRef.value) return
  const valid = await passwordFormRef.value.validate().catch(() => false)
  if (!valid) return

  savingPassword.value = true
  try {
    const res = await settingsApi.changePassword({
      old_password: passwordForm.oldPassword,
      new_password: passwordForm.newPassword
    })
    const data = (res.data || {}) as any
    if (data.accessToken) {
      authStore.applyToken(data.accessToken)
    }
    await authStore.fetchUser().catch(() => {})
    passwordForm.oldPassword = ''
    passwordForm.newPassword = ''
    passwordForm.confirmPassword = ''
    passwordFormRef.value.clearValidate()
    ElMessage.success('密码已修改')
  } finally {
    savingPassword.value = false
  }
}

onMounted(() => {
  loadProfile().catch(() => {})
})
</script>

<style scoped>
.profile-page {
  max-width: 1080px;
}

.profile-card {
  margin-bottom: 16px;
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.policy-alert {
  margin-bottom: 16px;
}

.tag-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.muted {
  color: var(--text-muted);
  font-size: 12px;
}

.hint {
  margin: 12px 0 0;
}
</style>
