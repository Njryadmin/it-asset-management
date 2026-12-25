<template>
  <div class="settings-page">
    <!-- Header -->
    <div class="settings-header">
      <div class="header-left">
        <h2 class="page-title">系统设置</h2>
        <p class="page-desc">管理站点信息、主题外观和系统配置</p>
      </div>
      <div class="header-right">
        <el-button :icon="View" text @click="showLoginPreview = true">登录预览</el-button>
        <el-button :icon="Monitor" text @click="showThemePreview = true">主题预览</el-button>
      </div>
    </div>

    <!-- Tabs -->
    <el-tabs v-model="activeTab" class="settings-tabs" tab-position="top" @tab-change="onSettingsTabChange">
      <!-- Tab 1: 基本信息 -->
      <el-tab-pane label="基本信息" name="basic">
        <div class="tab-content">
          <!-- 站点信息 -->
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><Monitor /></el-icon>
                <span>站点信息</span>
              </div>
            </template>
            <el-form label-position="top" class="settings-form">
              <el-row :gutter="24">
                <el-col :span="12">
                  <el-form-item label="站点名称">
                    <el-input v-model="form.site_name" placeholder="例如：IT资产管理系统" clearable />
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="资产编号前缀">
                    <el-input v-model="form.asset_code_prefix" placeholder="例如 ASSET" clearable />
                    <div class="field-hint">编号示例：{{ assetCodeExample }}</div>
                  </el-form-item>
                </el-col>
                <el-col :span="24">
                  <el-form-item label="站点描述">
                    <el-input v-model="form.site_description" type="textarea" :rows="2" placeholder="简要描述系统用途" clearable />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>

          <!-- 品牌标识 -->
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><Picture /></el-icon>
                <span>品牌标识</span>
              </div>
            </template>
            <div class="brand-upload-row">
              <div class="brand-upload-item">
                <div class="brand-upload-label">站点 Logo</div>
                <div class="brand-upload-box" @click="triggerLogoUpload">
                  <img v-if="tempLogoUrl" :src="tempLogoUrl" alt="logo" class="brand-preview-img" />
                  <div v-else class="brand-placeholder">
                    <el-icon :size="28"><Picture /></el-icon>
                    <span>点击上传</span>
                  </div>
                </div>
                <div class="brand-upload-hint">建议 200×60px，支持 PNG/JPG/SVG，最大 {{ formatByteSize(IMAGE_MAX_SIZE) }}</div>
                <input ref="logoInputRef" type="file" :accept="IMAGE_ACCEPT" style="display:none" @change="onLogoFileChange" />
              </div>
              <div class="brand-upload-item">
                <div class="brand-upload-label">浏览器图标</div>
                <div class="brand-upload-box brand-upload-box--sm" @click="triggerFaviconUpload">
                  <img v-if="tempFaviconUrl" :src="tempFaviconUrl" alt="favicon" class="brand-favicon-preview" />
                  <div v-else class="brand-placeholder">
                    <el-icon :size="20"><Picture /></el-icon>
                    <span>上传</span>
                  </div>
                </div>
                <div class="brand-upload-hint">建议 32×32px，最大 {{ formatByteSize(IMAGE_MAX_SIZE) }}</div>
                <input ref="faviconInputRef" type="file" :accept="IMAGE_ACCEPT" style="display:none" @change="onFaviconFileChange" />
              </div>
            </div>
          </el-card>

          <!-- 联系方式 -->
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><Message /></el-icon>
                <span>联系方式</span>
              </div>
            </template>
            <el-form label-position="top" class="settings-form">
              <el-row :gutter="24">
                <el-col :span="12">
                  <el-form-item label="公司名称">
                    <el-input v-model="form.company_name" placeholder="显示在登录页底部" clearable />
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="联系电话">
                    <el-input v-model="form.contact_phone" placeholder="显示在登录页底部" clearable />
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="联系邮箱">
                    <el-input v-model="form.contact_email" placeholder="显示在登录页底部" clearable />
                  </el-form-item>
                </el-col>
              </el-row>
            </el-form>
          </el-card>

          <div class="form-actions">
            <el-button @click="fetchSettings">重置</el-button>
            <el-button v-if="canWrite" type="primary" :loading="savingSite" @click="saveSiteInfo">保存更改</el-button>
          </div>
        </div>
      </el-tab-pane>

      <!-- Tab 2: 主题 -->
      <el-tab-pane label="主题" name="theme">
        <div class="tab-content">
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><Brush /></el-icon>
                <span>界面主题</span>
              </div>
            </template>
            <div class="theme-grid">
              <div
                v-for="(theme, key) in themeList"
                :key="String(key)"
                class="theme-card"
                :class="{ active: currentTheme === String(key) }"
                @click="handleSelectTheme(String(key))"
              >
                <div class="theme-preview">
                  <div class="preview-sidebar" :style="{ background: theme.sidebar_color }"></div>
                  <div class="preview-content">
                    <div class="preview-header" :style="{ background: theme.header_color }">
                      <div class="preview-dot" :style="{ background: theme.primary }"></div>
                    </div>
                    <div class="preview-body" :style="{ background: theme.bg_color }">
                      <div class="preview-line" :style="{ background: theme.border_color }"></div>
                      <div class="preview-line short" :style="{ background: theme.border_color }"></div>
                    </div>
                  </div>
                </div>
                <div class="theme-footer">
                  <span class="theme-name">{{ theme.name }}</span>
                  <el-tag v-if="currentTheme === String(key)" type="success" size="small">使用中</el-tag>
                </div>
              </div>
            </div>
            <div class="theme-tip">
              <el-icon><InfoFilled /></el-icon>
              <span>主题切换实时生效，无需保存</span>
            </div>
          </el-card>

          <!-- 内联登录预览 -->
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><View /></el-icon>
                <span>登录页预览</span>
              </div>
            </template>
            <div class="inline-login-preview">
              <div class="ilp-logo-area" :style="{ background: previewPrimary }">
                <img v-if="tempLogoUrl" :src="tempLogoUrl" alt="logo" class="ilp-logo" />
                <span v-else class="ilp-logo-text">{{ form.site_name || '系统名称' }}</span>
              </div>
              <div class="ilp-body">
                <div class="ilp-title">{{ form.site_name || '站点名称' }}</div>
                <div class="ilp-desc">{{ form.site_description || '简要描述系统用途' }}</div>
                <div class="ilp-form">
                  <div class="ilp-input"><span>请输入用户名</span></div>
                  <div class="ilp-input"><span>请输入密码</span></div>
                  <div class="ilp-btn" :style="{ background: previewPrimary }">登 录</div>
                </div>
                <div class="ilp-footer">
                  <span>{{ form.site_name || 'IT资产管理系统' }}</span>
                  <span v-if="form.company_name"> · {{ form.company_name }}</span>
                </div>
              </div>
            </div>
          </el-card>
        </div>
      </el-tab-pane>

      <!-- Tab 3: 备份设置 -->
      <el-tab-pane label="备份设置" name="backup">
        <div class="tab-content">
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><FolderOpened /></el-icon>
                <span>数据备份</span>
              </div>
            </template>
            <el-form label-position="top" class="settings-form">
              <el-form-item>
                <div class="switch-row">
                  <div>
                    <div class="switch-label">自动备份</div>
                    <div class="switch-hint">开启后系统将自动定期备份数据</div>
                  </div>
                  <el-switch v-model="form.auto_backup" />
                </div>
              </el-form-item>
              <el-form-item v-if="form.auto_backup" label="备份保留天数">
                <el-input-number v-model="form.backup_retention_days" :min="1" :max="365" />
                <div class="field-hint">超过此天数的备份将自动清理</div>
              </el-form-item>
            </el-form>
            <div class="form-actions">
              <el-button @click="fetchSettings">重置</el-button>
              <el-button v-if="canWrite" type="primary" :loading="savingBasic" @click="saveBasic">保存更改</el-button>
            </div>
          </el-card>
        </div>
      </el-tab-pane>

      <!-- Tab 4: 公告 -->
      <el-tab-pane label="公告" name="announcement">
        <div class="tab-content">
          <el-card class="settings-card" shadow="hover">
            <template #header>
              <div class="card-header">
                <el-icon class="card-header-icon"><Bell /></el-icon>
                <span>系统公告</span>
              </div>
            </template>
            <el-form label-position="top" class="settings-form">
              <el-form-item>
                <div class="switch-row">
                  <div>
                    <div class="switch-label">启用公告</div>
                    <div class="switch-hint">开启后登录页顶部将显示公告内容</div>
                  </div>
                  <el-switch v-model="form.announcement_enabled" />
                </div>
              </el-form-item>
              <el-form-item v-if="form.announcement_enabled" label="公告内容">
                <el-input v-model="form.announcement" type="textarea" :rows="4" placeholder="输入公告内容" clearable />
              </el-form-item>
            </el-form>
            <div class="form-actions">
              <el-button @click="fetchSettings">重置</el-button>
              <el-button v-if="canWrite" type="primary" :loading="savingAnnouncement" @click="saveAnnouncement">保存更改</el-button>
            </div>
          </el-card>
        </div>
      </el-tab-pane>

      <!-- Tab 5: 邮件通知 -->
      <el-tab-pane label="邮件通知" name="notifications">
        <div class="tab-content">
          <el-empty v-if="!canReadNotifications" description="无权限查看邮件通知配置（需要 notifications:read 权限）" />

          <template v-else>
            <el-alert
              v-if="!canWriteNotifications"
              type="info"
              :closable="false"
              show-icon
              class="perm-alert"
              title="当前账号只能查看邮件通知配置，保存与发送需要 notifications:write 权限"
            />

            <!-- SMTP 与总开关 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Message /></el-icon>
                    <span>SMTP 与总开关</span>
                  </div>
                  <el-button link type="primary" :loading="notifLoading" :disabled="notifLoading" @click="fetchNotificationSettings">刷新</el-button>
                </div>
              </template>

              <el-empty v-if="notifLoadError && !notifLoading" description="加载邮件通知配置失败">
                <el-button type="primary" @click="fetchNotificationSettings">重试</el-button>
              </el-empty>

              <div v-else v-loading="notifLoading">
                <el-form label-position="top" class="settings-form">
                  <el-form-item>
                    <div class="switch-row">
                      <div>
                        <div class="switch-label">启用邮件通知</div>
                        <div class="switch-hint">关闭后所有事件邮件都不会入队发送</div>
                      </div>
                      <el-switch v-model="notif.enabled" :disabled="!canWriteNotifications" />
                    </div>
                  </el-form-item>
                  <el-row :gutter="24">
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="SMTP 主机">
                        <el-input v-model="notif.smtpHost" placeholder="例如 smtp.exmail.qq.com" clearable :disabled="!canWriteNotifications" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="SMTP 端口">
                        <el-input-number v-model="notif.smtpPort" :min="1" :max="65535" :disabled="!canWriteNotifications" controls-position="right" style="width: 100%" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="SMTP 账号">
                        <el-input v-model="notif.smtpUser" placeholder="登录 SMTP 的用户名/邮箱" clearable :disabled="!canWriteNotifications" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="发件人邮箱">
                        <el-input v-model="notif.smtpFrom" placeholder="例如 noreply@example.com" clearable :disabled="!canWriteNotifications" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="发件人名称">
                        <el-input v-model="notif.smtpFromName" placeholder="例如 IT 资产管理系统" clearable :disabled="!canWriteNotifications" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="SMTP 密码">
                        <div class="secret-status">
                          <el-tag :type="notif.passwordConfigured ? 'success' : 'warning'" size="small">
                            {{ notif.passwordConfigured ? '已配置' : '未配置' }}
                          </el-tag>
                          <span class="field-hint">
                            密码只从服务端环境变量 <code>SMTP_PASSWORD</code> 读取，接口不接收也不回显密码，页面不提供密码输入框；请在部署目录的 <code>.env</code> 中设置后重启后端服务。
                          </span>
                        </div>
                      </el-form-item>
                    </el-col>
                  </el-row>
                  <el-form-item>
                    <div class="switch-row">
                      <div>
                        <div class="switch-label">启用 TLS</div>
                        <div class="switch-hint">587 端口通常配合 STARTTLS 使用</div>
                      </div>
                      <el-switch v-model="notif.useTls" :disabled="!canWriteNotifications" />
                    </div>
                  </el-form-item>
                </el-form>
              </div>
            </el-card>

            <!-- 事件开关 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Bell /></el-icon>
                    <span>事件通知开关</span>
                  </div>
                </div>
              </template>
              <div v-loading="notifLoading">
                <div v-if="!notifLoading && notifEvents.length === 0" class="empty-hint">暂无可用的事件类型</div>
                <div v-for="ev in notifEvents" :key="ev.key" class="event-row">
                  <div class="event-info">
                    <div class="event-label">{{ ev.label }}</div>
                    <div class="event-key">
                      {{ ev.key }}<span v-if="ev.channels && ev.channels.length"> · 渠道：{{ ev.channels.join('、') }}</span>
                    </div>
                  </div>
                  <el-switch v-model="ev.enabled" :disabled="!canWriteNotifications" />
                </div>
              </div>
            </el-card>

            <div class="form-actions">
              <el-button :disabled="notifLoading || !canWriteNotifications" @click="fetchNotificationSettings">重置</el-button>
              <el-button type="primary" :loading="notifSaving" :disabled="notifSaving || !canWriteNotifications" @click="saveNotifications">保存设置</el-button>
            </div>

            <!-- 发送测试邮件 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Promotion /></el-icon>
                    <span>发送测试邮件</span>
                  </div>
                </div>
              </template>
              <el-form label-position="top" class="settings-form">
                <el-form-item label="收件邮箱">
                  <div class="inline-action-row">
                    <el-input v-model="testTo" placeholder="例如 admin@example.com" clearable @keyup.enter="sendTestMail" />
                    <el-button type="primary" :loading="testSending" :disabled="testSending || !canWriteNotifications" @click="sendTestMail">发送测试邮件</el-button>
                  </div>
                  <div class="field-hint">会入队一封测试邮件并立即尝试发送，下面的结果是后端真实返回（queued / sent / error）。</div>
                </el-form-item>
              </el-form>
              <el-alert
                v-if="testResult"
                :type="testResult.sent ? 'success' : (testResult.queued ? 'error' : 'warning')"
                :closable="false"
                show-icon
                class="result-alert"
              >
                <template #title>
                  <span v-if="testResult.sent">测试邮件已发送成功</span>
                  <span v-else-if="!testResult.queued">测试邮件未入队：{{ testResult.error || '收件地址无效' }}</span>
                  <span v-else>测试邮件已入队，但发送失败：{{ testResult.error || '未知原因' }}</span>
                </template>
                <div class="result-detail">
                  queued：{{ testResult.queued ? '是' : '否' }} · sent：{{ testResult.sent ? '是' : '否' }}<span v-if="testResult.error"> · error：{{ testResult.error }}</span>
                </div>
              </el-alert>
            </el-card>

            <!-- 摘要邮件 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Tickets /></el-icon>
                    <span>摘要邮件</span>
                  </div>
                </div>
              </template>
              <div class="digest-row">
                <el-button :loading="digestSending === 'daily'" :disabled="digestSending !== null || !canWriteNotifications" @click="sendDigest('daily')">立即生成日报</el-button>
                <el-button :loading="digestSending === 'weekly'" :disabled="digestSending !== null || !canWriteNotifications" @click="sendDigest('weekly')">立即生成周报</el-button>
                <span class="field-hint">立即生成并入队，收件人为配置了邮箱的管理员账号；是否真正发出取决于 SMTP 配置。</span>
              </div>
              <el-alert
                v-if="digestResult"
                :type="digestResult.queued > 0 ? 'success' : 'warning'"
                :closable="false"
                show-icon
                class="result-alert digest-result"
                :title="digestResult.queued > 0
                  ? `已入队 ${digestResult.queued} 封${digestResult.type === 'daily' ? '日报' : '周报'}邮件`
                  : '未入队任何邮件（可能没有配置邮箱的管理员账号）'"
              />
            </el-card>

            <!-- 发件箱 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Document /></el-icon>
                    <span>发件箱</span>
                  </div>
                  <div class="card-header-actions">
                    <el-select v-model="outboxQuery.status" placeholder="全部状态" clearable style="width: 140px" @change="onOutboxFilterChange">
                      <el-option v-for="(label, value) in OUTBOX_STATUS_LABELS" :key="value" :label="label" :value="value" />
                    </el-select>
                    <el-button link type="primary" :loading="outboxLoading" :disabled="outboxLoading" @click="fetchOutbox">刷新</el-button>
                  </div>
                </div>
              </template>
              <el-empty v-if="outboxError && !outboxLoading" description="加载发件箱失败">
                <el-button type="primary" @click="fetchOutbox">重试</el-button>
              </el-empty>
              <template v-else>
                <el-table :data="outboxItems" v-loading="outboxLoading" size="small" style="width: 100%">
                  <el-table-column label="状态" width="100">
                    <template #default="{ row }">
                      <el-tag :type="outboxStatusTag(row.status)" size="small">{{ outboxStatusLabel(row.status) }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="subject" label="主题" min-width="180" show-overflow-tooltip />
                  <el-table-column prop="toAddr" label="收件人" min-width="160" show-overflow-tooltip />
                  <el-table-column prop="templateKey" label="模板" width="130" show-overflow-tooltip />
                  <el-table-column prop="attempts" label="尝试" width="70" />
                  <el-table-column label="失败原因" min-width="180" show-overflow-tooltip>
                    <template #default="{ row }">{{ row.lastError || '-' }}</template>
                  </el-table-column>
                  <el-table-column label="创建时间" width="150">
                    <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
                  </el-table-column>
                  <el-table-column label="发送时间" width="150">
                    <template #default="{ row }">{{ formatDateTime(row.sentAt) }}</template>
                  </el-table-column>
                </el-table>
                <el-empty v-if="!outboxLoading && outboxItems.length === 0" description="暂无邮件记录" />
                <div class="outbox-pagination">
                  <el-pagination
                    v-model:current-page="outboxQuery.page"
                    v-model:page-size="outboxQuery.pageSize"
                    :total="outboxTotal"
                    :page-sizes="[10, 20, 50, 100]"
                    layout="total, sizes, prev, pager, next"
                    @size-change="onOutboxSizeChange"
                    @current-change="fetchOutbox"
                  />
                </div>
              </template>
            </el-card>

            <!-- 邮件模板 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Grid /></el-icon>
                    <span>邮件模板</span>
                  </div>
                </div>
              </template>
              <el-table :data="notifTemplates" size="small" style="width: 100%">
                <el-table-column prop="key" label="模板标识" min-width="180" />
                <el-table-column prop="subject" label="邮件主题" min-width="220" />
              </el-table>
              <div v-if="notifTemplates.length === 0" class="empty-hint">暂无模板信息</div>
            </el-card>
          </template>
        </div>
      </el-tab-pane>

      <!-- Tab 6: 智能助手 -->
      <el-tab-pane label="智能助手" name="ai">
        <div class="tab-content">
          <el-empty v-if="!canReadAiConfig" description="无权限查看智能助手配置（需要 settings:read 权限）" />

          <template v-else>
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><Cpu /></el-icon>
                    <span>模型与查询配置</span>
                  </div>
                  <el-button link type="primary" :loading="aiLoading" :disabled="aiLoading" @click="fetchAiConfig">刷新</el-button>
                </div>
              </template>

              <el-empty v-if="aiLoadError && !aiLoading" description="加载智能助手配置失败">
                <el-button type="primary" @click="fetchAiConfig">重试</el-button>
              </el-empty>

              <div v-else v-loading="aiLoading">
                <el-form label-position="top" class="settings-form">
                  <el-row :gutter="24">
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="Base URL">
                        <el-input v-model="ai.baseUrl" placeholder="例如 https://api.openai.com/v1" clearable :disabled="!canWriteAiConfig" />
                        <div class="field-hint">必须以 http:// 或 https:// 开头</div>
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="模型名">
                        <el-input v-model="ai.model" placeholder="例如 gpt-4o-mini" clearable :disabled="!canWriteAiConfig" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="超时秒数">
                        <el-input-number v-model="ai.timeoutSeconds" :min="1" :max="120" :disabled="!canWriteAiConfig" controls-position="right" style="width: 100%" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="最大返回行数">
                        <el-input-number v-model="ai.maxRows" :min="1" :max="5000" :disabled="!canWriteAiConfig" controls-position="right" style="width: 100%" />
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="启用开关">
                        <div class="switch-row">
                          <div>
                            <div class="switch-label">启用外部模型</div>
                            <div class="switch-hint">仅当 Base URL、模型名与密钥都已就绪时才会真正调用外部模型，否则只使用本地规则引擎</div>
                          </div>
                          <el-switch v-model="ai.enabled" :disabled="!canWriteAiConfig" />
                        </div>
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="模型供应商">
                        <div class="secret-status">
                          <el-tag type="info" size="small">{{ ai.provider || 'none' }}</el-tag>
                          <span class="field-hint">由后端根据配置推导，只读</span>
                        </div>
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="实际生效">
                        <div class="secret-status">
                          <el-tag :type="ai.ready ? 'success' : 'warning'" size="small">
                            {{ ai.ready ? '会调用模型' : '仅规则引擎' }}
                          </el-tag>
                          <span class="field-hint">
                            需要「启用」开关打开，并同时填写接口地址与模型名称；未满足时问答与建议仍由规则引擎完成。
                          </span>
                        </div>
                      </el-form-item>
                    </el-col>
                    <el-col :xs="24" :sm="12">
                      <el-form-item label="API 密钥">
                        <div class="secret-status">
                          <el-tag :type="ai.hasApiKey ? 'success' : 'warning'" size="small">{{ ai.hasApiKey ? '已配置' : '未配置' }}</el-tag>
                          <span class="field-hint">
                            密钥只放服务端环境变量 <code>AI_API_KEY</code>，接口不接收也不返回密钥，页面不提供输入框；修改环境变量后需重启后端服务。
                          </span>
                        </div>
                      </el-form-item>
                    </el-col>
                  </el-row>
                </el-form>
                <div class="form-actions">
                  <el-button :disabled="aiLoading || !canWriteAiConfig" @click="fetchAiConfig">重置</el-button>
                  <el-button type="primary" :loading="aiSaving" :disabled="aiSaving || !canWriteAiConfig" @click="saveAiConfig">保存设置</el-button>
                </div>
              </div>
            </el-card>

            <!-- 能力说明 -->
            <el-card class="settings-card" shadow="hover">
              <template #header>
                <div class="card-header">
                  <div class="card-title-group">
                    <el-icon class="card-header-icon"><InfoFilled /></el-icon>
                    <span>能力说明</span>
                  </div>
                </div>
              </template>
              <ul class="capability-list">
                <li>AI 只做语义层查询与结论措辞：把中文问题映射到已支持的统计口径，并对聚合结果生成自然语言表述。</li>
                <li>不发送行级数据给外部模型：发往外部模型的只有问题文本、表头文本与聚合数值，明细行不会离开服务端进程。</li>
                <li>不写库：问答、建议、导入分析、导出方案都是只读操作；唯一的写操作是「导入提交」，它复用现有资产导入的校验与审计。</li>
                <li>未识别到口径时不会编造数据，会直接说明未识别并给出示例问法。</li>
              </ul>
            </el-card>
          </template>
        </div>
      </el-tab-pane>
    </el-tabs>

    <!-- Login Preview Drawer -->
    <el-drawer v-model="showLoginPreview" title="登录页预览" size="380px" direction="rtl">
      <div class="drawer-preview">
        <div class="dp-header" :style="{ background: previewPrimary }">
          <img v-if="tempLogoUrl" :src="tempLogoUrl" alt="logo" class="dp-logo" />
          <span v-else class="dp-logo-text">{{ form.site_name || '系统名称' }}</span>
        </div>
        <div class="dp-body">
          <div class="dp-title">{{ form.site_name || '站点名称' }}</div>
          <div class="dp-desc">{{ form.site_description || '简要描述系统用途' }}</div>
          <div class="dp-form">
            <div class="dp-input"><span>请输入用户名</span></div>
            <div class="dp-input"><span>请输入密码</span></div>
            <div class="dp-btn" :style="{ background: previewPrimary }">登 录</div>
          </div>
        </div>
        <div class="dp-footer">
          <span>{{ form.site_name || 'IT资产管理系统' }}</span>
          <span v-if="form.contact_phone"> · {{ form.contact_phone }}</span>
          <span v-if="form.contact_email"> · {{ form.contact_email }}</span>
          <span v-if="form.company_name"> · {{ form.company_name }}</span>
        </div>
      </div>
    </el-drawer>

    <!-- Theme Preview Drawer -->
    <el-drawer v-model="showThemePreview" title="主题预览" size="500px" direction="rtl">
      <div class="theme-detail-preview">
        <div class="tdp-sidebar" :style="{ background: currentThemeData.sidebar_color }">
          <div class="tdp-nav-item" :style="{ color: currentThemeData.sidebar_active_icon || currentThemeData.sidebar_text, background: currentThemeData.sidebar_active_bg }">
            <div class="tdp-nav-dot" :style="{ background: currentThemeData.primary }"></div>
            <span>资产</span>
          </div>
          <div class="tdp-nav-item" :style="{ color: currentThemeData.sidebar_text }">
            <div class="tdp-nav-dot" :style="{ background: currentThemeData.sidebar_text }"></div>
            <span>采购</span>
          </div>
          <div class="tdp-nav-item" :style="{ color: currentThemeData.sidebar_text }">
            <div class="tdp-nav-dot" :style="{ background: currentThemeData.sidebar_text }"></div>
            <span>审批</span>
          </div>
        </div>
        <div class="tdp-main" :style="{ background: currentThemeData.bg_color }">
          <div class="tdp-topbar" :style="{ background: currentThemeData.header_color, borderBottom: `1px solid ${currentThemeData.border_color}` }">
            <div class="tdp-breadcrumb" :style="{ color: currentThemeData.text_secondary }">首页</div>
            <div class="tdp-user" :style="{ background: currentThemeData.primary }"></div>
          </div>
          <div class="tdp-content" style="padding: 16px">
            <div class="tdp-card" :style="{ background: currentThemeData.card_bg, border: `1px solid ${currentThemeData.border_light || currentThemeData.border_color}`, borderRadius: '8px', padding: '16px' }">
              <div :style="{ color: currentThemeData.text_primary, fontWeight: '600', fontSize: '15px' }">{{ form.site_name || '资产管理系统' }}</div>
              <div :style="{ color: currentThemeData.text_secondary, fontSize: '12px', marginTop: '4px' }">共 {{ form.asset_code_prefix || 'ASSET' }}-{{ new Date().getFullYear() }}-000001 条记录</div>
            </div>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>


<script setup lang="ts">

import { ref, reactive, computed, onMounted } from 'vue'
import { settingsApi } from '@/api/settings'
import {
  notificationsApi,
  OUTBOX_STATUS_LABELS,
  type NotificationSettings,
  type NotificationEventToggle,
  type NotificationTemplateRef,
  type OutboxItem,
  type OutboxStatus,
  type NotificationSettingsUpdate
} from '@/api/notifications'
import { aiApi, type AIConfig } from '@/api/ai'
import { usePermissions } from '@/composables/usePermissions'
import { IMAGE_ACCEPT, IMAGE_MAX_SIZE, IMAGE_EXTS, formatByteSize, validateUploadFile } from '@/utils/upload'
import { ElMessage } from 'element-plus'
import dayjs from 'dayjs'
import {
  Check, Plus, Picture, RefreshRight, Setting, Brush, Bell,
  View, Monitor, Phone, Message, Grid, Sunny
} from '@element-plus/icons-vue'

// ── Theme definitions ──
const { has } = usePermissions()
// Saving requires settings:write; the page itself only needs settings:read
const canWrite = computed(() => has('settings:write'))
// 邮件通知页签：查看需要 notifications:read，保存/发信需要 notifications:write
const canReadNotifications = computed(() => has('notifications:read'))
const canWriteNotifications = computed(() => has('notifications:write'))
// 智能助手页签：查看配置需要 settings:read，保存需要 settings:write
const canReadAiConfig = computed(() => has('settings:read'))
const canWriteAiConfig = computed(() => has('settings:write'))

const themeList: Record<string, any> = {
  default: {
    name: '默认主题',
    primary: '#3B82F6',
    bg_color: '#F1F5F9',
    bg_color_secondary: '#E8EDF3',
    sidebar_color: 'rgba(255, 255, 255, 0.95)',
    sidebar_text: '#475569',
    sidebar_active_bg: 'rgba(59, 130, 246, 0.1)',
    sidebar_active_icon: '#3B82F6',
    header_color: '#ffffff',
    card_bg: '#ffffff',
    text_primary: '#0F172A',
    text_secondary: '#475569',
    border_color: '#E2E8F0',
    border_light: '#F1F5F9',
  },
  dark: {
    name: '深色主题',
    primary: '#3B82F6',
    bg_color: '#09090B',
    bg_color_secondary: '#111113',
    sidebar_color: 'rgba(16, 16, 18, 0.92)',
    sidebar_text: '#A1A1AA',
    sidebar_active_bg: 'rgba(59, 130, 246, 0.12)',
    sidebar_active_icon: '#3B82F6',
    header_color: 'rgba(16, 16, 18, 0.88)',
    card_bg: 'rgba(24, 24, 27, 0.85)',
    text_primary: '#FAFAFA',
    text_secondary: '#A1A1AA',
    border_color: 'rgba(255, 255, 255, 0.08)',
    border_light: 'rgba(255, 255, 255, 0.05)',
  }
}

// ── State ──
const currentTheme = ref(localStorage.getItem('app-theme') || 'default')
const currentThemeData = computed(() => themeList[currentTheme.value] || themeList.default)
const previewPrimary = computed(() => currentThemeData.value.primary)

const savingSite = ref(false)
const savingBasic = ref(false)
const savingAnnouncement = ref(false)

// ── Tab & Drawer state ──
const activeTab = ref('basic')
const showLoginPreview = ref(false)
const showThemePreview = ref(false)

// ── Form Data ──
const form = reactive({
  site_name: '',
  site_description: '',
  company_name: '',
  contact_email: '',
  contact_phone: '',
  asset_code_prefix: 'ASSET',
  auto_backup: true,
  backup_retention_days: 30,
  logo_url: '',
  favicon_url: '',
  announcement: '',
  announcement_enabled: false
})

// ── Temp state for previews before save ──
const tempLogoUrl = ref('')
const tempFaviconUrl = ref('')

// ── File input refs ──
const logoInputRef = ref<HTMLInputElement>()
const faviconInputRef = ref<HTMLInputElement>()

// ── Computed ──
const assetCodeExample = computed(() => {
  const prefix = form.asset_code_prefix || 'ASSET'
  const year = new Date().getFullYear()
  return `${prefix}-${year}-000001`
})

// ── Logo / Favicon upload ──
const uploadingImage = ref(false)

function triggerLogoUpload() {
  if (!canWrite.value || uploadingImage.value) return
  logoInputRef.value?.click()
}

function triggerFaviconUpload() {
  if (!canWrite.value || uploadingImage.value) return
  faviconInputRef.value?.click()
}

function onLogoFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const error = validateUploadFile(file, IMAGE_EXTS, IMAGE_MAX_SIZE, 'PNG/JPG/SVG/WEBP/ICO')
  if (error) {
    ElMessage.error(error)
    input.value = ''
    return
  }
  const reader = new FileReader()
  reader.onload = (ev) => {
    tempLogoUrl.value = ev.target?.result as string
  }
  reader.readAsDataURL(file)
  uploadLogo(file)
  input.value = ''
}

function onFaviconFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  const error = validateUploadFile(file, IMAGE_EXTS, IMAGE_MAX_SIZE, 'PNG/JPG/SVG/WEBP/ICO')
  if (error) {
    ElMessage.error(error)
    input.value = ''
    return
  }
  const reader = new FileReader()
  reader.onload = (ev) => {
    tempFaviconUrl.value = ev.target?.result as string
  }
  reader.readAsDataURL(file)
  uploadFavicon(file)
  input.value = ''
}

async function uploadLogo(file: File) {
  if (uploadingImage.value) return
  uploadingImage.value = true
  try {
    const res = await settingsApi.uploadLogo(file)
    form.logo_url = res.data.url
    ElMessage.success('LOGO 上传成功')
  } catch {
    // Error toast handled by the request interceptor
    tempLogoUrl.value = form.logo_url
  } finally {
    uploadingImage.value = false
  }
}

async function uploadFavicon(file: File) {
  if (uploadingImage.value) return
  uploadingImage.value = true
  try {
    const res = await settingsApi.uploadFavicon(file)
    form.favicon_url = res.data.url
    ElMessage.success('图标上传成功')
  } catch {
    // Error toast handled by the request interceptor
    tempFaviconUrl.value = form.favicon_url
  } finally {
    uploadingImage.value = false
  }
}

