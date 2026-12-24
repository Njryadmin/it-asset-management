<template>
  <div class="error-page page-container">
    <el-card class="error-card">
      <div class="error-code">404</div>
      <h2 class="error-title">页面不存在</h2>
      <p class="error-desc">您访问的页面不存在或已被移除。</p>
      <div class="error-actions">
        <el-button type="primary" @click="$router.push('/dashboard')">返回仪表盘</el-button>
      </div>
    </el-card>
  </div>
</template>

<script setup lang="ts">
// 404 page — matched by the router catch-all route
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
  color: var(--text-primary);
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
