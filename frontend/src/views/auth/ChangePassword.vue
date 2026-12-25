<template>
  <div class="change-password-page">
    <el-card class="change-password-card">
      <template #header>
        <div class="card-title">首次登录请修改密码</div>
      </template>

      <p class="card-desc">
        您的账号 {{ authStore.user?.username }} 当前使用临时密码，必须修改密码后才能继续使用系统。
      </p>
      <p class="card-desc policy-hint">{{ PASSWORD_POLICY_HINT }}</p>

      <el-form ref="formRef" :model="form" :rules="rules" label-position="top" @submit.prevent="handleSubmit">
        <el-form-item label="新密码" prop="newPassword">
          <el-input
            id="new-password"
            v-model="form.newPassword"
            type="password"
            :placeholder="`请输入新密码（至少 ${MIN_PASSWORD_LENGTH} 位）`"
            show-password
            autocomplete="new-password"
            size="large"
          />
        </el-form-item>
        <el-form-item label="确认密码" prop="confirmPassword">
          <el-input
            id="confirm-password"
            v-model="form.confirmPassword"
            type="password"
            placeholder="请再次输入新密码"
            show-password
            autocomplete="new-password"
            size="large"
          />
        </el-form-item>

        <el-button
          type="primary"
          size="large"
          native-type="submit"
          :loading="submitting"
          :disabled="submitting"
          class="submit-btn"
        >
          确认修改并进入系统
        </el-button>
        <el-button :disabled="submitting || loggingOut" :loading="loggingOut" class="logout-btn" @click="handleLogout">
          退出登录
        </el-button>
      </el-form>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import { useAuthStore } from '@/stores/auth'
import { authApi } from '@/api/auth'
import { MIN_PASSWORD_LENGTH, PASSWORD_POLICY_HINT, validatePassword } from '@/utils/passwordPolicy'

const router = useRouter()
const authStore = useAuthStore()
const formRef = ref<FormInstance>()
const submitting = ref(false)
const loggingOut = ref(false)

const form = reactive({
  newPassword: '',
  confirmPassword: ''
})

const rules: FormRules = {
  newPassword: [
    { required: true, message: '请输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        const error = validatePassword(String(value || ''))
        if (error) callback(new Error(error))
        else callback()
      },
      trigger: 'blur'
    }
  ],
  confirmPassword: [
    { required: true, message: '请再次输入新密码', trigger: 'blur' },
    {
      validator: (_rule, value, callback) => {
        if (value !== form.newPassword) callback(new Error('两次输入的密码不一致'))
        else callback()
      },
      trigger: 'blur'
    }
  ]
}

async function handleSubmit() {
  if (submitting.value || loggingOut.value || !formRef.value) return
  const valid = await formRef.value.validate().catch(() => false)
  if (!valid) return

  submitting.value = true
  try {
    // password_change_required is true here, so old_password may be omitted
    const res = await authApi.changePassword(undefined, form.newPassword)
    // The backend rotates the token: store it so the session continues
    authStore.applyToken(res.data.accessToken)
    if (authStore.user) {
      authStore.user = { ...authStore.user, passwordChangeRequired: false }
    }
    ElMessage.success('密码修改成功')
    await router.push('/')
  } catch {
    // Error toast handled by the request interceptor
  } finally {
    submitting.value = false
  }
}

async function handleLogout() {
  if (loggingOut.value || submitting.value) return
  loggingOut.value = true
  try {
    await authStore.logout()
  } finally {
    loggingOut.value = false
    await router.push('/login')
  }
}
</script>

<style scoped>
.change-password-page {
  min-height: 100vh;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-page);
  padding: 16px;
}

.change-password-card {
  width: min(92vw, 420px);
  border-radius: var(--radius-lg) !important;
}

.card-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--text-primary);
}

.card-desc {
  margin: 0 0 16px;
  font-size: 13px;
  color: var(--text-secondary);
  line-height: 1.6;
}

.policy-hint {
  margin-top: -8px;
}

.submit-btn,
.logout-btn {
  width: 100%;
  margin: 0 0 10px !important;
}

.submit-btn {
  margin-bottom: 10px !important;
}
</style>
