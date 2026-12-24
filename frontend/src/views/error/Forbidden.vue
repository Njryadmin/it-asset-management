<template>
  <div class="error-page page-container">
    <el-card class="error-card">
      <div class="error-code">403</div>
      <h2 class="error-title">无权限访问</h2>
      <p class="error-desc">您的账号没有访问该页面的权限，如需访问请联系管理员分配相应角色。</p>
      <div class="error-actions">
        <el-button type="primary" @click="$router.push('/dashboard')">返回仪表盘</el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
// 403 page — reached from the router guard when a route's meta.permission is not granted
</script>

<style scoped>
.error-page {
  display: flex;
  justify-content: center;
  padding-top: 48px;
}

.error-card {
  width: min(92vw, 480px);
  text-align: center;
  border-radius: var(--radius-lg) !important;
}

.error-code {
  font-size: 56px;
  font-weight: 800;
  color: var(--primary);
  line-height: 1.1;
}

.error-title {
  margin: 8px 0 6px;
  font-size: 18px;
  color: var(--text-primary);
}

.error-desc {
  margin: 0 0 20px;
  font-size: 14px;
  color: var(--text-secondary);
}

.error-actions {
  display: flex;
  justify-content: center;
  gap: 10px;
  flex-wrap: wrap;
}
</style>