// ── Fetch settings ──
async function fetchSettings() {
  try {
    const res: any = await settingsApi.get()
    const d = res.data as any
    form.site_name = d.systemName || ''
    form.site_description = d.siteDescription || ''
    form.company_name = d.companyName || ''
    form.contact_email = d.contactEmail || ''
    form.contact_phone = d.contactPhone || ''
    form.asset_code_prefix = d.assetCodePrefix || 'ASSET'
    form.auto_backup = d.autoBackup ?? true
    form.backup_retention_days = d.backupRetentionDays || 30
    form.logo_url = d.logoUrl || ''
    form.favicon_url = d.faviconUrl || ''
    form.announcement = d.announcement || ''
    form.announcement_enabled = d.announcementEnabled ?? false
    tempLogoUrl.value = d.logoUrl || ''
    tempFaviconUrl.value = d.faviconUrl || ''
  } catch {
    // Error toast handled by the request interceptor
  }
}

// ── Save handlers ──
async function saveSiteInfo() {
  if (savingSite.value) return
  savingSite.value = true
  try {
    await settingsApi.update({
      system_name: form.site_name,
      site_description: form.site_description,
      company_name: form.company_name,
      contact_email: form.contact_email,
      contact_phone: form.contact_phone,
      logo_url: form.logo_url,
      favicon_url: form.favicon_url
    })
    ElMessage.success('站点信息已保存')
  } catch {
    // handled by interceptor
  } finally {
    savingSite.value = false
  }
}

