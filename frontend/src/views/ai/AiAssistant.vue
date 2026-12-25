<template>
  <div class="ai-page page-container">
    <div class="page-header">
      <div class="page-header__main">
        <h1 class="page-title">智能助手</h1>
        <p class="page-sub">智能问答 · 智能建议 · 智能导入 · 智能导出</p>
      </div>
      <div v-if="aiStatusText" class="ai-status" :class="{ 'ai-status--llm': aiUsesModel }">
        <el-icon><InfoFilled /></el-icon>
        <span>{{ aiStatusText }}</span>
      </div>
    </div>

    <el-alert
      v-if="missingPermissionHints.length > 0"
      type="info"
      :closable="false"
      show-icon
      class="perm-alert"
    >
      <template #title>当前账号的部分智能助手能力受限</template>
      <ul class="perm-list">
        <li v-for="hint in missingPermissionHints" :key="hint">{{ hint }}</li>
      </ul>
    </el-alert>

    <el-card class="ai-card" shadow="never">
      <el-tabs v-model="activeTab" class="ai-tabs">
        <!-- ============ 智能问答 ============ -->
        <el-tab-pane label="智能问答" name="ask" :disabled="!canAsk">
          <div class="tab-body">
            <el-empty v-if="!canAsk" description="无权限使用智能问答（需要 ai:use 权限）" :image-size="90" />
            <template v-else>
              <div class="ask-bar">
                <el-input
                  v-model="question"
                  class="ask-input"
                  placeholder="用自然语言提问，例如：有哪些资产快过保了？"
                  maxlength="500"
                  clearable
                  :disabled="asking"
                  @keyup.enter="submitQuestion()"
                />
                <el-button
                  type="primary"
                  :loading="asking"
                  :disabled="asking || !question.trim()"
                  @click="submitQuestion()"
                >
                  <el-icon v-if="!asking"><Search /></el-icon>
                  提问
                </el-button>
              </div>

              <div v-if="examples.length > 0" class="ask-examples">
                <span class="section-label">试试这样问：</span>
                <el-tag
                  v-for="ex in examples"
                  :key="ex.question"
                  class="example-tag"
                  :class="{ 'is-disabled': asking }"
                  effect="plain"
                  @click="askExample(ex.question)"
                >
                  {{ ex.question }}
                </el-tag>
              </div>

              <div v-if="askHistory.length > 0" class="ask-toolbar">
                <span class="history-count">本页已保留最近 {{ askHistory.length }} 条问答（不落库，刷新后清空）</span>
                <el-button link type="primary" :disabled="asking" @click="clearHistory">清空记录</el-button>
              </div>

              <el-empty
                v-if="askHistory.length === 0 && !asking"
                description="输入问题或点击上方示例开始提问"
                :image-size="90"
              />

              <div v-else class="ask-history">
                <el-card v-if="asking" class="answer-card" shadow="never">
                  <div class="asking-hint">正在分析问题并查询数据…</div>
                  <el-skeleton :rows="2" animated />
                </el-card>
                <el-card
                  v-for="item in askHistory"
                  :key="item.id"
                  class="answer-card"
                  shadow="never"
                >
                  <div class="answer-head">
                    <span class="answer-question">{{ item.response.question }}</span>
                    <div class="answer-tags">
                      <el-tag size="small" :type="sourceTagType(item.response.source)" effect="light">
                        {{ sourceLabel(item.response.source) }}
                      </el-tag>
                      <el-tag size="small" type="info" effect="plain">意图：{{ item.response.intent }}</el-tag>
                      <el-tag size="small" type="info" effect="plain">
                        置信度：{{ confidenceText(item.response.confidence) }}
                      </el-tag>
                      <el-tag size="small" type="info" effect="plain">{{ item.response.rowCount }} 行</el-tag>
                    </div>
                  </div>

                  <p class="answer-text">{{ item.response.answer }}</p>

                  <div v-if="item.response.metrics.length > 0" class="metric-grid">
                    <div
                      v-for="(metric, idx) in item.response.metrics"
                      :key="`${item.id}-metric-${idx}`"
                      class="metric-cell"
                    >
                      <span class="metric-value">{{ metricText(metric.value) }}</span>
                      <span class="metric-label">{{ metric.label }}</span>
                    </div>
                  </div>

                  <el-alert
                    v-if="item.response.truncated && item.response.rows.length > 0"
                    type="warning"
                    :closable="false"
                    show-icon
                    class="truncated-alert"
                    :title="`仅显示前 ${item.response.rows.length} 行，共 ${item.response.rowCount} 行`"
                  />

                  <div v-if="item.response.rows.length > 0 && item.response.columns.length > 0" class="table-wrap">
                    <el-table
                      :data="item.response.rows"
                      stripe
                      border
                      size="small"
                      :max-height="420"
                      class="result-table"
                    >
                      <el-table-column
                        v-for="col in item.response.columns"
                        :key="col.key"
                        :prop="col.key"
                        :label="col.label"
                        min-width="130"
                        show-overflow-tooltip
                      >
                        <template #default="{ row }">{{ cellText(row[col.key]) }}</template>
                      </el-table-column>
                    </el-table>
                  </div>

                  <div v-if="item.response.explanation" class="answer-explanation">
                    <el-icon><InfoFilled /></el-icon>
                    <span>{{ item.response.explanation }}</span>
                  </div>

                  <div v-if="item.response.suggestions.length > 0" class="answer-suggestions">
                    <div class="section-label">后续建议</div>
                    <div
                      v-for="(follow, idx) in item.response.suggestions"
                      :key="`${item.id}-follow-${idx}`"
                      class="follow-up"
                    >
                      <el-tag size="small" :type="severityMeta(follow.severity).tag" effect="plain">
                        {{ severityMeta(follow.severity).label }}
                      </el-tag>
                      <span class="follow-up__title">{{ follow.title }}</span>
                      <span class="follow-up__detail">{{ follow.detail }}</span>
                    </div>
                  </div>
                </el-card>
              </div>
            </template>
          </div>
        </el-tab-pane>

        <!-- ============ 智能建议 ============ -->
        <el-tab-pane label="智能建议" name="suggestions" :disabled="!canAsk">
          <div class="tab-body">
            <el-empty v-if="!canAsk" description="无权限查看智能建议（需要 ai:use 权限）" :image-size="90" />
            <template v-else>
              <div class="suggestion-toolbar">
                <span class="section-label">根据当前台账数据实时生成的关注事项（仅供决策参考，不修改任何数据）</span>
                <el-button :icon="Refresh" :loading="suggestionsLoading" :disabled="suggestionsLoading" @click="loadSuggestions">
                  刷新
                </el-button>
              </div>

              <div v-if="suggestionsLoading && suggestions.length === 0" class="state-block">
                <el-skeleton :rows="4" animated />
              </div>

              <div v-else-if="suggestionsError && suggestions.length === 0" class="state-block">
                <el-empty description="智能建议加载失败" :image-size="80">
                  <el-button type="primary" :loading="suggestionsLoading" @click="loadSuggestions">重试</el-button>
                </el-empty>
              </div>

              <el-empty
                v-else-if="suggestions.length === 0"
                description="当前没有需要关注的异常"
                :image-size="90"
              />

              <div v-else class="suggestion-grid">
                <el-card
                  v-for="item in suggestions"
                  :key="item.key"
                  class="suggestion-card"
                  :class="`suggestion-card--${severityMeta(item.severity).key}`"
                  shadow="hover"
                >
                  <div class="suggestion-head">
                    <el-tag size="small" :type="severityMeta(item.severity).tag" effect="dark">
                      {{ severityMeta(item.severity).label }}
                    </el-tag>
                    <span class="suggestion-title">{{ item.title }}</span>
                  </div>
                  <div class="suggestion-metric">{{ metricText(item.metric) }}</div>
                  <p class="suggestion-detail">{{ item.detail }}</p>
                  <div class="suggestion-foot">
                    <el-button
                      type="primary"
                      link
                      :disabled="!suggestionPath(item)"
                      @click="goToSuggestion(item)"
                    >
                      去处理
                      <el-icon class="el-icon--right"><ArrowRight /></el-icon>
                    </el-button>
                  </div>
                </el-card>
              </div>
            </template>
          </div>
        </el-tab-pane>

        <!-- ============ 智能导入 ============ -->
        <el-tab-pane label="智能导入" name="import" :disabled="!canImport">
          <div class="tab-body">
            <el-empty v-if="!canImport" description="无权限使用智能导入（需要 assets:import 权限）" :image-size="90" />
            <template v-else>
              <el-alert
                type="info"
                :closable="false"
                show-icon
                class="tip-alert"
                title="上传 CSV / XLSX 后先「分析」，确认字段映射与校验结果后再导入；分析结果在服务端保留 30 分钟，超时需重新上传分析。"
              />

              <!-- 分析结果 -->
              <template v-if="analysis">
                <div class="stat-grid">
                  <div class="stat-cell">
                    <span class="stat-value">{{ analysis.stats.total }}</span>
                    <span class="stat-label">总行数</span>
                  </div>
                  <div class="stat-cell stat-cell--ok">
                    <span class="stat-value">{{ analysis.stats.ready }}</span>
                    <span class="stat-label">可导入</span>
                  </div>
                  <div class="stat-cell stat-cell--warn">
                    <span class="stat-value">{{ analysis.stats.duplicates }}</span>
                    <span class="stat-label">重复</span>
                  </div>
                  <div class="stat-cell stat-cell--danger">
                    <span class="stat-value">{{ analysis.stats.errors }}</span>
                    <span class="stat-label">有错误</span>
                  </div>
                </div>

                <div class="analysis-meta">
                  <span>工作表：{{ analysis.sheet || '—' }}</span>
                  <span>源列数：{{ analysis.headers.length }}</span>
                  <span>已识别：{{ mappedHeaderCount }} / {{ mappingRows.length }}</span>
                </div>

                <div class="section-block">
                  <div class="section-title">
                    字段映射
                    <span class="section-label">可手工调整；调整后自动重新分析，无需重新上传</span>
                  </div>
                  <div class="table-wrap" v-loading="remapping">
                    <el-table :data="mappingRows" size="small" border class="mapping-table">
                      <el-table-column prop="header" label="源表头" min-width="160" show-overflow-tooltip />
                      <el-table-column label="系统字段" min-width="220">
                        <template #default="{ row }">
                          <el-select
                            v-model="mappingDraft[row.header]"
                            size="small"
                            style="width: 100%"
                            :disabled="remapping"
                            placeholder="不导入"
                            @change="applyRemap"
                          >
                            <el-option label="不导入" value="" />
                            <el-option
                              v-for="field in fieldOptions"
                              :key="field.key"
                              :label="field.required ? `${field.label}（必填）` : field.label"
                              :value="field.key"
                              :disabled="isFieldTaken(field.key, row.header)"
                            />
                          </el-select>
                          <div v-if="analysis.dropped?.[row.header]" class="field-note">
                            {{ analysis.dropped[row.header] }}
                          </div>
                        </template>
                      </el-table-column>
                    </el-table>
                  </div>
                  <div v-if="analysis.unmapped.length > 0" class="unmapped-row">
                    <span class="section-label">未识别列（默认不导入，可在上表手工指定）：</span>
                    <el-tag
                      v-for="header in analysis.unmapped"
                      :key="`unmapped-${header}`"
                      size="small"
                      type="warning"
                      effect="plain"
                    >
                      {{ header }}
                    </el-tag>
                  </div>
                </div>

                <div class="section-block">
                  <div class="section-title">
                    必填字段默认值
                    <span class="section-label">单元格为空时使用；分类需能在系统中找到，否则该行会被跳过</span>
                  </div>
                  <div class="defaults-grid">
                    <div v-for="field in requiredFields" :key="`default-${field.key}`" class="default-item">
                      <span class="default-label">{{ field.label }}</span>
                      <el-select
                        v-if="field.key === 'categoryName'"
                        v-model="defaultsDraft[field.key]"
                        size="small"
                        filterable
                        allow-create
                        clearable
                        default-first-option
                        :disabled="remapping"
                        placeholder="选择或输入分类"
                        style="width: 100%"
                        @change="applyRemap"
                      >
                        <el-option v-for="name in categoryNames" :key="name" :label="name" :value="name" />
                      </el-select>
                      <el-input
                        v-else
                        v-model="defaultsDraft[field.key]"
                        size="small"
                        clearable
                        :disabled="remapping"
                        placeholder="留空表示不填默认值"
                        @change="applyRemap"
                      />
                    </div>
                  </div>
                </div>

                <div class="section-block">
                  <div class="section-title">
                    数据明细（{{ analysis.rows.length }} 行）
                  </div>
                  <el-alert
                    v-if="importPreviewTruncated"
                    type="info"
                    :closable="false"
                    show-icon
                    class="truncated-alert"
                    :title="`明细仅预览前 ${IMPORT_PREVIEW_LIMIT} 行（共 ${analysis.rows.length} 行）；「导入有效行」按全部行处理。`"
                  />
                  <div v-if="analysis.rows.length > 0" class="table-wrap">
                    <el-table
                      :data="importPreviewRows"
                      border
                      stripe
                      size="small"
                      :max-height="460"
                      class="import-table"
                      :row-class-name="importRowClass"
                    >
                      <el-table-column label="行号" width="80" fixed="left">
                        <template #default="{ row }">{{ row.rowNumber }}</template>
                      </el-table-column>
                      <el-table-column
                        v-for="key in IMPORT_DETAIL_KEYS"
                        :key="key"
                        :label="importFieldLabel(key)"
                        min-width="140"
                        show-overflow-tooltip
                      >
                        <template #default="{ row }">{{ cellText(row.normalized?.[key]) }}</template>
                      </el-table-column>
                      <el-table-column label="校验结果" min-width="260">
                        <template #default="{ row }">
                          <div class="issue-tags">
                            <el-tag v-if="row.duplicate" size="small" type="danger" effect="light">重复</el-tag>
                            <el-tag
                              v-for="(issue, idx) in row.issues"
                              :key="idx"
                              size="small"
                              :type="issue.level === 'error' ? 'danger' : 'warning'"
                              effect="plain"
                              :title="issue.message"
                            >
                              {{ issueTagText(issue) }}
                            </el-tag>
                            <span v-if="!row.duplicate && row.issues.length === 0" class="muted">通过</span>
                          </div>
                        </template>
                      </el-table-column>
                    </el-table>
                  </div>
                  <div v-else class="muted">文件中没有数据行。</div>
                </div>

                <div class="import-actions">
                  <el-button
                    type="primary"
                    :loading="committing"
                    :disabled="committing || remapping || analysis.stats.ready === 0"
                    @click="commitImport"
                  >
                    导入有效行（{{ analysis.stats.ready }} 条）
                  </el-button>
                  <el-button :disabled="committing || remapping" @click="resetImport">重新选择文件</el-button>
                  <span class="import-hint">
                    {{
                      analysis.stats.ready === 0
                        ? '当前没有「无错误且不重复」的有效行，请调整字段映射、填写必填字段默认值，或修正文件后重新上传分析。'
                        : '仅导入「无错误且不重复」的行；导入成功后不可撤销，分析结果 30 分钟内有效。'
                    }}
                  </span>
                </div>
              </template>

              <!-- 上传与分析 -->
              <template v-else>
                <el-card v-if="commitResult" class="commit-card" shadow="never">
                  <template #header>
                    <div class="commit-head">
                      <span class="card-title">导入结果</span>
                      <el-button link type="primary" @click="commitResult = null">收起</el-button>
                    </div>
                  </template>
                  <div class="commit-stats">
                    <span class="commit-stat commit-stat--ok">成功创建 <strong>{{ commitResult.created }}</strong> 条</span>
                    <span class="commit-stat">跳过 <strong>{{ commitResult.skipped }}</strong> 条</span>
                  </div>
                  <div v-if="commitResult.errors.length > 0" class="commit-errors">
                    <div class="section-label">失败明细（{{ commitResult.errors.length }} 条）</div>
                    <ul class="error-list">
                      <li v-for="(message, idx) in commitResult.errors" :key="idx">{{ message }}</li>
                    </ul>
                  </div>
                  <el-alert
                    v-else
                    type="success"
                    :closable="false"
                    show-icon
                    title="没有失败记录：所有有效行均已创建。"
                  />
                </el-card>

                <el-upload
                  ref="uploadRef"
                  class="ai-upload"
                  drag
                  :auto-upload="false"
                  :limit="1"
                  :accept="IMPORT_ACCEPT"
                  :on-change="handleFileChange"
                  :on-remove="handleFileRemove"
                  :on-exceed="handleExceed"
                >
                  <el-icon class="el-icon--upload"><UploadFilled /></el-icon>
                  <div class="el-upload__text">拖拽 CSV / XLSX 文件到此处 或 <em>点击选择文件</em></div>
                  <template #tip>
                    <div class="el-upload__tip">
                      仅支持 CSV / XLSX 文件，单个文件不超过 {{ formatByteSize(IMPORT_MAX_SIZE) }}；先分析再确认导入。
                    </div>
                  </template>
                </el-upload>

                <div class="upload-actions">
                  <el-button
                    type="primary"
                    :loading="analyzing"
                    :disabled="!selectedFile || analyzing"
                    @click="runAnalyze"
                  >
                    <el-icon v-if="!analyzing"><MagicStick /></el-icon>
                    分析
                  </el-button>
                  <span class="import-hint">
                    {{ selectedFile ? `已选择：${selectedFile.name}` : '请先选择要分析的 CSV / XLSX 文件。' }}
                  </span>
                </div>
              </template>
            </template>
          </div>
        </el-tab-pane>

        <!-- ============ 智能导出 ============ -->
        <el-tab-pane label="智能导出" name="export" :disabled="!canExport">
          <div class="tab-body">
            <el-empty v-if="!canExport" description="无权限使用智能导出（需要 assets:export 权限）" :image-size="90" />
            <template v-else>
              <div class="export-input">
                <el-input
                  v-model="instruction"
                  type="textarea"
                  :rows="3"
                  maxlength="1000"
                  show-word-limit
                  resize="vertical"
                  :disabled="planning"
                  placeholder="用自然语言描述导出需求，例如：导出技术部在用的资产"
                />
                <div class="export-examples">
                  <span class="section-label">示例：</span>
                  <el-tag
                    v-for="example in EXPORT_EXAMPLES"
                    :key="example"
                    class="example-tag"
                    :class="{ 'is-disabled': planning }"
                    effect="plain"
                    @click="useExportExample(example)"
                  >
                    {{ example }}
                  </el-tag>
                </div>
                <div class="export-actions">
                  <el-button
                    type="primary"
                    :loading="planning"
                    :disabled="planning || !instruction.trim()"
                    @click="runPlan"
                  >
                    <el-icon v-if="!planning"><MagicStick /></el-icon>
                    生成方案
                  </el-button>
                  <span class="export-tip">仅生成导出方案，不会直接导出任何数据。</span>
                </div>
              </div>

              <el-card v-if="plan" class="plan-card" shadow="never">
                <template #header>
                  <div class="plan-head">
                    <span class="card-title">导出方案</span>
                    <el-tag size="small" type="info" effect="plain">匹配意图：{{ plan.matchedIntent }}</el-tag>
                    <el-tag size="small" :type="plan.supported ? 'success' : 'warning'" effect="light">
                      {{ plan.supported ? '可执行' : '现有导出接口不支持' }}
                    </el-tag>
                  </div>
                </template>

                <el-descriptions :column="1" border class="plan-desc">
                  <el-descriptions-item label="导出字段">
                    <div class="field-tags">
                      <el-tag
                        v-for="field in plan.fields"
                        :key="field.key"
                        size="small"
                        effect="plain"
                      >
                        {{ field.label }}
                      </el-tag>
                      <span class="field-count">共 {{ plan.fields.length }} 个字段</span>
                    </div>
                  </el-descriptions-item>
                  <el-descriptions-item label="筛选条件">
                    <template v-if="exportFilterRows.length > 0">
                      <div class="field-tags">
                        <el-tag
                          v-for="row in exportFilterRows"
                          :key="row.key"
                          size="small"
                          effect="plain"
                        >
                          {{ row.label }}：{{ row.value }}
                        </el-tag>
                      </div>
                    </template>
                    <span v-else class="muted">不做筛选（全部可见资产）</span>
                  </el-descriptions-item>
                  <el-descriptions-item label="排序">
                    <template v-if="plan.sort.length > 0">
                      <div class="field-tags">
                        <el-tag
                          v-for="(sort, idx) in plan.sort"
                          :key="`${sort.field}-${idx}`"
                          size="small"
                          effect="plain"
                        >
                          {{ planFieldLabel(sort.field) }} {{ sort.order === 'desc' ? '降序' : '升序' }}
                        </el-tag>
                      </div>
                    </template>
                    <span v-else class="muted">不指定排序（默认按资产 ID 升序）</span>
                  </el-descriptions-item>
                  <el-descriptions-item label="输出格式">
                    <el-tag size="small" effect="plain">{{ String(plan.format || 'csv').toUpperCase() }}</el-tag>
                  </el-descriptions-item>
                </el-descriptions>

                <div v-if="plan.explanation" class="plan-explanation">
                  <el-icon><InfoFilled /></el-icon>
                  <span>{{ plan.explanation }}</span>
                </div>

                <el-alert
                  v-if="!plan.supported"
                  type="warning"
                  :closable="false"
                  show-icon
                  class="plan-alert"
                  title="现有导出接口无法执行该方案"
                >
                  <div>{{ plan.reason || '现有导出接口无法完全表达该导出需求。' }}</div>
                  <div class="plan-alert__hint">请调整指令后重新生成方案，或前往资产台账手动筛选后导出。</div>
                </el-alert>

                <div v-else class="plan-actions">
                  <el-button
                    type="primary"
                    :loading="exporting"
                    :disabled="exporting"
                    @click="runExportPlan"
                  >
                    <el-icon v-if="!exporting"><Download /></el-icon>
                    前往资产台账导出
                  </el-button>
                  <span class="export-tip">{{ exportActionHint }}</span>
                </div>
              </el-card>
            </template>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import dayjs from 'dayjs'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { UploadFile, UploadInstance } from 'element-plus'
