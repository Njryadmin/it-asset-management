<template>
  <div class="asset-detail-page page-container">
    <!-- Top Bar -->
    <div class="top-bar">
      <el-button @click="$router.back()">
        <el-icon><ArrowLeft /></el-icon>
        返回
      </el-button>
      <el-button v-if="has('assets:write') && !loadError" type="primary" :disabled="loading || !asset.id" @click="openEditDialog">
        <el-icon><Edit /></el-icon>
        编辑
      </el-button>
    </div>

    <!-- Load failure: keep a retry path instead of a blank page -->
    <el-card v-if="loadError" class="info-card">
      <el-empty description="加载资产信息失败">
        <el-button type="primary" @click="retryLoad">重试</el-button>
      </el-empty>
    </el-card>

    <div v-else v-loading="loading" class="detail-body anim-fade-in-up">
      <!-- 顶部基本信息卡 -->
      <el-card class="info-card hero-card">
        <div class="hero-header">
          <div class="hero-title">
            <h2 class="asset-name">{{ dash(asset.name) }}</h2>
            <el-tag :type="statusTagType(asset.status)" size="small">{{ statusLabel(asset.status) }}</el-tag>
          </div>
          <span class="hero-code">资产编号：{{ dash(asset.assetCode) }}</span>
        </div>
        <div class="info-grid">
          <div class="info-item">
            <span class="info-label">分类</span>
            <span class="info-value">{{ asset.categoryName || getCategoryName(asset.categoryId) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">部门</span>
            <span class="info-value">{{ asset.departmentName || getDepartmentName(asset.departmentId) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">使用人</span>
            <span class="info-value">{{ assignedUserDisplay }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">位置</span>
            <span class="info-value">{{ dash(asset.location || asset.region) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">购入日期</span>
            <span class="info-value">{{ formatDate(asset.purchaseDate) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">购入价格</span>
            <span class="info-value">{{ formatMoney(asset.purchasePrice) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">保修到期</span>
            <span class="info-value">{{ formatDate(asset.warrantyExpireDate) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">供应商</span>
            <span class="info-value">{{ supplierDisplay }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">折旧方法</span>
            <span class="info-value">{{ depreciationMethodLabel(asset.depreciationMethod) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">折旧年限</span>
            <span class="info-value">{{ asset.depreciationYears != null ? `${asset.depreciationYears} 年` : '—' }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">残值率</span>
            <span class="info-value">{{ formatPercent(asset.salvageRate) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">采购申请</span>
            <span class="info-value">
              <router-link
                v-if="asset.purchaseRequestId"
                :to="{ path: '/purchases', query: { id: String(asset.purchaseRequestId) } }"
                class="purchase-link"
              >
                查看采购申请 #{{ asset.purchaseRequestId }}
              </router-link>
              <span v-else>—</span>
            </span>
          </div>
          <div class="info-item">
            <span class="info-label">领用时间</span>
            <span class="info-value">{{ formatDateTime(asset.assignedAt) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">最近盘点</span>
            <span class="info-value">{{ formatDateTime(asset.lastStocktakeAt) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">报废时间</span>
            <span class="info-value">{{ formatDateTime(asset.scrappedAt) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">品牌 / 型号</span>
            <span class="info-value">{{ joinOrDash([asset.brand, asset.model]) }}</span>
          </div>
          <div class="info-item">
            <span class="info-label">序列号</span>
            <span class="info-value">{{ dash(asset.serialNumber) }}</span>
          </div>
          <div class="info-item info-item--full">
            <span class="info-label">备注</span>
            <span class="info-value">{{ dash(asset.description) }}</span>
          </div>
        </div>
      </el-card>

      <!-- 360 视图页签 -->
      <el-card class="tabs-card">
        <el-tabs v-model="activeTab">
          <!-- 时间线 -->
          <el-tab-pane label="时间线" name="timeline">
            <div v-loading="timelineLoading" class="tab-body">
              <el-empty
                v-if="!timelineLoading && timelineItems.length === 0"
                description="暂无生命周期记录"
                :image-size="70"
              />
              <template v-else>
                <el-timeline class="timeline">
                  <el-timeline-item
                    v-for="item in visibleTimelineItems"
                    :key="item.key"
                    :type="item.tagType"
                    :timestamp="item.timeText"
                    placement="top"
                  >
                    <div class="timeline-head">
                      <el-tag size="small" :type="item.tagType">{{ item.typeLabel }}</el-tag>
                      <span class="timeline-summary">{{ item.summary }}</span>
                    </div>
                    <div class="timeline-meta">操作人：{{ item.operator }}</div>
                  </el-timeline-item>
                </el-timeline>
                <div v-if="timelineItems.length > visibleTimelineItems.length" class="timeline-more">
                  <el-button link type="primary" @click="loadMoreTimeline">
                    加载更多（已显示 {{ visibleTimelineItems.length }} / {{ timelineItems.length }} 条）
                  </el-button>
                </div>
                <div v-if="timelinePartialError" class="tab-hint">部分记录因权限或接口异常未能加载。</div>
              </template>
            </div>
          </el-tab-pane>

          <!-- 维保 -->
          <el-tab-pane label="维保" name="maintenance">
            <div class="tab-toolbar">
              <el-button
                v-if="has('maintenance:write')"
                type="primary"
                size="small"
                @click="openMaintenanceDialog()"
              >
                <el-icon><Plus /></el-icon>
                新增维保记录
              </el-button>
            </div>
            <div v-loading="maintenanceLoading" class="tab-body">
              <el-empty v-if="!canViewMaintenance" description="无权限查看维保记录" :image-size="70" />
              <template v-else>
                <el-table v-if="maintenanceLogs.length > 0" :data="maintenanceLogs" style="width: 100%" size="small">
                  <el-table-column prop="maintenanceDate" label="维保日期" width="110">
                    <template #default="{ row }">
                      {{ formatDate(row.maintenanceDate) }}
                    </template>
                  </el-table-column>
                  <el-table-column prop="maintenanceType" label="类型" width="90">
                    <template #default="{ row }">
                      <el-tag size="small" :type="maintenanceTypeTagType(row.maintenanceType)">
                        {{ maintenanceTypeLabel(row.maintenanceType) }}
                      </el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="vendor" label="供应商" min-width="110" show-overflow-tooltip>
                    <template #default="{ row }">{{ dash(row.vendor) }}</template>
                  </el-table-column>
                  <el-table-column prop="cost" label="费用" width="110">
                    <template #default="{ row }">{{ formatMoney(row.cost) }}</template>
                  </el-table-column>
                  <el-table-column prop="nextMaintenanceDate" label="下次维保" width="110">
                    <template #default="{ row }">{{ formatDate(row.nextMaintenanceDate) }}</template>
                  </el-table-column>
                  <el-table-column prop="description" label="备注" min-width="140" show-overflow-tooltip>
                    <template #default="{ row }">{{ dash(row.description) }}</template>
                  </el-table-column>
                  <el-table-column v-if="has('maintenance:write')" label="操作" width="130" fixed="right">
                    <template #default="{ row }">
                      <el-button link type="primary" size="small" @click="openMaintenanceDialog(row)">编辑</el-button>
                      <el-button
                        link
                        type="danger"
                        size="small"
                        :loading="maintenanceDeletingId === row.id"
                        :disabled="maintenanceDeletingId !== null"
                        @click="deleteMaintenanceLog(row.id)"
                      >删除</el-button>
                    </template>
                  </el-table-column>
                </el-table>
                <el-empty v-else-if="!maintenanceLoading" description="暂无维保记录" :image-size="70" />
                <div v-if="maintenanceTotal > 0" class="pagination-wrapper">
                  <el-pagination
                    v-model:current-page="maintenanceParams.page"
                    v-model:page-size="maintenanceParams.page_size"
                    :total="maintenanceTotal"
                    :page-sizes="[10, 20, 50]"
                    layout="total, sizes, prev, pager, next"
                    @size-change="onMaintenanceSizeChange"
                    @current-change="fetchMaintenanceLogs"
                  />
                </div>
              </template>
            </div>
          </el-tab-pane>

          <!-- 领用与调拨 -->
          <el-tab-pane label="领用与调拨" name="transfers">
            <div v-loading="transfersLoading" class="tab-body">
              <el-empty v-if="!canViewTransfers" description="无权限查看领用与调拨记录" :image-size="70" />
              <template v-else>
                <el-table v-if="transfers.length > 0" :data="transfers" style="width: 100%" size="small">
                  <el-table-column prop="transferType" label="类型" width="80">
                    <template #default="{ row }">
                      <el-tag size="small" :type="transferTagType(row.transferType)">
                        {{ transferTypeLabel(row.transferType) }}
                      </el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column label="使用人" min-width="130" show-overflow-tooltip>
                    <template #default="{ row }">{{ transferUserText(row) }}</template>
                  </el-table-column>
                  <el-table-column label="部门" min-width="130" show-overflow-tooltip>
                    <template #default="{ row }">{{ transferDeptText(row) }}</template>
                  </el-table-column>
                  <el-table-column label="预计归还日" width="170">
                    <template #default="{ row }">
                      <template v-if="row.expectedReturnDate">
                        <span :class="{ 'overdue-text': isOverdue(row) }">
                          {{ formatDate(row.expectedReturnDate) }}
                        </span>
                        <el-tag v-if="isOverdue(row)" type="danger" size="small" class="overdue-tag">
                          逾期 {{ overdueDays(row) }} 天
                        </el-tag>
                      </template>
                      <span v-else>—</span>
                    </template>
                  </el-table-column>
                  <el-table-column label="实际归还时间" width="150">
                    <template #default="{ row }">
                      <span v-if="row.returnedAt">{{ formatDateTime(row.returnedAt) }}</span>
                      <span v-else-if="isOverdue(row)" class="overdue-text">未归还</span>
                      <span v-else>—</span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="reason" label="原因" min-width="130" show-overflow-tooltip>
                    <template #default="{ row }">{{ dash(row.reason) }}</template>
                  </el-table-column>
                  <el-table-column prop="operatorName" label="操作人" width="100">
                    <template #default="{ row }">{{ dash(row.operatorName) }}</template>
                  </el-table-column>
                  <el-table-column prop="createdAt" label="时间" width="150">
                    <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
                  </el-table-column>
                </el-table>
                <el-empty v-else-if="!transfersLoading" description="暂无领用与调拨记录" :image-size="70" />
              </template>
            </div>
          </el-tab-pane>

          <!-- 折旧 -->
          <el-tab-pane label="折旧" name="depreciation">
            <div class="tab-toolbar">
              <el-button
                v-if="canWriteDepreciation"
                type="primary"
                size="small"
                :disabled="snapshotSubmitting"
                @click="openSnapshotDialog"
              >
                <el-icon><Refresh /></el-icon>
                生成折旧快照
              </el-button>
            </div>
            <div v-loading="depreciationLoading" class="tab-body">
              <el-empty v-if="!canViewDepreciation" description="无权限查看折旧信息" :image-size="70" />
              <el-empty
                v-else-if="!depreciationLoading && !depreciation"
                :description="depreciationError || '暂无折旧数据'"
                :image-size="70"
              />
              <template v-else-if="depreciation">
                <el-descriptions :column="2" border size="small" class="depreciation-desc">
                  <el-descriptions-item label="计算日期">{{ formatDate(depreciation.asOfDate) }}</el-descriptions-item>
                  <el-descriptions-item label="折旧方法">{{ depreciationMethodLabel(depreciation.method) }}</el-descriptions-item>
                  <el-descriptions-item label="购入原值">{{ formatMoney(depreciation.originalValue) }}</el-descriptions-item>
                  <el-descriptions-item label="当前净值">{{ formatMoney(depreciation.currentValue) }}</el-descriptions-item>
                  <el-descriptions-item label="累计折旧">{{ formatMoney(depreciation.accumulatedDepreciation) }}</el-descriptions-item>
                  <el-descriptions-item label="年折旧额">{{ formatMoney(depreciation.annualDepreciation) }}</el-descriptions-item>
                  <el-descriptions-item label="折旧率">{{ formatPercent(depreciation.depreciationRate) }}</el-descriptions-item>
                  <el-descriptions-item label="净值率">{{ formatPercent(depreciation.netValueRate) }}</el-descriptions-item>
                  <el-descriptions-item label="已使用年限">{{ formatYears(depreciation.usedYears) }}</el-descriptions-item>
                  <el-descriptions-item label="剩余年限">{{ formatYears(depreciation.remainingYears) }}</el-descriptions-item>
                  <el-descriptions-item label="残值">{{ formatMoney(depreciation.salvageValue) }}</el-descriptions-item>
                  <el-descriptions-item label="折旧年限">
                    {{ depreciation.depreciationYears != null ? `${depreciation.depreciationYears} 年` : '—' }}
                  </el-descriptions-item>
                </el-descriptions>
                <div class="tab-hint">折旧按当前日期实时计算；「生成折旧快照」会冻结所选期间内全部可见资产的折旧结果。</div>
              </template>
            </div>
          </el-tab-pane>

          <!-- 附件 -->
          <el-tab-pane label="附件" name="attachments">
            <div class="tab-toolbar">
              <template v-if="canWriteAttachments">
                <el-select v-model="attachmentKind" size="small" class="kind-select" placeholder="附件类型">
                  <el-option
                    v-for="opt in attachmentKindOptions"
                    :key="opt.value"
                    :label="opt.label"
                    :value="opt.value"
                  />
                </el-select>
                <el-upload
                  ref="attachmentUploadRef"
                  :http-request="handleAttachmentUpload"
                  :before-upload="beforeAttachmentUpload"
                  :show-file-list="false"
                  :disabled="uploading"
                  :accept="ATTACHMENT_ACCEPT"
                >
                  <el-button type="primary" size="small" :loading="uploading" :disabled="uploading">
                    <el-icon><Upload /></el-icon>
                    {{ uploading ? '上传中...' : '上传附件' }}
                  </el-button>
                </el-upload>
              </template>
            </div>
            <div v-loading="attachmentsLoading" class="tab-body">
              <el-empty v-if="!canViewAttachments" description="无权限查看附件" :image-size="70" />
              <template v-else>
                <el-table v-if="attachments.length > 0" :data="attachments" style="width: 100%" size="small">
                  <el-table-column prop="originalName" label="文件名" min-width="180" show-overflow-tooltip>
                    <template #default="{ row }">{{ dash(row.originalName) }}</template>
                  </el-table-column>
                  <el-table-column prop="kind" label="类型" width="100">
                    <template #default="{ row }">{{ attachmentKindLabel(row.kind) }}</template>
                  </el-table-column>
                  <el-table-column prop="sizeBytes" label="大小" width="100">
                    <template #default="{ row }">{{ formatFileSize(row.sizeBytes) }}</template>
                  </el-table-column>
                  <el-table-column prop="createdAt" label="上传时间" width="150">
                    <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
                  </el-table-column>
                  <el-table-column label="操作" width="130" fixed="right">
                    <template #default="{ row }">
                      <el-button
                        link
                        type="primary"
                        size="small"
                        :loading="downloadingId === row.id"
                        :disabled="downloadingId !== null && downloadingId !== row.id"
                        @click="downloadAttachment(row)"
                      >下载</el-button>
                      <el-button
                        v-if="canWriteAttachments"
                        link
                        type="danger"
                        size="small"
                        :loading="deletingAttachmentId === row.id"
                        :disabled="deletingAttachmentId !== null && deletingAttachmentId !== row.id"
                        @click="deleteAttachment(row)"
                      >删除</el-button>
                    </template>
                  </el-table-column>
                </el-table>
                <el-empty v-else-if="!attachmentsLoading" description="暂无附件" :image-size="70" />
              </template>
            </div>
          </el-tab-pane>

          <!-- 操作日志 -->
          <el-tab-pane label="操作日志" name="log">
            <div v-loading="auditLoading" class="tab-body">
              <el-empty v-if="!canViewAudit" description="无权限查看操作日志" :image-size="70" />
              <template v-else>
                <el-table v-if="auditLogs.length > 0" :data="auditLogs" style="width: 100%" size="small">
                  <el-table-column prop="createdAt" label="时间" width="150">
                    <template #default="{ row }">{{ formatDateTime(row.createdAt) }}</template>
                  </el-table-column>
                  <el-table-column prop="action" label="动作" width="100">
                    <template #default="{ row }">
                      <el-tag size="small" type="info" effect="plain">{{ actionLabel(row.action) }}</el-tag>
                    </template>
                  </el-table-column>
                  <el-table-column prop="actorName" label="操作人" width="110">
                    <template #default="{ row }">{{ dash(row.actorName) }}</template>
                  </el-table-column>
                  <el-table-column prop="changeSummary" label="摘要" min-width="200" show-overflow-tooltip>
                    <template #default="{ row }">{{ dash(row.changeSummary) }}</template>
                  </el-table-column>
                </el-table>
                <el-empty v-else-if="!auditLoading" description="暂无操作日志" :image-size="70" />
                <div v-if="auditTotal > 0" class="pagination-wrapper">
                  <el-pagination
                    v-model:current-page="auditParams.page"
                    v-model:page-size="auditParams.page_size"
                    :total="auditTotal"
                    :page-sizes="[10, 20, 50]"
                    layout="total, sizes, prev, pager, next"
                    @size-change="onAuditSizeChange"
                    @current-change="fetchAuditLogs"
                  />
                </div>
              </template>
            </div>
          </el-tab-pane>
        </el-tabs>
      </el-card>
    </div>

    <!-- 编辑资产 Dialog -->
    <el-dialog
      v-model="editDialogVisible"
      title="编辑资产"
      width="min(92vw, 560px)"
      :close-on-click-modal="!saving"
      :close-on-press-escape="!saving"
      :show-close="!saving"
    >
      <el-form label-width="96px" class="edit-form">
        <el-form-item label="资产编号">
          <el-input v-model="form.asset_code" />
        </el-form-item>
        <el-form-item label="资产名称">
          <el-input v-model="form.name" />
        </el-form-item>
        <el-form-item label="分类">
          <el-select v-model="form.category_id" style="width: 100%">
            <el-option v-for="cat in flatCategories" :key="cat.id" :label="cat.name" :value="cat.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select
            v-model="form.status"
            :loading="transitionsLoading"
            :disabled="statusLocked"
            style="width: 100%"
          >
            <el-option
              v-for="opt in statusOptions"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
              :disabled="opt.disabled"
            />
          </el-select>
          <div class="form-hint" :class="{ 'form-hint--warning': statusLocked }">{{ statusHint }}</div>
        </el-form-item>
        <el-form-item label="品牌">
          <el-input v-model="form.brand" />
        </el-form-item>
        <el-form-item label="型号">
          <el-input v-model="form.model" />
        </el-form-item>
        <el-form-item label="序列号">
          <el-input v-model="form.serial_number" />
        </el-form-item>
        <el-form-item label="购入日期">
          <el-date-picker v-model="form.purchase_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="保修期至">
          <el-date-picker v-model="form.warranty_expire_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="部门">
          <el-select v-model="form.department_id" clearable style="width: 100%">
            <el-option v-for="dept in flatDepartments" :key="dept.id" :label="dept.name" :value="dept.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="使用人">
          <el-select
            v-model="form.assigned_to"
            placeholder="输入姓名搜索使用人"
            clearable
            filterable
            remote
            :remote-method="searchUsers"
            :loading="userLoading"
            :disabled="!canReadUsers"
            style="width: 100%"
          >
            <el-option
              v-for="user in assignedUserOptions"
              :key="user.id"
              :label="userLabel(user)"
              :value="user.id"
            />
          </el-select>
          <div v-if="!canReadUsers" class="form-hint">当前账号没有用户列表查看权限，无法修改使用人</div>
        </el-form-item>
        <el-form-item label="位置">
          <el-input v-model="form.location" />
        </el-form-item>
        <el-form-item label="地区">
          <el-input v-model="form.region" />
        </el-form-item>
        <el-form-item label="购入价格">
          <el-input-number v-model="form.purchase_price" :min="0" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="saving" @click="editDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" :disabled="saving" @click="saveAsset">保存</el-button>
      </template>
    </el-dialog>

    <!-- 维保记录 Dialog -->
    <el-dialog
      v-model="maintenanceDialogVisible"
      :title="editingMaintenanceLog ? '编辑维保记录' : '新增维保记录'"
      width="min(92vw, 500px)"
      :close-on-click-modal="!maintenanceSaving"
    >
      <el-form ref="maintenanceFormRef" :model="maintenanceForm" label-width="100px">
        <el-form-item label="维保日期" prop="maintenance_date">
          <el-date-picker v-model="maintenanceForm.maintenance_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="维保类型" prop="maintenance_type">
          <el-select v-model="maintenanceForm.maintenance_type" placeholder="请选择维保类型" style="width: 100%">
            <el-option
              v-for="opt in MAINTENANCE_TYPE_OPTIONS"
              :key="opt.value"
              :label="opt.label"
              :value="opt.value"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="供应商">
          <el-input v-model="maintenanceForm.vendor" />
        </el-form-item>
        <el-form-item label="费用">
          <el-input-number v-model="maintenanceForm.cost" :min="0" :precision="2" style="width: 100%" />
        </el-form-item>
        <el-form-item label="下次维保日期">
          <el-date-picker v-model="maintenanceForm.next_maintenance_date" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="maintenanceForm.description" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button :disabled="maintenanceSaving" @click="maintenanceDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="maintenanceSaving" :disabled="maintenanceSaving" @click="saveMaintenanceLog">保存</el-button>
      </template>
    </el-dialog>

    <!-- 生成折旧快照 Dialog -->
    <el-dialog
      v-model="snapshotDialogVisible"
      title="生成折旧快照"
      width="min(92vw, 420px)"
      :close-on-click-modal="!snapshotSubmitting"
    >
      <el-form label-width="72px">
        <el-form-item label="期间">
          <el-date-picker
            v-model="snapshotPeriod"
            type="month"
            format="YYYY-MM"
            value-format="YYYY-MM"
            placeholder="选择期间"
            style="width: 100%"
          />
        </el-form-item>
      </el-form>
      <div class="form-hint">
        将按所选期间的最后一天，为全部可见资产冻结折旧结果（同一期间重复生成会覆盖原快照）。
      </div>
      <template #footer>
        <el-button :disabled="snapshotSubmitting" @click="snapshotDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="snapshotSubmitting" :disabled="snapshotSubmitting" @click="submitSnapshot">生成</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { ref, reactive, computed, onMounted, watch, onBeforeUnmount } from 'vue'
import { useRoute } from 'vue-router'
import { useAssetStore } from '@/stores/assets'
import { usePermissions } from '@/composables/usePermissions'
import { assetsApi, maintenanceApi, type MaintenanceLog } from '@/api/assets'
import { auditApi, type AuditLogItem } from '@/api/auditApi'
import {
  assetTransfersApi,
  TRANSFER_TYPE_LABELS,
  type AssetTransferLogItem,
  type TransferType
} from '@/api/assetTransfers'
import {
  assetStatusApi,
  attachmentsApi,
  ATTACHMENT_KIND_LABELS,
  depreciationSnapshotsApi,
  type AttachmentKind,
  type AssetAttachmentItem
} from '@/api/lifecycle'
import { depreciationApi, type DepreciationItem } from '@/api/depreciation'
import {
  MAINTENANCE_TYPE_OPTIONS,
  maintenanceTypeLabel,
  maintenanceTypeTagType
} from '@/views/maintenance/AssetMaintenance.vue'
import { usersApi } from '@/api/users'
import type { Asset, User } from '@/types'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadInstance, UploadRequestOptions } from 'element-plus'
import { ATTACHMENT_ACCEPT, ATTACHMENT_EXTS, ATTACHMENT_MAX_SIZE, validateUploadFile } from '@/utils/upload'
import dayjs from 'dayjs'

/** 详情接口返回的扩展字段（列表接口后续也会补齐 *_name 字段） */
interface AssetDetail extends Asset {
  purchaseRequestId?: number | null
  assignedAt?: string | null
  lastStocktakeAt?: string | null
  scrappedAt?: string | null
  departmentName?: string | null
  categoryName?: string | null
  supplierName?: string | null
}

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'

const route = useRoute()
const assetStore = useAssetStore()
const { has } = usePermissions()

const loading = ref(false)
const loadError = ref(false)
const saving = ref(false)
const activeTab = ref('timeline')
const asset = ref<AssetDetail>({} as AssetDetail)
const assetId = computed(() => Number(route.params.id))

// ───────────────────────── 权限 ─────────────────────────

const canViewAudit = computed(() => has('audit:read'))
const canViewMaintenance = computed(() => has('maintenance:read'))
const canViewTransfers = computed(() => has('transfers:read'))
const canViewDepreciation = computed(() => has('depreciation:read'))
const canWriteDepreciation = computed(() => has('depreciation:write'))
const canViewAttachments = computed(() => has('attachments:read'))
const canWriteAttachments = computed(() => has('attachments:write'))
const canReadUsers = computed(() => has('users:read'))

// ───────────────────────── 通用格式化 ─────────────────────────

function dash(value: unknown): string {
  if (value === null || value === undefined) return '—'
  const text = String(value).trim()
  return text === '' ? '—' : text
}

function joinOrDash(values: Array<string | null | undefined>): string {
  const parts = values.map(v => (v == null ? '' : String(v).trim())).filter(Boolean)
  return parts.length > 0 ? parts.join(' / ') : '—'
}

function formatDate(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD') : '—'
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return '—'
  const d = dayjs(value)
  return d.isValid() ? d.format('YYYY-MM-DD HH:mm') : '—'
}

function formatMoney(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const num = Number(value)
  if (Number.isNaN(num)) return '—'
  return `¥${num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

function formatPercent(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const num = Number(value)
  if (Number.isNaN(num)) return '—'
  return `${num.toFixed(2)}%`
}

function formatYears(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === '') return '—'
  const num = Number(value)
  if (Number.isNaN(num)) return '—'
  return `${num.toFixed(2)} 年`
}

function formatFileSize(size: number | string | null | undefined): string {
  if (size === null || size === undefined || size === '') return '—'
  const bytes = Number(size)
  if (Number.isNaN(bytes)) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function timeOf(value: string | null | undefined): number {
  if (!value) return 0
  const t = dayjs(value).valueOf()
  return Number.isNaN(t) ? 0 : t
}

// ───────────────────────── 状态机（编辑用） ─────────────────────────

const FALLBACK_STATUS_LABELS: Record<string, string> = {
  in_use: '使用中',
  idle: '闲置',
  maintenance: '维护中',
  retired: '已退役',
  scrapped: '已报废'
}

const transitionsMap = ref<Record<string, string[]>>({})
const statusLabelMap = ref<Record<string, string>>({})
const transitionsLoading = ref(false)
const transitionsLoaded = ref(false)
const transitionsError = ref(false)
/** 后端返回的原始状态（编辑时的「当前状态」） */
const currentStatus = ref('')

function statusLabel(status: string): string {
  return statusLabelMap.value[status] || FALLBACK_STATUS_LABELS[status] || dash(status)
}

function statusTagType(status: string): TagType {
  const map: Record<string, TagType> = {
    in_use: 'success',
    idle: 'info',
    maintenance: 'warning',
    retired: 'danger',
    scrapped: 'info'
  }
  return map[status] || 'info'
}

function actionLabel(action: string): string {
  const map: Record<string, string> = {
    CREATE: '创建',
    UPDATE: '更新',
    DELETE: '删除',
    APPROVE: '审批通过',
    REJECT: '审批拒绝',
    GENERATE: '生成'
  }
  return map[action] || dash(action)
}

const DEPRECIATION_METHOD_LABELS: Record<string, string> = {
  'straight-line': '直线法',
  'declining-balance': '双倍余额递减法',
  // 历史数据里出现过的旧写法
  'double-declining': '双倍余额递减法'
}

function depreciationMethodLabel(method: string | null | undefined): string {
  if (!method) return '—'
  return DEPRECIATION_METHOD_LABELS[method] || method
}

async function loadTransitions() {
  transitionsLoading.value = true
  transitionsError.value = false
  try {
    const res = await assetStatusApi.getTransitions()
    const map: Record<string, string[]> = {}
    for (const t of res.data.transitions || []) {
      map[t.from] = Array.isArray(t.to) ? t.to : []
    }
    const labels: Record<string, string> = {}
    for (const l of res.data.labels || []) {
      labels[l.value] = l.label
    }
    transitionsMap.value = map
    statusLabelMap.value = labels
  } catch {
    // 兜底：只允许保留当前状态
    transitionsError.value = true
  } finally {
    transitionsLoading.value = false
    transitionsLoaded.value = true
  }
}

/** 已报废资产的状态只能由报废处置流程变更 */
const statusLocked = computed(() => currentStatus.value === 'scrapped')

const statusOptions = computed<Array<{ value: string; label: string; disabled?: boolean }>>(() => {
  const cur = currentStatus.value
  if (!cur) return []
  if (cur === 'scrapped') {
    return [{ value: 'scrapped', label: statusLabel(cur), disabled: true }]
  }
  const options: Array<{ value: string; label: string; disabled?: boolean }> = [
    { value: cur, label: `${statusLabel(cur)}（当前）` }
  ]
  if (transitionsError.value) return options
  // 永远不提供「已报废」：只有报废处置完成才会置 scrapped
  const targets = (transitionsMap.value[cur] || []).filter(v => v !== 'scrapped')
  for (const t of targets) {
    options.push({ value: t, label: statusLabel(t) })
  }
  return options
})

const statusHint = computed(() => {
  if (statusLocked.value) return '已报废资产的状态只能由报废处置流程变更'
  if (transitionsError.value) {
    return '状态流转规则加载失败，当前仅可保留原状态，请刷新页面后重试。'
  }
  return '状态流转规则：闲置 / 使用中 可转为 使用中、闲置、维护中、已退役；维护中、已退役 只能转为 闲置、使用中；「已报废」只能由报废处置流程产生。'
})

// ───────────────────────── 分类 / 部门 / 用户映射 ─────────────────────────

const flatCategories = computed(() => {
  const result: any[] = []
  function flatten(cats: any[], level = 0) {
    for (const cat of cats) {
      result.push({ ...cat, level })
      if (cat.children?.length) flatten(cat.children, level + 1)
    }
  }
  flatten(assetStore.categories)
  return result
})

const flatDepartments = computed(() => {
  const result: any[] = []
  function flatten(depts: any[], level = 0) {
    for (const dept of depts) {
      result.push({ ...dept, level })
      if (dept.children?.length) flatten(dept.children, level + 1)
    }
  }
  flatten(assetStore.departments)
  return result
})

function getCategoryName(id: number | null | undefined): string {
  if (id == null) return '—'
  const cat = flatCategories.value.find(c => c.id === id)
  return cat?.name || '—'
}

function getDepartmentName(id: number | null | undefined): string {
  if (id == null) return '—'
  const dept = flatDepartments.value.find(d => d.id === id)
  return dept?.name || '—'
}

const supplierDisplay = computed(() => {
  if (asset.value.supplierName) return asset.value.supplierName
  const id = asset.value.supplierId
  if (id == null) return '—'
  return assetStore.suppliers.find(s => s.id === id)?.name || '—'
})

const userLabels = ref<Record<number, string>>({})
const userOptions = ref<User[]>([])
const userLoading = ref(false)
const assignedUserName = ref('')
let userSearchTimer: ReturnType<typeof setTimeout> | null = null
let userSearchSeq = 0

function userLabel(user: User): string {
  return user.fullName || user.username || `用户 #${user.id}`
}

function makeUserOption(id: number, name?: string | null): User {
  return {
    id,
    username: '',
    email: '',
    fullName: name || `用户 #${id}`,
    isActive: true,
    isSuperuser: false,
    createdAt: ''
  }
}

const assignedUserDisplay = computed(() => {
  if (asset.value.assignedUserName) return asset.value.assignedUserName
  const id = asset.value.assignedTo
  if (id == null) return '—'
  return userLabels.value[id] || '—'
})

const assignedUserOptions = computed<User[]>(() => {
  const list = [...userOptions.value]
  const current = form.assigned_to
  if (current != null && !list.some(u => u.id === current)) {
    // 已选过的用户即使不在当前搜索结果里也要保留姓名标签，避免回退成数字 ID
    list.unshift(
      makeUserOption(current, userLabels.value[current] || form.assigned_user_name || assignedUserName.value)
    )
  }
  return list
})

async function loadUsers(keyword: string) {
  if (!canReadUsers.value) return
  const seq = ++userSearchSeq
  userLoading.value = true
  try {
    const res = await usersApi.list({
      page: 1,
      page_size: keyword ? 20 : 100,
      keyword: keyword || undefined
    })
    if (seq !== userSearchSeq) return
    const items = res.data.items || []
    userOptions.value = items
    const labels = { ...userLabels.value }
    for (const user of items) {
      labels[user.id] = userLabel(user)
    }
    userLabels.value = labels
  } catch {
    if (seq === userSearchSeq) userOptions.value = []
  } finally {
    if (seq === userSearchSeq) userLoading.value = false
  }
}

function searchUsers(keyword: string) {
  if (userSearchTimer) clearTimeout(userSearchTimer)
  userSearchTimer = setTimeout(() => {
    loadUsers((keyword || '').trim())
  }, 300)
}

// ───────────────────────── 资产详情 ─────────────────────────

const editDialogVisible = ref(false)

const form = reactive({
  asset_code: '',
  name: '',
  category_id: undefined as number | undefined,
  status: '',
  brand: '',
  model: '',
  serial_number: '',
  purchase_date: '',
  warranty_expire_date: '',
  department_id: undefined as number | undefined,
  assigned_to: undefined as number | undefined,
  assigned_user_name: '',
  location: '',
  region: '',
  purchase_price: undefined as number | undefined,
  description: ''
})

function populateForm(a: AssetDetail) {
  form.asset_code = a.assetCode || ''
  form.name = a.name || ''
  form.category_id = a.categoryId ?? undefined
  form.status = a.status || ''
  form.brand = a.brand || ''
  form.model = a.model || ''
  form.serial_number = a.serialNumber || ''
  form.purchase_date = a.purchaseDate ? String(a.purchaseDate).slice(0, 10) : ''
  form.warranty_expire_date = a.warrantyExpireDate ? String(a.warrantyExpireDate).slice(0, 10) : ''
  form.department_id = a.departmentId ?? undefined
  form.assigned_to = a.assignedTo ?? undefined
  form.assigned_user_name = a.assignedUserName || ''
  form.location = a.location || ''
  form.region = a.region || ''
  form.purchase_price = a.purchasePrice ?? undefined
  form.description = a.description || ''
}

async function fetchAsset() {
  loading.value = true
  loadError.value = false
  try {
    const res = await assetsApi.get(assetId.value)
    const data = res.data as AssetDetail
    asset.value = data
    currentStatus.value = data.status || ''
    assignedUserName.value = data.assignedUserName || ''
    populateForm(data)
  } catch {
    // Toast handled by the request interceptor — keep a retry path on screen
    loadError.value = true
  } finally {
    loading.value = false
  }
}

function openEditDialog() {
  if (!asset.value?.id) return
  populateForm(asset.value)
  currentStatus.value = asset.value.status || ''
  if (!transitionsLoaded.value) loadTransitions()
  if (canReadUsers.value && userOptions.value.length === 0) loadUsers('')
  editDialogVisible.value = true
}

async function saveAsset() {
  if (saving.value) return
  if (!form.name.trim() || !form.asset_code.trim()) {
    ElMessage.warning('请填写资产名称和资产编号')
    return
  }
  if (form.category_id == null) {
    ElMessage.warning('请选择资产分类')
    return
  }
  if (statusLocked.value) {
    // 状态下拉禁用：保持原状态（后端会跳过未变化的 status）
    form.status = asset.value.status || 'scrapped'
  }
  saving.value = true
  try {
    await assetsApi.update(assetId.value, {
      asset_code: form.asset_code.trim(),
      name: form.name.trim(),
      category_id: form.category_id,
      status: form.status,
      brand: form.brand || undefined,
      model: form.model || undefined,
      serial_number: form.serial_number || undefined,
      purchase_date: form.purchase_date || undefined,
      warranty_expire_date: form.warranty_expire_date || undefined,
      department_id: form.department_id ?? null,
      assigned_to: form.assigned_to ?? null,
      location: form.location || undefined,
      region: form.region || undefined,
      purchase_price: form.purchase_price ?? undefined,
      description: form.description || undefined
    } as any)
    ElMessage.success('保存成功')
    editDialogVisible.value = false
    await fetchAsset()
    timelineDirty.value = true
    await loadActiveTab()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    saving.value = false
  }
}

// ───────────────────────── 时间线 ─────────────────────────

interface TimelineEntry {
  key: string
  time: number
  timeText: string
  tagType: TagType
  typeLabel: string
  summary: string
  operator: string
}

// 时间线是默认页签：初始即为加载态，避免首屏闪现「暂无生命周期记录」
const timelineLoading = ref(true)
const timelineLoaded = ref(false)
const timelineDirty = ref(false)
const timelinePartialError = ref(false)
const timelineTransfers = ref<AssetTransferLogItem[]>([])
const timelineMaintenance = ref<MaintenanceLog[]>([])
const timelineAudits = ref<AuditLogItem[]>([])
const visibleTimelineCount = ref(20)

const TIMELINE_PAGE_STEP = 20

function transferSummary(t: AssetTransferLogItem): string {
  const type = t.transferType || 'transfer'
  let text: string
  if (type === 'assign') {
    const dept = t.toDepartmentName ? `（${t.toDepartmentName}）` : ''
    text = `领用至 ${t.toUserName || '—'}${dept}`
    if (t.expectedReturnDate) text += `，预计归还 ${formatDate(t.expectedReturnDate)}`
  } else if (type === 'revoke') {
    text = `归还${t.toUserName ? `（${t.toUserName}）` : ''}`
  } else {
    const from = t.fromUserName || t.fromDepartmentName || '—'
    const to = t.toUserName || t.toDepartmentName || '—'
    text = `${from} → ${to}`
  }
  if (t.reason) text += `；原因：${t.reason}`
  return text
}

function maintenanceSummary(m: MaintenanceLog): string {
  const parts: string[] = [maintenanceTypeLabel(m.maintenanceType)]
  if (m.vendor) parts.push(m.vendor)
  if (m.cost != null) parts.push(formatMoney(m.cost))
  let text = parts.join(' · ')
  if (m.description) text += `：${m.description}`
  return text
}

const timelineItems = computed<TimelineEntry[]>(() => {
  const entries: TimelineEntry[] = []

  for (const t of timelineTransfers.value) {
    const type = t.transferType || 'transfer'
    const tagType: TagType = type === 'assign' ? 'success' : type === 'revoke' ? 'info' : 'primary'
    entries.push({
      key: `transfer-${t.id}`,
      time: timeOf(t.createdAt),
      timeText: formatDateTime(t.createdAt),
      tagType,
      typeLabel: TRANSFER_TYPE_LABELS[type as TransferType] || type,
      summary: transferSummary(t),
      operator: t.operatorName || '—'
    })
  }

  for (const m of timelineMaintenance.value) {
    entries.push({
      key: `maintenance-${m.id}`,
      time: timeOf(m.maintenanceDate),
      timeText: formatDate(m.maintenanceDate),
      tagType: maintenanceTypeTagType(m.maintenanceType),
      typeLabel: '维保',
      summary: maintenanceSummary(m),
      operator: '—'
    })
  }

  for (const a of timelineAudits.value) {
    entries.push({
      key: `audit-${a.id}`,
      time: timeOf(a.createdAt),
      timeText: formatDateTime(a.createdAt),
      tagType: 'info',
      typeLabel: actionLabel(a.action),
      summary: a.changeSummary || `操作：${actionLabel(a.action)}`,
      operator: a.actorName || '—'
    })
  }

  return entries.sort((x, y) => y.time - x.time)
})

const visibleTimelineItems = computed(() => timelineItems.value.slice(0, visibleTimelineCount.value))

function loadMoreTimeline() {
  visibleTimelineCount.value += TIMELINE_PAGE_STEP
}

async function loadTransferHistory(): Promise<AssetTransferLogItem[]> {
  const res = await assetTransfersApi.getAssetHistory(assetId.value)
  return Array.isArray(res.data) ? res.data : []
}

async function fetchTimeline() {
  timelineLoading.value = true
  timelinePartialError.value = false
  let failures = 0
  const tasks: Promise<void>[] = []

  if (canViewTransfers.value) {
    tasks.push(
      loadTransferHistory()
        .then(list => {
          timelineTransfers.value = list
          transfers.value = list
          transfersLoaded.value = true
        })
        .catch(() => {
          failures++
        })
    )
  } else {
    timelineTransfers.value = []
  }

  if (canViewMaintenance.value) {
    tasks.push(
      maintenanceApi
        .list({ asset_id: assetId.value, page: 1, page_size: 100 })
        .then(res => {
          timelineMaintenance.value = res.data.items || []
        })
        .catch(() => {
          failures++
        })
    )
  } else {
    timelineMaintenance.value = []
  }

  if (canViewAudit.value) {
    tasks.push(
      auditApi
        // biz_id 后端已支持，但客户端类型声明暂未包含该参数
        .list({ biz_type: 'assets', biz_id: assetId.value, page: 1, page_size: 100 } as any)
        .then(res => {
          timelineAudits.value = res.data.items || []
        })
        .catch(() => {
          failures++
        })
    )
  } else {
    timelineAudits.value = []
  }

  try {
    await Promise.all(tasks)
    timelinePartialError.value = failures > 0
    timelineLoaded.value = true
    timelineDirty.value = false
    visibleTimelineCount.value = TIMELINE_PAGE_STEP
  } finally {
    timelineLoading.value = false
  }
}

// ───────────────────────── 维保记录 ─────────────────────────

const maintenanceLogs = ref<MaintenanceLog[]>([])
const maintenanceLoading = ref(false)
const maintenanceTotal = ref(0)
const maintenanceParams = reactive({ page: 1, page_size: 10 })
const maintenanceDialogVisible = ref(false)
const maintenanceSaving = ref(false)
const maintenanceDeletingId = ref<number | null>(null)
const editingMaintenanceLog = ref<MaintenanceLog | null>(null)
const maintenanceFormRef = ref()
const maintenanceForm = reactive({
  maintenance_date: '',
  maintenance_type: '',
  vendor: '',
  cost: undefined as number | undefined,
  next_maintenance_date: '',
  description: ''
})

async function fetchMaintenanceLogs() {
  if (!canViewMaintenance.value) {
    maintenanceLogs.value = []
    maintenanceTotal.value = 0
    return
  }
  maintenanceLoading.value = true
  try {
    const res = await maintenanceApi.list({
      asset_id: assetId.value,
      page: maintenanceParams.page,
      page_size: maintenanceParams.page_size
    })
    maintenanceLogs.value = res.data.items || []
    maintenanceTotal.value = res.data.total || 0
  } catch {
    // handled by interceptor
  } finally {
    maintenanceLoading.value = false
  }
}

function onMaintenanceSizeChange() {
  maintenanceParams.page = 1
  fetchMaintenanceLogs()
}

function openMaintenanceDialog(row?: MaintenanceLog) {
  if (row) {
    editingMaintenanceLog.value = row
    maintenanceForm.maintenance_date = row.maintenanceDate || ''
    maintenanceForm.maintenance_type = row.maintenanceType || ''
    maintenanceForm.vendor = row.vendor || ''
    maintenanceForm.cost = row.cost != null ? Number(row.cost) : undefined
    maintenanceForm.next_maintenance_date = row.nextMaintenanceDate || ''
    maintenanceForm.description = row.description || ''
  } else {
    editingMaintenanceLog.value = null
    maintenanceForm.maintenance_date = ''
    maintenanceForm.maintenance_type = ''
    maintenanceForm.vendor = ''
    maintenanceForm.cost = undefined
    maintenanceForm.next_maintenance_date = ''
    maintenanceForm.description = ''
  }
  maintenanceDialogVisible.value = true
}

async function saveMaintenanceLog() {
  if (maintenanceSaving.value) return
  if (!maintenanceForm.maintenance_date || !maintenanceForm.maintenance_type) {
    ElMessage.warning('请填写维保日期和维保类型')
    return
  }
  maintenanceSaving.value = true
  try {
    const payload = {
      asset_id: assetId.value,
      maintenance_date: maintenanceForm.maintenance_date,
      maintenance_type: maintenanceForm.maintenance_type,
      vendor: maintenanceForm.vendor || null,
      cost: maintenanceForm.cost != null ? maintenanceForm.cost : null,
      description: maintenanceForm.description || null,
      next_maintenance_date: maintenanceForm.next_maintenance_date || null
    }
    if (editingMaintenanceLog.value) {
      await maintenanceApi.update(editingMaintenanceLog.value.id, payload)
      ElMessage.success('更新成功')
    } else {
      await maintenanceApi.create(payload)
      ElMessage.success('创建成功')
    }
    maintenanceDialogVisible.value = false
    timelineDirty.value = true
    await fetchMaintenanceLogs()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    maintenanceSaving.value = false
  }
}

async function deleteMaintenanceLog(id: number) {
  if (maintenanceDeletingId.value !== null) return
  try {
    await ElMessageBox.confirm('确定删除该维保记录？此操作不可恢复。', '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消'
    })
  } catch {
    return // user cancelled
  }
  maintenanceDeletingId.value = id
  try {
    await maintenanceApi.delete(id)
    ElMessage.success('删除成功')
    timelineDirty.value = true
    if (maintenanceLogs.value.length === 1 && maintenanceParams.page > 1) {
      maintenanceParams.page -= 1
    }
    await fetchMaintenanceLogs()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    maintenanceDeletingId.value = null
  }
}

// ───────────────────────── 领用与调拨 ─────────────────────────

const transfers = ref<AssetTransferLogItem[]>([])
const transfersLoading = ref(false)
const transfersLoaded = ref(false)

function transferTypeLabel(type: string | null | undefined): string {
  if (!type) return '转移'
  return TRANSFER_TYPE_LABELS[type as TransferType] || type
}

function transferTagType(type: string | null | undefined): TagType {
  if (type === 'assign') return 'success'
  if (type === 'revoke') return 'info'
  return 'primary'
}

function transferUserText(t: AssetTransferLogItem): string {
  if (t.transferType === 'transfer' && (t.fromUserName || t.toUserName)) {
    return `${t.fromUserName || '—'} → ${t.toUserName || '—'}`
  }
  return t.toUserName || t.fromUserName || '—'
}

function transferDeptText(t: AssetTransferLogItem): string {
  if (t.transferType === 'transfer' && (t.fromDepartmentName || t.toDepartmentName)) {
    return `${t.fromDepartmentName || '—'} → ${t.toDepartmentName || '—'}`
  }
  return t.toDepartmentName || t.fromDepartmentName || '—'
}

/** 领用记录已过预计归还日且尚未归还 */
function isOverdue(t: AssetTransferLogItem): boolean {
  if (t.transferType !== 'assign') return false
  if (t.returnedAt) return false
  if (!t.expectedReturnDate) return false
  const due = dayjs(t.expectedReturnDate)
  if (!due.isValid()) return false
  return due.startOf('day').isBefore(dayjs().startOf('day'))
}

function overdueDays(t: AssetTransferLogItem): number {
  if (!t.expectedReturnDate) return 0
  const due = dayjs(t.expectedReturnDate)
  if (!due.isValid()) return 0
  return Math.max(dayjs().startOf('day').diff(due.startOf('day'), 'day'), 0)
}

async function fetchTransfers() {
  if (!canViewTransfers.value) {
    transfers.value = []
    return
  }
  transfersLoading.value = true
  try {
    const list = await loadTransferHistory()
    transfers.value = list
    transfersLoaded.value = true
  } catch {
    // handled by interceptor
  } finally {
    transfersLoading.value = false
  }
}

// ───────────────────────── 折旧 ─────────────────────────

const depreciation = ref<DepreciationItem | null>(null)
const depreciationLoading = ref(false)
const depreciationLoaded = ref(false)
const depreciationError = ref('')

async function fetchDepreciation() {
  if (!canViewDepreciation.value) return
  depreciationLoading.value = true
  depreciationError.value = ''
  try {
    const res = await depreciationApi.getAsset(assetId.value)
    depreciation.value = res.data
  } catch (error: any) {
    depreciation.value = null
    const detail = error?.response?.data?.detail
    const status = error?.response?.status
    if (status === 422) {
      depreciationError.value =
        typeof detail === 'string' && detail ? detail : '该资产缺少购入日期或购入价格，无法计算折旧'
    } else {
      depreciationError.value = '折旧信息加载失败，请稍后重试'
    }
  } finally {
    depreciationLoading.value = false
    depreciationLoaded.value = true
  }
}

const snapshotDialogVisible = ref(false)
const snapshotPeriod = ref('')
const snapshotSubmitting = ref(false)

function openSnapshotDialog() {
  snapshotPeriod.value = dayjs().format('YYYY-MM')
  snapshotDialogVisible.value = true
}

async function submitSnapshot() {
  if (snapshotSubmitting.value) return
  const period = String(snapshotPeriod.value || '')
  if (!/^\d{4}-(0[1-9]|1[0-2])$/.test(period)) {
    ElMessage.warning('请选择期间（格式 YYYY-MM）')
    return
  }
  snapshotSubmitting.value = true
  try {
    const res = await depreciationSnapshotsApi.create(period)
    const savedPeriod = res.data.period || period
    const count = res.data.count ?? 0
    ElMessage.success(`已生成 ${savedPeriod} 折旧快照：${count} 条，账面价值合计 ${formatMoney(res.data.totalBookValue)}`)
    snapshotDialogVisible.value = false
  } catch {
    // Toast handled by the request interceptor
  } finally {
    snapshotSubmitting.value = false
  }
}

// ───────────────────────── 附件 ─────────────────────────

const attachments = ref<AssetAttachmentItem[]>([])
const attachmentsLoading = ref(false)
/** 上传前必须选择附件类型（默认不预选，避免附件被误归类为「其他」） */
const attachmentKind = ref<AttachmentKind | ''>('')
const attachmentUploadRef = ref<UploadInstance>()
const uploading = ref(false)
const downloadingId = ref<number | null>(null)
const deletingAttachmentId = ref<number | null>(null)

const attachmentKindOptions = computed(() =>
  (Object.keys(ATTACHMENT_KIND_LABELS) as AttachmentKind[]).map(value => ({
    value,
    label: ATTACHMENT_KIND_LABELS[value]
  }))
)

function attachmentKindLabel(kind: string | null | undefined): string {
  if (!kind) return '—'
  return ATTACHMENT_KIND_LABELS[kind as AttachmentKind] || kind
}

async function fetchAttachments() {
  if (!canViewAttachments.value) {
    attachments.value = []
    return
  }
  attachmentsLoading.value = true
  try {
    const res = await attachmentsApi.list(assetId.value)
    attachments.value = res.data.items || []
  } catch {
    // handled by interceptor
  } finally {
    attachmentsLoading.value = false
  }
}

function beforeAttachmentUpload(file: File): boolean {
  if (!attachmentKind.value) {
    ElMessage.warning('请先选择附件类型')
    return false
  }
  const error = validateUploadFile(file, ATTACHMENT_EXTS, ATTACHMENT_MAX_SIZE, 'PDF/Office/图片/压缩包')
  if (error) {
    ElMessage.error(error)
    return false
  }
  return true
}

/** 走 axios（带 Authorization 头）上传，el-upload 只负责触发选择文件 */
async function handleAttachmentUpload(options: UploadRequestOptions): Promise<void> {
  if (uploading.value) return
  if (!attachmentKind.value) {
    ElMessage.warning('请先选择附件类型')
    return
  }
  uploading.value = true
  try {
    await attachmentsApi.upload(assetId.value, options.file, attachmentKind.value as AttachmentKind)
    ElMessage.success('上传成功')
    options.onSuccess?.({} as any)
    await fetchAttachments()
  } catch (error) {
    // 错误提示由请求拦截器统一处理
    options.onError?.(error as any)
  } finally {
    uploading.value = false
    attachmentUploadRef.value?.clearFiles?.()
  }
}

async function downloadAttachment(row: AssetAttachmentItem) {
  if (downloadingId.value !== null) return
  downloadingId.value = row.id
  try {
    await attachmentsApi.download(row.id, row.originalName || undefined)
  } catch {
    // Toast handled by the request interceptor
  } finally {
    downloadingId.value = null
  }
}

async function deleteAttachment(row: AssetAttachmentItem) {
  if (deletingAttachmentId.value !== null) return
  try {
    await ElMessageBox.confirm(`确定删除附件「${row.originalName || ''}」？此操作不可恢复。`, '删除确认', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消'
    })
  } catch {
    return // user cancelled
  }
  deletingAttachmentId.value = row.id
  try {
    await attachmentsApi.remove(row.id)
    ElMessage.success('删除成功')
    await fetchAttachments()
  } catch {
    // Toast handled by the request interceptor
  } finally {
    deletingAttachmentId.value = null
  }
}

// ───────────────────────── 操作日志（服务端按 biz_id 过滤 + 分页） ─────────────────────────

const auditLogs = ref<AuditLogItem[]>([])
const auditLoading = ref(false)
const auditTotal = ref(0)
const auditParams = reactive({ page: 1, page_size: 10 })

async function fetchAuditLogs() {
  if (!canViewAudit.value) return
  auditLoading.value = true
  try {
    const res = await auditApi.list({
      biz_type: 'assets',
      // biz_id 后端已支持，但客户端类型声明暂未包含该参数
      biz_id: assetId.value,
      page: auditParams.page,
      page_size: auditParams.page_size
    } as any)
    auditLogs.value = res.data.items || []
    auditTotal.value = res.data.total || 0
  } catch {
    auditLogs.value = []
    auditTotal.value = 0
  } finally {
    auditLoading.value = false
  }
}

function onAuditSizeChange() {
  auditParams.page = 1
  fetchAuditLogs()
}

// ───────────────────────── 页签懒加载 ─────────────────────────

async function loadActiveTab() {
  switch (activeTab.value) {
    case 'timeline':
      if (!timelineLoaded.value || timelineDirty.value) await fetchTimeline()
      break
    case 'maintenance':
      await fetchMaintenanceLogs()
      break
    case 'transfers':
      if (!transfersLoaded.value) await fetchTransfers()
      break
    case 'depreciation':
      if (!depreciationLoaded.value) await fetchDepreciation()
      break
    case 'attachments':
      await fetchAttachments()
      break
    case 'log':
      await fetchAuditLogs()
      break
  }
}

watch(activeTab, () => {
  loadActiveTab()
})

async function loadAssetPage() {
  await assetStore.fetchOptions().catch(() => {})
  await fetchAsset()
  if (loadError.value) return
  const tasks: Promise<unknown>[] = [loadTransitions()]
  if (canReadUsers.value) tasks.push(loadUsers(''))
  await Promise.all(tasks)
  await loadActiveTab()
}

function retryLoad() {
  loadAssetPage()
}

onMounted(() => {
  loadAssetPage()
})

onBeforeUnmount(() => {
  if (userSearchTimer) clearTimeout(userSearchTimer)
})
</script>

<style scoped>
.asset-detail-page {
  max-width: 1400px;
  margin: 0 auto;
}

.top-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16px;
  gap: 12px;
}

.detail-body {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.info-card {
  border-radius: var(--radius-lg) !important;
}

.hero-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px 16px;
  margin-bottom: 16px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--el-border-color-lighter);
}

.hero-title {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}

.asset-name {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
  word-break: break-word;
}

.hero-code {
  font-size: 13px;
  color: var(--text-secondary);
}

.info-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 14px 16px;
}

.info-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.info-item--full {
  grid-column: 1 / -1;
}

.info-label {
  font-size: 12px;
  color: var(--text-secondary);
  font-weight: 500;
}

.info-value {
  font-size: 14px;
  color: var(--text-primary);
  word-break: break-word;
}

.purchase-link {
  color: var(--primary);
  text-decoration: none;
  font-weight: 500;
}

.purchase-link:hover {
  text-decoration: underline;
}

.tabs-card {
  border-radius: var(--radius-lg) !important;
}

.tab-body {
  min-height: 160px;
  min-width: 0;
}

.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 12px;
  gap: 8px;
}

.tab-hint {
  margin-top: 12px;
  font-size: 12px;
  color: var(--text-secondary);
  line-height: 1.5;
}

.form-hint {
  width: 100%;
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary);
  white-space: normal;
}

.form-hint--warning {
  color: var(--el-color-warning);
}

.edit-form {
  padding: 4px 0;
}

.kind-select {
  width: 130px;
}

.pagination-wrapper {
  margin-top: 12px;
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
}

/* ── 时间线 ── */
.timeline {
  padding-left: 4px;
}

.timeline-head {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  flex-wrap: wrap;
}

.timeline-summary {
  font-size: 13px;
  color: var(--text-primary);
  line-height: 1.5;
  word-break: break-word;
}

.timeline-meta {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-secondary);
}

.timeline-more {
  display: flex;
  justify-content: center;
  margin-top: 4px;
}

/* ── 领用与调拨逾期标记 ── */
.overdue-text {
  color: var(--el-color-danger);
  font-weight: 600;
}

.overdue-tag {
  margin-left: 6px;
}

.depreciation-desc {
  margin-top: 4px;
}

/* ── Mobile ── */
@media (max-width: 768px) {
  .asset-detail-page { padding: 10px; }
  .top-bar { flex-wrap: wrap; gap: 8px; }
  .info-grid { grid-template-columns: repeat(auto-fill, minmax(140px, 1fr)); gap: 12px; }
  .tab-toolbar { justify-content: flex-start; }
  .pagination-wrapper { justify-content: center; }
}
@media (max-width: 480px) {
  .asset-detail-page { padding: 8px; }
  .info-grid { grid-template-columns: 1fr 1fr; }
  .hero-header { flex-direction: column; align-items: flex-start; }
}

</style>