async function saveBasic() {
  if (savingBasic.value) return
  savingBasic.value = true
  try {
    await settingsApi.update({
      asset_code_prefix: form.asset_code_prefix,
      company_name: form.company_name,
      contact_email: form.contact_email,
      contact_phone: form.contact_phone,
      auto_backup: form.auto_backup,
      backup_retention_days: form.backup_retention_days
    })
    ElMessage.success('基础设置已保存')
  } catch {
    // handled by interceptor
  } finally {
    savingBasic.value = false
  }
}

// ── Cancel handlers ──
function cancelSiteInfo() {
  fetchSettings()
}

function cancelBasic() {
  fetchSettings()
}

async function saveAnnouncement() {
  if (savingAnnouncement.value) return
  savingAnnouncement.value = true
  try {
    await settingsApi.update({
      announcement: form.announcement,
      announcement_enabled: form.announcement_enabled
    })
    ElMessage.success('公告设置已保存')
  } catch {
    // handled by interceptor
  } finally {
    savingAnnouncement.value = false
  }
}

function cancelAnnouncement() {
  fetchSettings()
}

// ── 邮件通知 ──
// SMTP 密码只来自环境变量（接口只回 passwordConfigured），这里没有密码字段。
const notif = reactive({
  enabled: false,
  smtpHost: '',
  smtpPort: 587,
  smtpUser: '',
  smtpFrom: '',
  smtpFromName: '',
  useTls: true,
  passwordConfigured: false
})
const notifEvents = ref<NotificationEventToggle[]>([])
const notifTemplates = ref<NotificationTemplateRef[]>([])
const notifLoading = ref(false)
const notifLoadError = ref(false)
const notifSaving = ref(false)