import {
  ArrowRight,
  Download,
  InfoFilled,
  MagicStick,
  Refresh,
  Search,
  UploadFilled
} from '@element-plus/icons-vue'
import { aiApi } from '@/api/ai'
import type {
  AIAnalyzedRow,
  AIAskResponse,
  AIConfig,
  AIExample,
  AIExportPlan,
  AIImportAnalysis,
  AIImportCommitResult,
  AIRowIssue,
  AISuggestion
} from '@/api/ai'
import { assetsApi } from '@/api/assets'
import { categoriesApi } from '@/api/categories'
import { usePermissions } from '@/composables/usePermissions'
import {
  IMPORT_ACCEPT,
  IMPORT_EXTS,
  IMPORT_MAX_SIZE,
  formatByteSize,
  validateUploadFile
} from '@/utils/upload'

// ============ 通用常量 / 辅助 ============

type TagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'
type TabName = 'ask' | 'suggestions' | 'import' | 'export'

const MAX_ASK_HISTORY = 5
const SUGGESTION_LIMIT = 8
/** 导入明细一次预览的最大行数（el-table 渲染上限；导入仍按全部行处理） */
const IMPORT_PREVIEW_LIMIT = 200
/** 导入明细表格展示的系统字段（normalized 的键均为 camelCase） */
const IMPORT_DETAIL_KEYS = [
  'assetCode',
  'name',
  'categoryName',
  'status',
  'departmentName',
  'assignedToName',
  'purchasePrice'
]

const EXPORT_EXAMPLES = [
  '导出全部资产',
  '导出所有闲置资产为 CSV',
  '导出名称包含 ThinkPad 的资产',
  '导出今年购入的资产，按购入价格降序，输出 Excel 文件'
]

/** 与后端 intent.STATUS_LABELS 保持一致（导出方案说明里也使用同一套文案） */
const ASSET_STATUS_LABELS: Record<string, string> = {
  in_use: '在用',
  idle: '闲置',
  maintenance: '维修中',
  retired: '已退役',
  scrapped: '已报废'
}

const EXPORT_FILTER_LABELS: Record<string, string> = {
  departmentId: '部门',
  categoryId: '分类',
  status: '状态',
  keyword: '关键词',
  region: '地区'
}

interface SeverityMeta {
  key: string
  label: string
  tag: TagType
}

const SEVERITY_META: Record<string, SeverityMeta> = {
  critical: { key: 'critical', label: '严重', tag: 'danger' },
  warning: { key: 'warning', label: '警告', tag: 'warning' },
  info: { key: 'info', label: '提示', tag: 'info' }
}

function severityMeta(severity: string): SeverityMeta {
  return SEVERITY_META[severity] || SEVERITY_META.info
}

function cellText(value: any): string {
  if (value === null || value === undefined || value === '') return '—'
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value)
    } catch {
      return String(value)
    }
  }
  return String(value)
}