const outboxItems = ref<OutboxItem[]>([])
const outboxTotal = ref(0)
const outboxLoading = ref(false)
const outboxError = ref(false)
const outboxQuery = reactive({
  status: '',
  page: 1,
  pageSize: 20
})

const testTo = ref('')
const testSending = ref(false)
const testResult = ref<{ queued: boolean; sent: boolean; error?: string } | null>(null)

const digestSending = ref<'daily' | 'weekly' | null>(null)
const digestResult = ref<{ type: 'daily' | 'weekly'; queued: number } | null>(null)

function applyNotificationSettings(data: NotificationSettings | undefined) {
  if (!data) return
  notif.enabled = !!data.enabled
  notif.smtpHost = data.smtpHost || ''
  notif.smtpPort = Number(data.smtpPort) || 587
  notif.smtpUser = data.smtpUser || ''
  notif.smtpFrom = data.smtpFrom || ''
  notif.smtpFromName = data.smtpFromName || ''
  notif.useTls = data.useTls !== false
  notif.passwordConfigured = !!data.passwordConfigured
  notifEvents.value = Array.isArray(data.events)
    ? data.events.map((item) => ({
        key: item.key,
        label: item.label || item.key,
        enabled: !!item.enabled,
        channels: Array.isArray(item.channels) ? [...item.channels] : []
      }))
    : []
  notifTemplates.value = Array.isArray(data.templates)
    ? data.templates.map((item) => ({ key: item.key, subject: item.subject }))
    : []
}

async function fetchNotificationSettings() {
  if (!canReadNotifications.value) return
  notifLoading.value = true
  notifLoadError.value = false
  try {
    const res = await notificationsApi.getSettings()
    applyNotificationSettings(res.data)
    fetchOutbox()
  } catch {
    // Toast handled by the request interceptor — keep a retry button on screen
    notifLoadError.value = true
  } finally {
    notifLoading.value = false
  }
}

async function saveNotifications() {
  if (notifSaving.value || !canWriteNotifications.value) return
  notifSaving.value = true
  try {
    const payload: NotificationSettingsUpdate = {
      enabled: notif.enabled,
      smtpHost: notif.smtpHost.trim() || null,
      smtpPort: Number(notif.smtpPort) || 587,
      smtpUser: notif.smtpUser.trim() || null,
      smtpFrom: notif.smtpFrom.trim() || null,
      smtpFromName: notif.smtpFromName.trim() || null,
      useTls: notif.useTls,
      events: notifEvents.value.map((item) => ({
        key: item.key,
        enabled: !!item.enabled,
        channels: Array.isArray(item.channels) ? item.channels : undefined
      }))
    }
    const res = await notificationsApi.updateSettings(payload)
    applyNotificationSettings(res.data)
    ElMessage.success('邮件通知设置已保存')
  } catch {
    // handled by interceptor
  } finally {
    notifSaving.value = false
  }
}

async function sendTestMail() {
  if (testSending.value || !canWriteNotifications.value) return
  const to = testTo.value.trim()
  if (!to) {
    ElMessage.warning('请输入收件邮箱')
    return
  }
  testSending.value = true
  testResult.value = null
  try {
    const res = await notificationsApi.sendTest(to)
    const data = res.data || ({} as { queued?: boolean; sent?: boolean; error?: string })
    testResult.value = { queued: !!data.queued, sent: !!data.sent, error: data.error }
    if (data.sent) {
      ElMessage.success('测试邮件已发送')
    } else {
      ElMessage.warning('测试邮件未发送成功，请查看失败原因')
    }
    fetchOutbox()
  } catch {
    // handled by interceptor
  } finally {
    testSending.value = false
  }
}

async function sendDigest(type: 'daily' | 'weekly') {
  if (digestSending.value !== null || !canWriteNotifications.value) return
  digestSending.value = type
  try {
    const res = await notificationsApi.sendDigest(type)
    const queued = Number(res.data?.queued ?? 0)
    digestResult.value = { type, queued }
    if (queued > 0) {
      ElMessage.success(`已生成并入队 ${queued} 封${type === 'daily' ? '日报' : '周报'}邮件`)
    } else {
      ElMessage.warning('未入队任何邮件，请确认有配置了邮箱的管理员账号')
    }
    fetchOutbox()
  } catch {
    // handled by interceptor
  } finally {
    digestSending.value = null
  }
}

async function fetchOutbox() {
  if (!canReadNotifications.value) return
  outboxLoading.value = true
  outboxError.value = false
  try {
    const res = await notificationsApi.listOutbox({
      status: outboxQuery.status || undefined,
      page: outboxQuery.page,
      pageSize: outboxQuery.pageSize
    })
    outboxItems.value = Array.isArray(res.data?.items) ? res.data.items : []
    outboxTotal.value = Number(res.data?.total ?? 0)
  } catch {
    outboxError.value = true
    outboxItems.value = []
    outboxTotal.value = 0
  } finally {
    outboxLoading.value = false
  }
}

function onOutboxFilterChange() {
  outboxQuery.page = 1
  fetchOutbox()
}

function onOutboxSizeChange() {
  outboxQuery.page = 1
  fetchOutbox()
}

function outboxStatusLabel(status: string): string {
  return OUTBOX_STATUS_LABELS[status as OutboxStatus] || status
}

function outboxStatusTag(status: string): any {
  const map: Record<string, any> = { queued: 'warning', sent: 'success', failed: 'danger', skipped: 'info' }
  return map[status] || 'info'
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '-'
  return dayjs(value).format('YYYY-MM-DD HH:mm')
}