function metricText(value: any): string {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return Number.isInteger(value)
      ? value.toLocaleString('zh-CN')
      : value.toLocaleString('zh-CN', { maximumFractionDigits: 2 })
  }
  return cellText(value)
}

// ============ 权限与页签 ============

const router = useRouter()
const { has } = usePermissions()

const canAsk = computed(() => has('ai:use'))
const canImport = computed(() => has('assets:import'))
const canExport = computed(() => has('assets:export'))

const activeTab = ref<string>('ask')

function isTabAllowed(tab: TabName): boolean {
  switch (tab) {
    case 'ask':
    case 'suggestions':
      return canAsk.value
    case 'import':
      return canImport.value
    case 'export':
      return canExport.value
    default:
      return false
  }
}

const missingPermissionHints = computed<string[]>(() => {
  const hints: string[] = []
  if (!canAsk.value) hints.push('智能问答与智能建议需要 ai:use 权限')
  if (!canImport.value) hints.push('智能导入需要 assets:import 权限')
  if (!canExport.value) hints.push('智能导出需要 assets:export 权限')
  return hints
})

/** 当前页签无权限时（例如权限被服务端回收），切到第一个可用页签 */
function ensureActiveTab() {
  const order: TabName[] = ['ask', 'suggestions', 'import', 'export']
  const current = activeTab.value as TabName
  if (order.includes(current) && isTabAllowed(current)) return
  const next = order.find(tab => isTabAllowed(tab))
  activeTab.value = next || 'ask'
}