// ── 智能助手配置 ──
const ai = reactive({
  baseUrl: '',
  model: '',
  enabled: false,
  ready: false,
  timeoutSeconds: 30,
  maxRows: 200,
  hasApiKey: false,
  provider: 'none'
})
const aiLoading = ref(false)
const aiLoadError = ref(false)
const aiSaving = ref(false)

function applyAiConfig(data: AIConfig | undefined) {
  if (!data) return
  ai.baseUrl = data.baseUrl || ''
  ai.model = data.model || ''
  ai.enabled = !!data.enabled
  ai.ready = !!data.ready
  ai.timeoutSeconds = Number(data.timeoutSeconds) || 30
  ai.maxRows = Number(data.maxRows) || 200
  ai.hasApiKey = !!data.hasApiKey
  ai.provider = data.provider || 'none'
}

async function fetchAiConfig() {
  if (!canReadAiConfig.value) return
  aiLoading.value = true
  aiLoadError.value = false
  try {
    const res = await aiApi.getConfig()
    applyAiConfig(res.data)
  } catch {
    // Toast handled by the request interceptor
    aiLoadError.value = true
  } finally {
    aiLoading.value = false
  }
}

async function saveAiConfig() {
  if (aiSaving.value || !canWriteAiConfig.value) return
  aiSaving.value = true
  try {
    // apiKey 不在请求体里：密钥只来自服务端环境变量 AI_API_KEY
    const res = await aiApi.updateConfig({
      baseUrl: ai.baseUrl.trim(),
      model: ai.model.trim(),
      enabled: ai.enabled,
      timeoutSeconds: Number(ai.timeoutSeconds) || 30,
      maxRows: Number(ai.maxRows) || 200
    })
    applyAiConfig(res.data)
    ElMessage.success('智能助手配置已保存')
  } catch {
    // handled by interceptor
  } finally {
    aiSaving.value = false
  }
}

// ── 页签切换：按需加载新页签（无权限时不发请求，避免 403） ──
function onSettingsTabChange(name: string | number) {
  if (name === 'notifications') {
    if (canReadNotifications.value) fetchNotificationSettings()
  } else if (name === 'ai') {
    if (canReadAiConfig.value) fetchAiConfig()
  }
}

// ── Theme switcher ──
function handleSelectTheme(key: string) {
  currentTheme.value = key
  const theme = themeList[key]
  if (!theme) return

  const root = document.documentElement
  root.style.setProperty('--wechat-primary', theme.primary)
  root.style.setProperty('--wechat-bg', theme.bg_color)
  root.style.setProperty('--wechat-bg-secondary', theme.bg_color_secondary || theme.bg_color)
  root.style.setProperty('--wechat-card', theme.card_bg)
  root.style.setProperty('--wechat-text', theme.text_primary)
  root.style.setProperty('--wechat-text-secondary', theme.text_secondary)
  root.style.setProperty('--wechat-border', theme.border_color)
  root.style.setProperty('--wechat-border-light', theme.border_light)
  root.style.setProperty('--wechat-sidebar', theme.sidebar_color)
  root.style.setProperty('--wechat-sidebar-text', theme.sidebar_text)
  root.style.setProperty('--wechat-sidebar-active-bg', theme.sidebar_active_bg)
  root.style.setProperty('--wechat-shadow', '0 2px 8px rgba(0,0,0,0.08)')
  root.style.setProperty('--wechat-shadow-hover', '0 4px 16px rgba(0,0,0,0.12)')
  root.style.setProperty('--el-color-primary', theme.primary)
  root.style.setProperty('--el-bg-color', theme.bg_color)
  root.style.setProperty('--el-bg-color-page', theme.bg_color)
  root.style.setProperty('--el-bg-color-overlay', theme.card_bg)
  root.style.setProperty('--el-text-color-primary', theme.text_primary)
  root.style.setProperty('--el-text-color-regular', theme.text_secondary)
  root.style.setProperty('--el-border-color', theme.border_color)
  root.style.setProperty('--el-fill-color-blank', theme.card_bg)

  root.setAttribute('data-theme', key)
  if (key === 'dark') {
    root.classList.add('dark')
  } else {
    root.classList.remove('dark')
  }
  document.body.style.backgroundColor = theme.bg_color
  localStorage.setItem('app-theme', key)

  ElMessage.success(`已切换到「${theme.name}」`)
}

onMounted(() => {
  fetchSettings()
  if (currentTheme.value && currentTheme.value !== 'default') {
    handleSelectTheme(currentTheme.value)
  }
})

</script>

<style scoped>

/* ── Page Layout ── */
.settings-page {
  max-width: 1280px;
  margin: 0 auto;
  padding: 28px 24px;
}

.page-header {
  margin-bottom: 28px;
}

.page-title {
  font-size: 22px;
  font-weight: 700;
  color: var(--text-primary);
  margin: 0 0 6px;
}

.page-desc {
  font-size: 14px;
  color: var(--text-secondary);
  margin: 0;
}

.settings-grid {
  display: grid;
  grid-template-columns: 1fr 320px;
  gap: 20px;
  align-items: start;
}

/* ── Settings Cards ── */
.settings-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 14px;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
  margin-bottom: 20px;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 18px 22px;
  border-bottom: 1px solid var(--border);
  background: var(--bg-card);
}

.card-title-group {
  display: flex;
  align-items: center;
  gap: 12px;
}

.card-icon {
  width: 40px;
  height: 40px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 20px;
  color: #fff;
}