// ============ AI 配置状态（只读一行，取不到就静默不显示） ============

const aiConfig = ref<AIConfig | null>(null)
const aiUsesModel = computed(() => {
  const cfg = aiConfig.value
  // ready = 开关已开且接口地址 + 模型名都已填写（后端真正会调用模型的判定）
  if (!cfg) return false
  return cfg.ready !== undefined ? Boolean(cfg.ready) : Boolean(cfg.enabled && cfg.hasApiKey)
})
const aiStatusText = computed(() => {
  const cfg = aiConfig.value
  if (!cfg) return ''
  if (aiUsesModel.value) {
    const provider = cfg.provider && cfg.provider !== 'none' ? cfg.provider : 'LLM'
    const model = cfg.model ? ` / ${cfg.model}` : ''
    return `已接入模型：${provider}${model}（仅用于意图识别与文案润色，不发送数据行）`
  }
  return '当前由规则引擎应答'
})

async function loadAiConfig() {
  // GET /ai/config 需要 settings:read；无此权限时不发请求，避免 403 提示
  if (!has('settings:read')) return
  try {
    const res = await aiApi.getConfig()
    aiConfig.value = res.data
  } catch {
    // 拿不到配置就不展示状态行
  }
}

// ============ 页签一：智能问答 ============

const examples = ref<AIExample[]>([])
const question = ref('')
const asking = ref(false)

interface AskHistoryEntry {
  id: number
  response: AIAskResponse
}

const askHistory = ref<AskHistoryEntry[]>([])
let askSeq = 0

async function loadExamples() {
  if (!canAsk.value || examples.value.length > 0) return
  try {
    const res = await aiApi.examples()
    examples.value = res.data || []
  } catch {
    // 示例问题拉取失败不影响提问
  }
}

async function submitQuestion(text?: string) {
  if (asking.value) return
  const content = (text ?? question.value).trim()
  if (!content) return
  asking.value = true
  try {
    const res = await aiApi.ask(content)
    const entry: AskHistoryEntry = { id: ++askSeq, response: res.data }
    askHistory.value = [entry, ...askHistory.value].slice(0, MAX_ASK_HISTORY)
    question.value = ''
  } catch {
    // 后端 detail 已由 request 拦截器通过 ElMessage.error 统一提示
  } finally {
    asking.value = false
  }
}

function askExample(text: string) {
  if (asking.value) return
  question.value = text
  submitQuestion(text)
}

function clearHistory() {
  askHistory.value = []
}

function sourceLabel(source: string): string {
  if (source === 'llm') return 'AI 模型'
  if (source === 'rule') return '规则引擎'
  return source || '未知来源'
}

function sourceTagType(source: string): TagType {
  return source === 'llm' ? 'success' : 'info'
}

function confidenceText(confidence: number): string {
  const num = Number(confidence)
  if (!Number.isFinite(num)) return '—'
  const percent = num <= 1 ? Math.max(num, 0) * 100 : Math.min(num, 100)
  return `${Math.round(percent)}%`
}

// ============ 页签二：智能建议 ============

const suggestions = ref<AISuggestion[]>([])
const suggestionsLoading = ref(false)
const suggestionsLoaded = ref(false)
const suggestionsError = ref(false)

async function loadSuggestions() {
  if (suggestionsLoading.value) return
  suggestionsLoading.value = true
  suggestionsError.value = false
  try {
    const res = await aiApi.suggestions(SUGGESTION_LIMIT)
    suggestions.value = res.data || []
    suggestionsLoaded.value = true
  } catch {
    suggestionsError.value = true
  } finally {
    suggestionsLoading.value = false
  }
}

function suggestionPath(item: AISuggestion): string {
  if (!item.action || item.action.type !== 'navigate') return ''
  const rawPath = item.action.params?.path
  return typeof rawPath === 'string' ? rawPath : ''
}

/** 目标路径未在当前路由表登记时退到上一级（例如 /approvals/pending -> /approvals） */
function resolveNavPath(rawPath: string): string {
  const direct = router.resolve(rawPath)
  if (direct.name !== 'NotFound' && direct.matched.length > 0) return rawPath
  const trimmed = rawPath.replace(/\/+$/, '')
  const index = trimmed.lastIndexOf('/')
  if (index > 0) {
    const parent = trimmed.slice(0, index)
    const parentResolved = router.resolve(parent)
    if (parentResolved.name !== 'NotFound' && parentResolved.matched.length > 0) return parent
  }
  return rawPath
}

function goToSuggestion(item: AISuggestion) {
  const path = suggestionPath(item)
  if (!path) return
  const query: Record<string, string> = {}
  const rawQuery = item.action?.params?.query
  if (rawQuery && typeof rawQuery === 'object' && !Array.isArray(rawQuery)) {
    for (const [key, value] of Object.entries(rawQuery as Record<string, any>)) {
      if (value === null || value === undefined || value === '') continue
      query[key] = Array.isArray(value) ? value.map(String).join(',') : String(value)
    }
  }
  router.push({ path: resolveNavPath(path), query }).catch(() => {
    // 重复导航等情况忽略
  })
}

// ============ 页签三：智能导入 ============

const uploadRef = ref<UploadInstance>()
const selectedFile = ref<File | null>(null)
const analyzing = ref(false)
const analysis = ref<AIImportAnalysis | null>(null)
const committing = ref(false)
const commitResult = ref<AIImportCommitResult | null>(null)
/** 重新分析（调整映射 / 默认值）进行中 */
const remapping = ref(false)
/** 可编辑的映射草稿：源表头 -> 系统字段键（空串 = 不导入） */
const mappingDraft = reactive<Record<string, string>>({})
/** 必填字段默认值草稿：字段键 -> 文本 */
const defaultsDraft = reactive<Record<string, string>>({})
const categoryNames = ref<string[]>([])

/** 响应拦截器会把对象键里的 snake_case 改写为 camelCase，含下划线的源表头做一次兜底 */
function mappingValueOf(current: AIImportAnalysis, header: string): string {
  const mapping = current.mapping || {}
  if (Object.prototype.hasOwnProperty.call(mapping, header)) return mapping[header] || ''
  const camel = header.replace(/_([a-z])/g, (_match, letter: string) => letter.toUpperCase())
  if (Object.prototype.hasOwnProperty.call(mapping, camel)) return mapping[camel] || ''
  return ''
}

function syncDrafts(current: AIImportAnalysis) {
  for (const key of Object.keys(mappingDraft)) delete mappingDraft[key]
  for (const header of current.headers) {
    mappingDraft[header] = mappingValueOf(current, header)
  }
  for (const key of Object.keys(defaultsDraft)) delete defaultsDraft[key]
  Object.assign(defaultsDraft, current.defaults || {})
}

async function loadCategoryNames() {
  try {
    const res = await categoriesApi.getTree()
    const names: string[] = []
    const walk = (nodes: any[]) => {
      for (const node of nodes || []) {
        if (node?.name) names.push(String(node.name))
        if (node?.children?.length) walk(node.children)
      }
    }
    walk((res.data as any) || [])
    categoryNames.value = Array.from(new Set(names))
  } catch {
    // 无分类读取权限时仍可手工输入分类名
    categoryNames.value = []
  }
}

function handleFileChange(uploadFile: UploadFile) {
  const raw = uploadFile.raw
  if (!raw) {
    selectedFile.value = null
    return
  }
  const error = validateUploadFile(raw, IMPORT_EXTS, IMPORT_MAX_SIZE, 'CSV / XLSX')
  if (error) {
    ElMessage.error(error)
    uploadRef.value?.clearFiles()
    selectedFile.value = null
    return
  }
  selectedFile.value = raw
}

function handleFileRemove() {
  selectedFile.value = null
}

function handleExceed() {
  ElMessage.warning('一次只能分析一个文件，请先移除已选文件后重新选择')
}

async function runAnalyze() {
  const file = selectedFile.value
  if (!file || analyzing.value) return
  analyzing.value = true
  commitResult.value = null
  try {
    const res = await aiApi.analyzeImport(file)
    uploadRef.value?.clearFiles()
    selectedFile.value = null
    analysis.value = res.data
    syncDrafts(res.data)
    loadCategoryNames()
  } catch {
    // 后端 detail（格式/大小/行数等）由 request 拦截器统一提示
  } finally {
    analyzing.value = false
  }
}

function resetImport() {
  analysis.value = null
  selectedFile.value = null
  uploadRef.value?.clearFiles()
  for (const key of Object.keys(mappingDraft)) delete mappingDraft[key]
  for (const key of Object.keys(defaultsDraft)) delete defaultsDraft[key]
}

/** 按当前草稿重新分析（复用服务端缓存的源数据，不重新上传文件） */
async function applyRemap() {
  const current = analysis.value
  if (!current || remapping.value) return
  remapping.value = true
  const mapping: Record<string, string | null> = {}
  for (const header of current.headers) {
    mapping[header] = mappingDraft[header] || null
  }
  const defaults: Record<string, string> = {}
  for (const [key, value] of Object.entries(defaultsDraft)) {
    const text = String(value || '').trim()
    if (text) defaults[key] = text
  }
  try {
    const res = await aiApi.remapImport({
      analysisId: current.analysisId,
      mapping,
      defaults
    })
    analysis.value = res.data
    syncDrafts(res.data)
  } catch {
    // 错误由 request 拦截器提示；草稿回滚到上一次成功的分析结果
    if (analysis.value) syncDrafts(analysis.value)
  } finally {
    remapping.value = false
  }
}

const importFieldLabels = computed<Record<string, string>>(() => {
  const map: Record<string, string> = {}
  for (const field of analysis.value?.fields || []) {
    map[field.key] = field.label
  }
  return map
})

function importFieldLabel(key: string): string {
  return importFieldLabels.value[key] || key
}

const fieldOptions = computed(() => analysis.value?.fields || [])

const requiredFields = computed(() => fieldOptions.value.filter(field => field.required))

/** 同一系统字段只能被一列占用：其它列已选时禁用 */
function isFieldTaken(key: string, header: string): boolean {
  return Object.entries(mappingDraft).some(([other, value]) => value === key && other !== header)
}

const mappingRows = computed<{ header: string; fieldKey: string; fieldLabel: string; mapped: boolean }[]>(() => {
  const current = analysis.value
  if (!current) return []
  return current.headers.map(header => {
    const fieldKey = mappingDraft[header] || ''
    return {
      header,
      fieldKey,
      fieldLabel: fieldKey ? importFieldLabel(fieldKey) : '',
      mapped: Boolean(fieldKey)
    }
  })
})

const mappedHeaderCount = computed(() => mappingRows.value.filter(row => row.mapped).length)

const importPreviewRows = computed<AIAnalyzedRow[]>(() =>
  (analysis.value?.rows || []).slice(0, IMPORT_PREVIEW_LIMIT)
)

const importPreviewTruncated = computed(() => (analysis.value?.rows.length || 0) > IMPORT_PREVIEW_LIMIT)

function importRowClass(params: { row: any }): string {
  const row = params.row as AIAnalyzedRow
  if (row.issues?.some(issue => issue.level === 'error')) return 'import-row--error'
  if (row.duplicate) return 'import-row--duplicate'
  return ''
}

function issueTagText(issue: AIRowIssue): string {
  const label = importFieldLabel(issue.field)
  return issue.message ? `${label}：${issue.message}` : label
}

async function commitImport() {
  const current = analysis.value
  if (!current || committing.value) return
  const ready = current.stats.ready
  const total = current.stats.total
  const skipped = Math.max(total - ready, 0)
  if (ready <= 0) {
    ElMessage.warning('没有可导入的有效行')
    return
  }
  try {
    await ElMessageBox.confirm(
      `将创建 ${ready} 条资产，跳过 ${skipped} 条（重复或存在错误的行）。` +
        '导入成功后不可撤销，确认继续？',
      '确认导入有效行',
      { type: 'warning', confirmButtonText: '确认导入', cancelButtonText: '取消' }
    )
  } catch {
    return // 用户取消
  }

  committing.value = true
  try {
    const res = await aiApi.commitImport(current.analysisId, true)
    commitResult.value = res.data
    analysis.value = null
    selectedFile.value = null
    uploadRef.value?.clearFiles()
    if (res.data.created > 0) {
      ElMessage.success(`已导入 ${res.data.created} 条资产`)
    } else {
      ElMessage.warning('未创建任何资产，请查看导入结果说明')
    }
  } catch (error: any) {
    if (error?.response?.status === 404) {
      // 分析结果已过期（30 分钟）：清掉本地失效结果，让用户重新上传
      analysis.value = null
      selectedFile.value = null
    }
    // 失败提示由 request 拦截器统一处理
  } finally {
    committing.value = false
  }
}

// ============ 页签四：智能导出 ============

const instruction = ref('')
const planning = ref(false)
const plan = ref<AIExportPlan | null>(null)
const exporting = ref(false)

async function runPlan() {
  if (planning.value) return
  const text = instruction.value.trim()
  if (!text) return
  planning.value = true
  try {
    const res = await aiApi.planExport(text)
    plan.value = res.data
  } catch {
    // 拦截器已提示
  } finally {
    planning.value = false
  }
}

function useExportExample(text: string) {
  if (planning.value) return
  instruction.value = text
}