.site-icon { background: linear-gradient(135deg, #3B82F6, #2563EB); }
.basic-icon { background: linear-gradient(135deg, #FF991A, #FFB84D); }
.theme-icon { background: linear-gradient(135deg, var(--primary), var(--primary-hover, #2563EB)); }

.card-title {
  font-size: 16px;
  font-weight: 600;
  color: var(--text-primary);
  margin: 0;
}

.card-subtitle {
  font-size: 12px;
  color: var(--text-muted);
  margin: 2px 0 0;
}

.card-body {
  padding: 22px;
}

.card-footer {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 10px;
  padding: 14px 22px;
  border-top: 1px solid var(--border);
  background: var(--bg-page);
}

/* ── Upload Zone ── */
.upload-row {
  display: flex;
  gap: 24px;
  margin-bottom: 22px;
}

.upload-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.upload-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-secondary);
  margin-bottom: 8px;
  display: block;
}

.upload-zone {
  width: 200px;
  height: 80px;
  border: 1.5px dashed var(--border);
  border-radius: var(--radius-lg);
  cursor: pointer;
  overflow: hidden;
  position: relative;
  transition: all var(--transition-fast);
  background: var(--bg-page);
}

.upload-zone:hover {
  border-color: var(--primary);
  background: var(--primary-bg);
}

.upload-zone.has-image {
  border-style: solid;
  border-color: var(--primary);
}

.favicon-zone {
  width: 80px;
  height: 80px;
  overflow: hidden;
  border-radius: var(--radius-md);
}

.upload-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  height: 100%;
  gap: 4px;
}

.upload-icon {
  font-size: 22px;
  color: var(--text-muted);
}

.upload-text {
  font-size: 13px;
  color: var(--text-secondary);
  font-weight: 500;
}

.upload-meta {
  margin-top: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.upload-hint {
  font-size: 11px;
  color: var(--text-muted);
  display: flex;
  align-items: center;
  gap: 4px;
}

.hint-tag {
  background: var(--bg-hover);
  color: var(--text-secondary);
  font-size: 10px;
  padding: 1px 5px;
  border-radius: 4px;
  font-weight: 500;
  flex-shrink: 0;
}

.upload-format {
  font-size: 11px;
  color: var(--text-muted);
}

.preview-overlay {
  width: 100%;
  height: 100%;
  position: relative;
  overflow: hidden;
  border-radius: var(--radius-md);
}

.preview-img {
  width: 100%;
  height: 100%;
  object-fit: contain;
  padding: 6px;
}

.favicon-preview {
  object-fit: contain;
  border-radius: var(--radius-sm);
}

/* Logo 侧边栏预览 */
.logo-preview-bar {
  margin-top: 12px;
  border-radius: var(--radius-md);
  overflow: hidden;
  border: 1px solid var(--border);
}

.logo-preview-label {
  font-size: 10px;
  color: var(--text-muted);
  padding: 4px 8px;
  background: var(--bg-page);
  border-bottom: 1px solid var(--border);
}

.logo-preview-sidebar {
  height: 52px;
  background: var(--bg-card);
  display: flex;
  align-items: center;
  padding: 0 12px;
}

.logo-preview-img {
  width: 100%;
  max-height: 36px;
  object-fit: contain;
}

/* Favicon 浏览器标签预览 */
.favicon-preview-bar {
  margin-top: 12px;
  border-radius: var(--radius-md);
  overflow: hidden;
  border: 1px solid var(--border);
}

.browser-tab {
  height: 36px;
  background: var(--bg-card);
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 0 12px;
  border-bottom: 1px solid var(--border);
}

.browser-tab-icon {
  width: 16px;
  height: 16px;
  object-fit: contain;
  flex-shrink: 0;
}

.browser-tab-title {
  font-size: 12px;
  color: var(--text-primary);
  font-weight: 500;
}

.preview-mask {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.45);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 4px;
  opacity: 0;
  transition: opacity 0.2s;
  color: #fff;
  font-size: 12px;
}

.preview-mask .el-icon {
  font-size: 18px;
}

.upload-zone:hover .preview-mask {
  opacity: 1;
}

/* ── Form ── */
.compact-form .el-form-item {
  margin-bottom: 16px;
}

.prefix-input-group {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
}

.prefix-example {
  display: flex;
  align-items: center;
  gap: 8px;
}

.prefix-label {
  font-size: 12px;
  color: var(--text-secondary);
}

.inline-fields {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 0 16px;
}

.switch-row {
  display: flex;
  align-items: center;
  gap: 12px;
}

.switch-desc {
  font-size: 12px;
  color: var(--text-secondary);
}

.backup-days-group {
  display: flex;
  align-items: center;
  gap: 10px;
}

.days-desc {
  font-size: 12px;
  color: var(--text-secondary);
}

/* ── Theme Grid ── */
.theme-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
}

.theme-card {
  border: 2px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
  cursor: pointer;
  transition: all 0.25s;
  position: relative;
}

.theme-card:hover {
  border-color: var(--primary);
  box-shadow: 0 4px 16px rgba(59, 130, 246, 0.15);
  transform: translateY(-2px);
}

.theme-card.active {
  border-color: var(--primary);
  box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
}

.theme-preview {
  height: 100px;
  display: flex;
  overflow: hidden;
}

.preview-sidebar {
  width: 28px;
  flex-shrink: 0;
}

.preview-content {
  flex: 1;
  display: flex;
  flex-direction: column;
}

.preview-header {
  height: 22px;
  display: flex;
  align-items: center;
  padding: 0 8px;
}

.preview-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}

.preview-body {
  flex: 1;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.preview-line {
  height: 6px;
  border-radius: 3px;
  opacity: 0.6;
}

.preview-line.short {
  width: 60%;
}

.theme-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 10px 12px;
  background: var(--bg-page);
}

.theme-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
}

.theme-check {
  color: var(--primary);
  font-size: 16px;
}

.theme-active-tag {
  position: absolute;
  top: 8px;
  right: 8px;
  background: var(--primary);
  color: #fff;
  font-size: 10px;
  font-weight: 600;
  padding: 2px 6px;
  border-radius: 4px;
}

/* ── Preview Sidebar ── */
.settings-sidebar {
  position: sticky;
  top: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.preview-card {
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 14px;
  box-shadow: var(--shadow-sm);
  overflow: hidden;
}

.preview-card-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 12px 16px;
  font-size: 13px;
  font-weight: 600;
  color: var(--text-secondary);
  border-bottom: 1px solid var(--border);
  background: var(--bg-page);
}

/* Login Preview */
.login-preview {
  overflow: hidden;
}

.login-preview-header {
  height: 80px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
}

.login-logo img {
  max-height: 48px;
  max-width: 160px;
  object-fit: contain;
}

.login-logo-text {
  font-size: 18px;
  font-weight: 700;
  color: #fff;
}

.login-preview-body {
  padding: 20px;
  background: var(--bg-card);
}

.login-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 6px;
}

.login-desc {
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 16px;
  line-height: 1.5;
}