function exportFilterText(key: string, value: any): string {
  if (key === 'status') return ASSET_STATUS_LABELS[String(value)] || String(value)
  if (key === 'departmentId' || key === 'categoryId') return `ID ${String(value)}`
  return cellText(value)
}

const exportFilterRows = computed<{ key: string; label: string; value: string }[]>(() => {
  const filters = plan.value?.filters || {}
  return Object.keys(filters)
    .filter(key => filters[key] !== null && filters[key] !== undefined && filters[key] !== '')
    .map(key => ({
      key,
      label: EXPORT_FILTER_LABELS[key] || key,
      value: exportFilterText(key, filters[key])
    }))
})

function planFieldLabel(key: string): string {
  const hit = plan.value?.fields.find(field => field.key === key)
  return hit ? hit.label : key
}

interface AssetExportParams {
  keyword?: string
  category_id?: number
  status?: string
  department_id?: number
  region?: string
}

/**
 * 把方案里的 filters 映射为 GET /assets/export 的查询参数。
 * 后端 export_plan 保证 supported=true 时筛选键只会是
 * departmentId / categoryId / keyword / status / region（与导出接口一一对应）。
 */
function buildExportParams(): { params: AssetExportParams; error: string } {
  const filters = plan.value?.filters || {}
  const params: AssetExportParams = {}
  for (const key of Object.keys(filters)) {
    const value = filters[key]
    if (value === null || value === undefined || value === '') continue
    switch (key) {
      case 'keyword':
        params.keyword = String(value)
        break
      case 'region':
        params.region = String(value)
        break
      case 'status':
        params.status = String(value)
        break
      case 'departmentId': {
        const numeric = Number(value)
        if (!Number.isFinite(numeric)) {
          return { params: {}, error: '筛选条件 departmentId 无法转换为数字' }
        }
        params.department_id = numeric
        break
      }
      case 'categoryId': {
        const numeric = Number(value)
        if (!Number.isFinite(numeric)) {
          return { params: {}, error: '筛选条件 categoryId 无法转换为数字' }
        }
        params.category_id = numeric
        break
      }
      default:
        return { params: {}, error: `筛选条件 ${key} 无法映射到资产台账导出接口` }
    }
  }
  return { params, error: '' }
}

interface ExportMappingResult {
  ok: boolean
  params: AssetExportParams
  reason: string
}

const exportMapping = computed<ExportMappingResult>(() => {
  const current = plan.value
  if (!current || !current.supported) {
    return { ok: false, params: {}, reason: '' }
  }
  // 既有导出接口只输出 21 列 CSV、不支持排序；出现偏差时不硬凑，退化为跳转台账
  if (String(current.format || '').toLowerCase() !== 'csv') {
    return { ok: false, params: {}, reason: '资产台账导出接口仅输出 CSV' }
  }
  if ((current.sort || []).length > 0) {
    return { ok: false, params: {}, reason: '资产台账导出接口不支持指定排序' }
  }
  const built = buildExportParams()
  if (built.error) {
    return { ok: false, params: {}, reason: built.error }
  }
  return { ok: true, params: built.params, reason: '' }
})

/** 跳转资产台账时预填的筛选条件（与资产台账 store 的参数命名一致） */
const ledgerQuery = computed<Record<string, string>>(() => {
  const filters = plan.value?.filters || {}
  const query: Record<string, string> = {}
  for (const key of Object.keys(filters)) {
    const value = filters[key]
    if (value === null || value === undefined || value === '') continue
    if (key === 'keyword') query.keyword = String(value)
    else if (key === 'status') query.status = String(value)
    else if (key === 'region') query.region = String(value)
    else if (key === 'departmentId') query.department_id = String(value)
    else if (key === 'categoryId') query.category_id = String(value)
  }
  return query
})

const exportActionHint = computed(() => {
  const current = plan.value
  if (!current || !current.supported) return ''
  const mapping = exportMapping.value
  if (mapping.ok) {
    return '将按上述筛选条件调用资产台账导出接口（GET /assets/export），输出 21 列 CSV；导出由资产台账执行。'
  }
  const reason = mapping.reason || '无法完全映射到导出接口'
  return `${reason}，将跳转到资产台账并预填筛选条件；导出由资产台账执行。`
})

async function runExportPlan() {
  const current = plan.value
  if (!current || !current.supported || exporting.value) return
  const mapping = exportMapping.value

  if (mapping.ok) {
    exporting.value = true
    try {
      const filename = `assets_ai_${dayjs().format('YYYYMMDD_HHmmss')}.csv`
      const params = Object.keys(mapping.params).length > 0 ? mapping.params : undefined
      await assetsApi.exportFile(params, filename)
      ElMessage.success('导出成功，请查看浏览器下载')
    } catch {
      // exportFile 只在成功时 resolve，失败由 request 拦截器提示
    } finally {
      exporting.value = false
    }
    return
  }

  try {
    await router.push({ path: '/assets', query: ledgerQuery.value })
  } catch {
    // 重复导航等忽略
  }
  ElMessage.info('导出由资产台账执行：请在资产台账页面使用导出按钮完成导出')
}

// ============ 生命周期 ============

onMounted(() => {
  ensureActiveTab()
  if (canAsk.value) {
    loadExamples()
    if (activeTab.value === 'suggestions') loadSuggestions()
  }
  loadAiConfig()
})

watch(activeTab, tab => {
  if (tab === 'suggestions' && canAsk.value && !suggestionsLoaded.value && !suggestionsLoading.value) {
    loadSuggestions()
  }
})

watch([canAsk, canImport, canExport], () => {
  ensureActiveTab()
})
</script>

<style scoped>
.ai-page {
  max-width: 1400px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

/* ── 页头 ── */
.page-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.page-title {
  margin: 0;
  font-size: 18px;
  font-weight: 700;
  color: var(--text-primary);
}

.page-sub {
  margin: 4px 0 0;
  font-size: 13px;
  color: var(--text-muted);
}

.ai-status {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 14px;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
}

.ai-status--llm {
  color: var(--success-text);
  background: var(--success-bg);
  border-color: var(--success-border);
}

/* ── 权限提示 ── */
.perm-alert {
  border-radius: var(--radius-md);
}

.perm-list {
  margin: 4px 0 0;
  padding-left: 18px;
  font-size: 13px;
  line-height: 1.7;
}

/* ── 页签容器 ── */
.ai-card {
  border-radius: var(--radius-lg);
}

.ai-tabs :deep(.el-tabs__item) {
  font-size: 14px;
  font-weight: 500;
}

.tab-body {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  padding-top: var(--space-2);
}

.section-label {
  font-size: 13px;
  color: var(--text-muted);
}

.section-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}

.section-block {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.muted {
  font-size: 13px;
  color: var(--text-muted);
}

.card-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--text-primary);
}