.login-form-preview {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.login-input {
  height: 34px;
  background: var(--bg-page);
  border-radius: 6px;
  border: 1px solid var(--border);
  display: flex;
  align-items: center;
  padding: 0 10px;
  gap: 6px;
  font-size: 12px;
  color: var(--text-placeholder);
}

.login-input::before {
  content: '';
  width: 14px;
  height: 14px;
  border: 1.5px solid var(--border-color);
  border-radius: 3px;
  flex-shrink: 0;
}

.login-input:last-of-type::before {
  border-radius: 50%;
}

.login-input-text {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.login-btn {
  height: 36px;
  border-radius: 6px;
  margin-top: 4px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 500;
  color: #fff;
  letter-spacing: 2px;
}

/* Theme Detail Preview */
.theme-detail-preview {
  display: flex;
  height: 180px;
  overflow: hidden;
}

.tdp-sidebar {
  width: 56px;
  flex-shrink: 0;
  padding: 8px 0;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.tdp-nav-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  font-size: 11px;
  cursor: default;
}

.tdp-nav-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}

.tdp-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.tdp-topbar {
  height: 32px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 10px;
  flex-shrink: 0;
}

.tdp-breadcrumb {
  font-size: 11px;
}

.tdp-user {
  width: 20px;
  height: 20px;
  border-radius: 50%;
}

.tdp-content {
  flex: 1;
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.tdp-card {
  border-radius: 6px;
  padding: 10px;
  flex: 1;
}

.tdp-card-title {
  font-size: 12px;
  font-weight: 600;
  margin-bottom: 4px;
}

.tdp-card-meta {
  font-size: 10px;
}

/* ── Animations ── */
.anim-fade-in-up {
  animation: fadeInUp 0.35s ease both;
}

@keyframes fadeInUp {
  from { opacity: 0; transform: translateY(12px); }
  to   { opacity: 1; transform: translateY(0); }
}

/* ── Responsive ── */
@media (max-width: 1024px) {
  .settings-grid {
    grid-template-columns: 1fr;
  }
  .settings-sidebar {
    position: static;
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }
}

@media (max-width: 640px) {
  .settings-page {
    padding: 16px 12px;
  }
  .upload-row {
    flex-direction: column;
  }
  .upload-zone {
    width: 100% !important;
  }
  .inline-fields {
    grid-template-columns: 1fr;
  }
  .settings-sidebar {
    grid-template-columns: 1fr;
  }
  .theme-grid {
    grid-template-columns: 1fr;
  }
}

/* ── Mobile ── */
@media (max-width: 768px) {
  .settings-page { padding: 12px 10px; }
  .settings-grid { grid-template-columns: 1fr; }
  .settings-sidebar { grid-template-columns: 1fr 1fr; gap: 12px; }
  .settings-sidebar .settings-nav-card { padding: 14px 12px; }
}


/* ── New Settings Layout ── */
.settings-page {
  padding: 24px;
  min-height: 100vh;
}
.settings-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 24px;
  gap: 16px;
}
.page-title {
  font-size: 20px;
  font-weight: 600;
  color: var(--text-primary);
  margin: 0 0 4px;
}
.page-desc {
  font-size: 13px;
  color: var(--text-secondary);
  margin: 0;
}
.header-right {
  display: flex;
  gap: 8px;
  flex-shrink: 0;
}
.settings-tabs {
  --el-tabs-header-height: 44px;
}
.settings-tabs :deep(.el-tabs__item) {
  font-size: 14px;
  font-weight: 500;
}
.settings-tabs :deep(.el-tabs__nav-wrap::after) {
  height: 1px;
}
.tab-content {
  display: flex;
  flex-direction: column;
  gap: 16px;
  max-width: 800px;
  margin-top: 8px;
}
.settings-card {
  border-radius: 12px;
  border: 1px solid var(--border);
}
.settings-card :deep(.el-card__header) {
  padding: 14px 20px;
  border-bottom: 1px solid var(--border-light);
  background: transparent;
}
.settings-card :deep(.el-card__body) {
  padding: 20px;
}
.card-header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}
.card-header-icon {
  font-size: 16px;
  color: var(--primary-color, #3B82F6);
}
.settings-form {
  margin: 0;
}
.settings-form :deep(.el-form-item) {
  margin-bottom: 16px;
}
.settings-form :deep(.el-form-item:last-child) {
  margin-bottom: 0;
}
.settings-form :deep(.el-form-item__label) {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
  padding-bottom: 6px !important;
}
.field-hint {
  font-size: 12px;
  color: var(--text-placeholder);
  margin-top: 4px;
  line-height: 1.4;
}
.brand-upload-row {
  display: flex;
  gap: 32px;
  align-items: flex-start;
}
.brand-upload-item {
  flex: 1;
}
.brand-upload-label {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
  margin-bottom: 8px;
}
.brand-upload-box {
  width: 200px;
  height: 80px;
  border: 1.5px dashed var(--border);
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  cursor: pointer;
  transition: border-color 0.2s;
  overflow: hidden;
  background: var(--bg-page);
}
.brand-upload-box:hover {
  border-color: var(--primary-color, #3B82F6);
}
.brand-upload-box--sm {
  width: 64px;
  height: 64px;
}
.brand-placeholder {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  color: var(--text-placeholder);
  font-size: 12px;
}
.brand-preview-img {
  max-width: 100%;
  max-height: 100%;
  object-fit: contain;
}
.brand-favicon-preview {
  width: 40px;
  height: 40px;
  object-fit: contain;
}
.brand-upload-hint {
  font-size: 12px;
  color: var(--text-placeholder);
  margin-top: 6px;
}
.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
}
.switch-label {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
}
.switch-hint {
  font-size: 12px;
  color: var(--text-secondary);
  margin-top: 2px;
}
.theme-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 16px;
}
.theme-card {
  border: 2px solid var(--border);
  border-radius: 10px;
  overflow: hidden;
  cursor: pointer;
  transition: border-color 0.2s, box-shadow 0.2s;
}
.theme-card:hover {
  border-color: var(--primary-color, #3B82F6);
  box-shadow: 0 4px 12px rgba(0,0,0,0.08);
}
.theme-card.active {
  border-color: var(--primary-color, #3B82F6);
}
.theme-preview {
  display: flex;
  height: 100px;
}
.preview-sidebar {
  width: 28px;
  flex-shrink: 0;
}
.preview-content {
  flex: 1;
  display: flex;
  flex-direction: column;
}
.preview-header {
  height: 20px;
  display: flex;
  align-items: center;
  padding: 0 6px;
  gap: 4px;
}
.preview-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
}
.preview-body {
  flex: 1;
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.preview-line {
  height: 4px;
  border-radius: 2px;
  opacity: 0.6;
}
.preview-line.short {
  width: 60%;
}
.theme-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  background: var(--bg-page);
}
.theme-name {
  font-size: 13px;
  font-weight: 500;
  color: var(--text-primary);
}
.theme-tip {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 12px;
  color: var(--text-secondary);
  margin-top: 12px;
  padding: 8px 12px;
  background: var(--bg-page);
  border-radius: 6px;
}
.inline-login-preview {
  width: 100%;
  max-width: 360px;
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 4px 16px rgba(0,0,0,0.06);
}
.ilp-logo-area {
  height: 72px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0 20px;
}
.ilp-logo {
  max-height: 48px;
  max-width: 160px;
  object-fit: contain;
}
.ilp-logo-text {
  font-size: 18px;
  font-weight: 700;
  color: #fff;
}
.ilp-body {
  background: var(--card-bg);
  padding: 20px;
}
.ilp-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 4px;
}
.ilp-desc {
  font-size: 12px;
  color: var(--text-secondary);
  margin-bottom: 14px;
  line-height: 1.5;
}
.ilp-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.ilp-input {
  height: 32px;
  background: var(--bg-page);
  border: 1px solid var(--border);
  border-radius: 6px;
  display: flex;
  align-items: center;
  padding: 0 10px;
  font-size: 12px;
  color: var(--text-placeholder);
}
.ilp-btn {
  height: 34px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 500;
  color: #fff;
  letter-spacing: 2px;
  margin-top: 4px;
}
.ilp-footer {
  font-size: 11px;
  color: var(--text-placeholder);
  text-align: center;
  margin-top: 14px;
}
.form-actions {
  display: flex;
  justify-content: flex-end;
  gap: 12px;
  padding: 8px 0;
}
.drawer-preview {
  border: 1px solid var(--border);
  border-radius: 12px;
  overflow: hidden;
  box-shadow: 0 4px 16px rgba(0,0,0,0.06);
}
.dp-header {
  height: 72px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 0 20px;
}
.dp-logo {
  max-height: 48px;
  max-width: 160px;
  object-fit: contain;
}
.dp-logo-text {
  font-size: 18px;
  font-weight: 700;
  color: #fff;
}
.dp-body {
  background: var(--card-bg);
  padding: 20px;
}
.dp-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
  margin-bottom: 4px;
}
.dp-desc {
  font-size: 12px;
  color: var(--text-secondary);
  margin-bottom: 14px;
  line-height: 1.5;
}
.dp-form {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.dp-input {
  height: 32px;
  background: var(--bg-page);
  border: 1px solid var(--border);
  border-radius: 6px;
  display: flex;
  align-items: center;
  padding: 0 10px;
  font-size: 12px;
  color: var(--text-placeholder);
}
.dp-btn {
  height: 34px;
  border-radius: 6px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 13px;
  font-weight: 500;
  color: #fff;
  letter-spacing: 2px;
  margin-top: 4px;
}
.dp-footer {
  font-size: 11px;
  color: var(--text-placeholder);
  text-align: center;
  padding: 14px 20px;
  border-top: 1px solid var(--border-light);
}
.theme-detail-preview {
  display: flex;
  height: 260px;
  border-radius: 10px;
  overflow: hidden;
  border: 1px solid var(--border);
}
.tdp-sidebar {
  width: 56px;
  flex-shrink: 0;
  padding: 8px 0;
}
.tdp-nav-item {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 6px 8px;
  font-size: 11px;
}
.tdp-nav-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  flex-shrink: 0;
}
.tdp-main {
  flex: 1;
  display: flex;
  flex-direction: column;
}
.tdp-topbar {
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 12px;
}
.tdp-breadcrumb {
  font-size: 11px;
}
.tdp-user {
  width: 20px;
  height: 20px;
  border-radius: 50%;
}
.tdp-content {
  flex: 1;
  overflow: hidden;
}

/* ── 邮件通知 / 智能助手 页签 ── */
.perm-alert {
  margin-bottom: 16px;
}

.card-header-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  margin-left: auto;
}

/* 卡片头部只有一个「刷新」按钮时把它推到右侧（不影响已有页签的卡头） */
.settings-card .card-header > .el-button {
  margin-left: auto;
}

.event-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 22px;
  border-bottom: 1px solid var(--border);
}

.event-row:last-child {
  border-bottom: none;
}

.event-info {
  min-width: 0;
}

.event-label {
  font-size: 14px;
  font-weight: 500;
  color: var(--text-primary);
}

.event-key {
  font-size: 12px;
  color: var(--text-muted);
  margin-top: 2px;
  word-break: break-all;
}

.empty-hint {
  padding: 14px 22px;
  font-size: 13px;
  color: var(--text-muted);
}

.secret-status {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.secret-status code,
.event-key code {
  font-family: 'Courier New', monospace;
  font-size: 12px;
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: 4px;
  padding: 1px 5px;
  word-break: break-all;
}

.inline-action-row {
  display: flex;
  gap: 10px;
  align-items: center;
  flex-wrap: wrap;
  width: 100%;
}

.inline-action-row .el-input {
  flex: 1;
  min-width: 200px;
}

.result-alert {
  margin: 0 22px 18px;
  width: auto;
}

.result-detail {
  font-size: 12px;
  margin-top: 4px;
  word-break: break-all;
}

.digest-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  padding: 4px 22px 16px;
}

.outbox-pagination {
  display: flex;
  justify-content: flex-end;
  margin-top: 12px;
  padding: 0 22px 16px;
}

.capability-list {
  margin: 0;
  padding: 14px 22px 18px 38px;
  font-size: 13px;
  line-height: 1.9;
  color: var(--text-secondary);
}

.capability-list li {
  margin-bottom: 2px;
}

@media (max-width: 768px) {
  .card-header {
    flex-wrap: wrap;
    gap: 8px;
  }
  .card-header-actions {
    width: 100%;
  }
  .card-header-actions .el-select {
    flex: 1;
    min-width: 0;
  }
  .event-row {
    padding: 10px 14px;
  }
  .empty-hint {
    padding: 12px 14px;
  }
  .result-alert {
    margin: 0 14px 14px;
  }
  .digest-row {
    padding: 4px 14px 14px;
  }
  .outbox-pagination {
    justify-content: center;
    padding: 0 14px 14px;
  }
  .capability-list {
    padding: 12px 14px 14px 30px;
  }
  .inline-action-row .el-input {
    min-width: 0;
  }
  .inline-action-row .el-button {
    width: 100%;
  }
}

</style>