.example-tag {
  cursor: pointer;
  max-width: 100%;
  white-space: normal;
  height: auto;
  line-height: 1.6;
  padding: 2px 10px;
}

.example-tag.is-disabled {
  cursor: not-allowed;
  opacity: 0.6;
}

.table-wrap {
  width: 100%;
  overflow-x: auto;
}

/* ── 智能问答 ── */
.ask-bar {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.ask-input {
  flex: 1 1 280px;
  min-width: 0;
}

.ask-examples {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.ask-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.history-count {
  font-size: 13px;
  color: var(--text-muted);
}

.ask-history {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.answer-card {
  border-radius: var(--radius-md);
  background: var(--bg-card-hover);
}

.asking-hint {
  margin-bottom: var(--space-2);
  font-size: 13px;
  color: var(--text-muted);
}

.answer-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.answer-question {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
  word-break: break-word;
}

.answer-tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.answer-text {
  margin: var(--space-3) 0 0;
  font-size: 14px;
  line-height: 1.7;
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.metric-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-3);
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.metric-value {
  font-size: 20px;
  font-weight: 700;
  line-height: 1.2;
  color: var(--primary);
  word-break: break-word;
}

.metric-label {
  font-size: 12px;
  color: var(--text-muted);
}

.truncated-alert {
  margin-top: var(--space-3);
}

.result-table {
  margin-top: var(--space-3);
}

.answer-explanation {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: var(--space-3);
  font-size: 12px;
  line-height: 1.6;
  color: var(--text-muted);
}

.answer-suggestions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: var(--space-3);
  padding-top: var(--space-3);
  border-top: 1px dashed var(--border);
}

.follow-up {
  display: flex;
  align-items: baseline;
  flex-wrap: wrap;
  gap: 6px;
  font-size: 13px;
}

.follow-up__title {
  font-weight: 600;
  color: var(--text-primary);
}

.follow-up__detail {
  color: var(--text-secondary);
  line-height: 1.6;
}

/* ── 智能建议 ── */
.suggestion-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.state-block {
  padding: var(--space-4) 0;
}

.suggestion-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: var(--space-4);
}

.suggestion-card {
  border-radius: var(--radius-md);
  border-left: 3px solid var(--primary);
}

.suggestion-card--critical {
  border-left-color: var(--danger);
}

.suggestion-card--warning {
  border-left-color: var(--warning);
}

.suggestion-card--info {
  border-left-color: var(--info);
}

.suggestion-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.suggestion-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--text-primary);
}

.suggestion-metric {
  margin-top: var(--space-2);
  font-size: 28px;
  font-weight: 700;
  line-height: 1.1;
  color: var(--text-primary);
}

.suggestion-detail {
  margin: var(--space-2) 0 0;
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-secondary);
  word-break: break-word;
}

.suggestion-foot {
  display: flex;
  justify-content: flex-end;
  margin-top: var(--space-3);
}

/* ── 智能导入 ── */
.tip-alert {
  border-radius: var(--radius-md);
}

.ai-upload {
  width: 100%;
}

.upload-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.stat-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: var(--space-3);
}

.stat-cell {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: var(--space-3) var(--space-4);
  background: var(--bg-card);
  border: 1px solid var(--border);
  border-radius: var(--radius-md);
}

.stat-cell--ok {
  border-color: var(--success-border);
  background: var(--success-bg);
}

.stat-cell--warn {
  border-color: var(--warning-border);
  background: var(--warning-bg);
}

.stat-cell--danger {
  border-color: var(--danger-border);
  background: var(--danger-bg);
}

.stat-value {
  font-size: 22px;
  font-weight: 700;
  line-height: 1.2;
  color: var(--text-primary);
}

.stat-label {
  font-size: 12px;
  color: var(--text-muted);
}

.analysis-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  font-size: 13px;
  color: var(--text-secondary);
}

.field-key {
  margin-left: 8px;
  font-size: 12px;
  color: var(--text-muted);
}

.field-note {
  margin-top: 4px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--el-color-warning);
}

.defaults-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: var(--space-3);
}

.default-item {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.default-label {
  flex: 0 0 auto;
  min-width: 72px;
  font-size: 13px;
  color: var(--text-secondary);
}

.unmapped-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.import-table :deep(.import-row--error) {
  --el-table-tr-bg-color: var(--danger-bg);
}

.import-table :deep(.import-row--duplicate) {
  --el-table-tr-bg-color: var(--warning-bg);
}

.issue-tags {
  display: flex;
  align-items: flex-start;
  flex-wrap: wrap;
  gap: 4px;
}

.import-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  padding-top: var(--space-2);
  border-top: 1px solid var(--border);
}

.import-hint {
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.6;
  flex: 1 1 240px;
}

.commit-card {
  border-radius: var(--radius-md);
}

.commit-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-2);
}

.commit-stats {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-4);
  font-size: 14px;
  color: var(--text-secondary);
}

.commit-stat strong {
  font-size: 18px;
  color: var(--text-primary);
}

.commit-stat--ok strong {
  color: var(--success);
}

.commit-errors {
  margin-top: var(--space-3);
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.error-list {
  margin: 0;
  padding: 8px 12px 8px 28px;
  max-height: 200px;
  overflow-y: auto;
  font-size: 13px;
  line-height: 1.7;
  color: var(--danger-text);
  background: var(--danger-bg);
  border: 1px solid var(--danger-border);
  border-radius: var(--radius-sm);
  word-break: break-word;
}

/* ── 智能导出 ── */
.export-input {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.export-examples {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--space-2);
}

.export-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
}

.export-tip {
  font-size: 12px;
  color: var(--text-muted);
  line-height: 1.6;
  flex: 1 1 240px;
}

.plan-card {
  border-radius: var(--radius-md);
}

.plan-head {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.plan-desc {
  margin-bottom: var(--space-3);
}

.field-tags {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.field-count {
  font-size: 12px;
  color: var(--text-muted);
}

.plan-explanation {
  display: flex;
  align-items: flex-start;
  gap: 6px;
  margin-top: var(--space-3);
  font-size: 13px;
  line-height: 1.7;
  color: var(--text-secondary);
}

.plan-alert {
  margin-top: var(--space-3);
  border-radius: var(--radius-md);
}

.plan-alert__hint {
  margin-top: 4px;
  font-size: 12px;
  color: var(--text-muted);
}

.plan-actions {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  flex-wrap: wrap;
  margin-top: var(--space-4);
}

/* ── 窄屏适配 ── */
@media (max-width: 768px) {
  .ai-page {
    padding: 0 var(--space-3);
  }

  .suggestion-grid {
    grid-template-columns: 1fr;
  }

  .answer-head {
    flex-direction: column;
  }
}
</style>
