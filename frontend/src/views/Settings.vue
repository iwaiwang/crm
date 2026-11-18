<template>
  <div class="settings-container">
    <el-card class="settings-card">
      <template #header>
        <div class="card-header">
          <span>系统设置</span>
        </div>
      </template>

      <el-tabs v-model="activeTab" type="border-card">
        <!-- 公司信息设置 -->
        <el-tab-pane label="公司信息" name="company">
          <el-form :model="companyForm" label-width="150px" size="large">
            <el-form-item label="公司名称">
              <el-input v-model="companyForm.company_name" placeholder="请输入公司名称" />
            </el-form-item>
            <el-form-item label="公司税号">
              <el-input v-model="companyForm.company_tax_id" placeholder="请输入公司税号" />
            </el-form-item>
            <el-form-item label="银行账号">
              <el-input v-model="companyForm.company_bank_account" placeholder="请输入银行账号" />
            </el-form-item>
            <el-form-item label="公司地址">
              <el-input v-model="companyForm.company_address" placeholder="请输入公司地址" />
            </el-form-item>
            <el-form-item label="公司电话">
              <el-input v-model="companyForm.company_phone" placeholder="请输入公司电话" />
            </el-form-item>
            <el-form-item label="公司邮箱">
              <el-input v-model="companyForm.company_email" type="email" placeholder="请输入公司邮箱" />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="saveCompanyInfo" :loading="saving">保存设置</el-button>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- AI 配置 -->
        <el-tab-pane label="AI 配置" name="ai">
          <el-form :model="aiForm" label-width="150px" size="large">
            <el-form-item label="服务状态">
              <el-tag :type="aiHealthStatus === 'healthy' ? 'success' : (aiHealthStatus === 'unhealthy' ? 'danger' : 'info')">
                {{ aiHealthStatus === 'healthy' ? '正常' : (aiHealthStatus === 'unhealthy' ? '异常' : '未检查') }}
              </el-tag>
              <span v-if="aiLastHealthCheck" style="margin-left: 10px; font-size: 12px; color: #909399">
                最后检查：{{ formatHealthTime(aiLastHealthCheck) }}
              </span>
              <el-button link type="primary" @click="checkAiService" style="margin-left: 10px">
                <el-icon><Refresh /></el-icon> 刷新状态
              </el-button>
            </el-form-item>
            <el-form-item label="启用 AI">
              <el-switch v-model="aiForm.enabled" active-text="开启" inactive-text="关闭" />
              <div class="form-tip">开启后可使用 AI 智能解析功能</div>
            </el-form-item>
            <el-form-item label="API 地址">
              <el-input v-model="aiForm.api_base_url" placeholder="https://coding.dashscope.aliyuncs.com/v1" />
              <div class="form-tip">阿里云 DashScope API 地址</div>
            </el-form-item>
            <el-form-item label="API Key">
              <el-input v-model="aiForm.api_key" type="password" placeholder="sk-..." show-password />
              <div class="form-tip">从阿里云 DashScope 控制台获取 API Key</div>
            </el-form-item>
            <el-form-item label="模型名称">
              <el-input v-model="aiForm.model" placeholder="qwen3.5-plus" />
              <div class="form-tip">推荐使用 qwen3.5-plus 或 qwen-vl-plus</div>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="saveAiConfig" :loading="savingAi">保存设置</el-button>
            </el-form-item>
          </el-form>
          <div class="ai-help">
            <h4>使用说明：</h4>
            <ol>
              <li>开通阿里云百炼服务：<a href="https://dashscope.console.aliyun.com/" target="_blank">https://dashscope.console.aliyun.com/</a></li>
              <li>创建 API Key 并复制保存</li>
              <li>在上方填写 API 地址和 API Key</li>
              <li>选择支持视觉的模型（推荐 qwen-vl-plus）</li>
            </ol>
            <p class="ai-help-tip">提示：新注册用户通常有免费额度可用于测试</p>
          </div>
        </el-tab-pane>

        <!-- 数据库配置 -->
        <el-tab-pane label="数据库配置" name="database">
          <el-form :model="databaseForm" label-width="150px" size="large">
            <el-form-item label="数据库目录">
              <el-input v-model="databaseForm.database_directory" placeholder="请输入数据库目录路径" />
              <div class="form-tip">数据库文件存储目录，修改后需要重启服务生效</div>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="saveDatabaseConfig" :loading="saving">保存设置</el-button>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- 报销设置 -->
        <el-tab-pane label="报销设置" name="reimbursement">
          <el-form :model="reimbursementForm" label-width="150px" size="large">
            <el-form-item label="提交人">
              <el-input model-value="自动记录为报销单创建人" disabled />
              <div class="form-tip">用户新增或 AI 录入报销单时，系统会自动把当前登录用户记录为提交人。</div>
            </el-form-item>
            <el-form-item label="默认审核人">
              <el-select
                v-model="reimbursementForm.default_approver_id"
                clearable
                filterable
                placeholder="请选择默认审核人"
                style="width: 100%"
              >
                <el-option
                  v-for="user in activeUsers"
                  :key="user.id"
                  :label="formatUserOption(user)"
                  :value="user.id"
                />
              </el-select>
              <div class="form-tip">管理员始终可以审核；这里选择的用户即使不是管理员，也可以查看报销单并审核通过或驳回。</div>
            </el-form-item>
            <el-form-item label="支付确认人">
              <el-select
                v-model="reimbursementForm.default_payer_id"
                clearable
                filterable
                placeholder="请选择支付确认人"
                style="width: 100%"
              >
                <el-option
                  v-for="user in activeUsers"
                  :key="user.id"
                  :label="formatUserOption(user)"
                  :value="user.id"
                />
              </el-select>
              <div class="form-tip">管理员始终可以确认支付；这里选择的用户即使不是管理员，也可以查看报销单并确认支付。</div>
            </el-form-item>
            <el-form-item label="支付方公司">
              <div class="payer-companies-box">
                <div class="payer-companies-list">
                  <el-tag
                    v-for="(name, index) in reimbursementForm.payer_companies"
                    :key="index"
                    closable
                    @close="removePayerCompany(index)"
                    style="margin-right: 8px; margin-bottom: 8px"
                  >
                    {{ name }}
                  </el-tag>
                </div>
                <div class="payer-companies-add">
                  <el-input
                    v-model="newPayerCompany"
                    placeholder="输入公司名称后回车或点击添加"
                    style="width: 320px"
                    @keyup.enter="addPayerCompany"
                  />
                  <el-button type="primary" plain @click="addPayerCompany">添加</el-button>
                </div>
                <div class="form-tip">这里维护本系统支持的所有支付方公司（比如多家关联公司共用一个 CRM 时）。新增报销单或 AI 录入时可从中选择支付方，报销管理列表和搜索也会按支付方区分。</div>
              </div>
            </el-form-item>
            <el-form-item label="费用分类">
              <div class="expense-categories-box">
                <el-table :data="reimbursementForm.expense_categories" border size="small" style="width: 100%; margin-bottom: 10px">
                  <el-table-column label="分类名称" min-width="160">
                    <template #default="{ row, $index }">
                      <el-input v-model="row.label" placeholder="分类显示名称" size="small" @change="markExpenseCategoryDirty($index)" />
                    </template>
                  </el-table-column>
                  <el-table-column label="标识 (value)" width="200">
                    <template #default="{ row, $index }">
                      <el-input
                        v-model="row.value"
                        placeholder="分类标识，保存后不可重复"
                        size="small"
                        @change="onExpenseCategoryValueChange($index)"
                      />
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="100" align="center">
                    <template #default="{ $index }">
                      <el-button link type="danger" size="small" @click="removeExpenseCategory($index)">删除</el-button>
                    </template>
                  </el-table-column>
                </el-table>
                <div class="expense-categories-add">
                  <el-input
                    v-model="newExpenseCategory"
                    placeholder="输入新分类名称后回车或点击添加"
                    style="width: 320px"
                    @keyup.enter="addExpenseCategory"
                  />
                  <el-button type="primary" plain @click="addExpenseCategory">添加</el-button>
                </div>
                <div class="form-tip">维护报销单可选的费用分类。修改「名称」只会改显示；修改「value」时，保存会自动把所有已使用旧 value 的历史报销单迁移到新 value，避免老数据找不到分类。</div>
              </div>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="saveReimbursementConfig" :loading="saving">保存设置</el-button>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- 证书设置 -->
        <el-tab-pane label="证书设置" name="certificate">
          <el-form :model="certificateForm" label-width="150px" size="large">
            <el-form-item label="一级审批人">
              <el-select
                v-model="certificateForm.first_approver_id"
                clearable
                filterable
                placeholder="请选择一级审批人（可选，管理员始终可审批）"
                style="width: 100%"
              >
                <el-option
                  v-for="user in activeUsers"
                  :key="user.id"
                  :label="formatUserOption(user)"
                  :value="user.id"
                />
              </el-select>
              <div class="form-tip">管理员始终可以审批；这里选择的用户即使不是管理员，也可以进行证书一级审批（pending→approved）。</div>
            </el-form-item>
            <el-form-item label="二级审批人">
              <el-select
                v-model="certificateForm.second_approver_id"
                clearable
                filterable
                placeholder="请选择二级审批人（可选，管理员始终可审批）"
                style="width: 100%"
              >
                <el-option
                  v-for="user in activeUsers"
                  :key="user.id"
                  :label="formatUserOption(user)"
                  :value="user.id"
                />
              </el-select>
              <div class="form-tip">管理员始终可以进行二级审批；这里选择的用户即使不是管理员，也可以签发证书（approved→active）。</div>
            </el-form-item>
            <el-form-item label="软件产品名称">
              <div class="certificate-products-box">
                <div class="payer-companies-list">
                  <div
                    v-for="(item, index) in certificateForm.product_names"
                    :key="item.name"
                    class="product-name-row"
                  >
                    <el-input v-model="item.name" placeholder="产品名称（证书上展示）" style="flex: 1" />
                    <el-input
                      v-model="item.code"
                      placeholder="产品代码，如 ofdconvert-standalone"
                      style="flex: 1"
                    />
                    <el-button link type="danger" @click="removeCertificateProduct(index)">删除</el-button>
                  </div>
                </div>
                <div class="payer-companies-add">
                  <el-input
                    v-model="newCertificateProduct"
                    placeholder="输入产品名称后回车或点击添加"
                    maxlength="200"
                    style="width: 360px"
                    @keyup.enter="addCertificateProduct"
                  />
                  <el-button type="primary" plain @click="addCertificateProduct">添加</el-button>
                </div>
                <div class="form-tip">这里维护证书申请中的常用产品；只有在此配置了产品代码的产品，才能在申请时被选择。</div>
              </div>
            </el-form-item>
            <template v-if="isAdmin">
              <el-divider content-position="left">许可证签发密钥</el-divider>
              <el-form-item label="密钥状态">
              <div class="signing-key-status">
                <el-tag :type="signingKeyStatus.configured ? 'success' : 'danger'">
                  {{ signingKeyStatus.configured ? '已配置' : '未配置' }}
                </el-tag>
                <template v-if="signingKeyStatus.configured">
                  <span>算法：{{ signingKeyStatus.algorithm }}</span>
                  <span>导入时间：{{ formatHealthTime(signingKeyStatus.imported_at) }}</span>
                  <code>{{ signingKeyStatus.fingerprint }}</code>
                </template>
              </div>
              <div class="form-tip">该公钥将内置到各产品程序中；私钥仅在 CRM 内加密保存并用于签发 license.lic。</div>
              </el-form-item>
              <el-form-item label="RSA 私钥">
              <input ref="privateKeyInput" class="key-file-input" type="file" accept=".pem,.key" @change="handlePrivateKeyFile" />
              <div class="form-tip">支持 PKCS#8 或传统 PEM 私钥，RSA 密钥长度至少 2048 位。</div>
              </el-form-item>
              <el-form-item label="RSA 公钥">
              <input ref="publicKeyInput" class="key-file-input" type="file" accept=".pem,.pub" @change="handlePublicKeyFile" />
              <div class="form-tip">公钥必须与上面的私钥匹配，系统会在导入时自动校验。</div>
              </el-form-item>
              <el-form-item label="私钥密码">
              <el-input
                v-model="certificateForm.private_key_password"
                type="password"
                show-password
                clearable
                placeholder="私钥未加密时留空"
              />
              </el-form-item>
              <el-form-item>
              <el-button type="warning" @click="handleImportSigningKey" :loading="importingSigningKey">
                {{ signingKeyStatus.configured ? '更换密钥对' : '导入密钥对' }}
              </el-button>
              <el-button v-if="signingKeyStatus.configured" @click="handleDownloadPublicKey">下载公钥</el-button>
              </el-form-item>
              <el-alert
                v-if="signingKeyStatus.configured"
                title="更换密钥后，使用旧公钥的程序无法验证新许可证；需要同步更新程序内置公钥并重新签发许可证。"
                type="warning"
                :closable="false"
                show-icon
                style="margin-bottom: 20px"
              />
            </template>
            <el-form-item>
              <el-button type="primary" @click="saveCertificateConfig" :loading="saving">保存设置</el-button>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- 功能开关 -->
        <el-tab-pane label="功能开关" name="features">
          <el-form :model="featureForm" label-width="150px" size="large">
            <el-form-item label="OCR 功能">
              <el-switch v-model="featureForm.ocr_enabled" active-text="开启" inactive-text="关闭" />
              <div class="form-tip">开启后可使用发票 OCR 识别功能</div>
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="saveFeatures" :loading="saving">保存设置</el-button>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- 高级设置 -->
        <el-tab-pane label="高级设置" name="advanced">
          <el-form :model="advancedForm" label-width="150px" size="large">
            <el-form-item label="文件上传目录">
              <el-input v-model="advancedForm.upload_directory" placeholder="文件上传存储目录" />
              <div class="form-tip">
                实际目录：<code class="dir-path">{{ actualUploadDir }}</code>
                <el-button link type="primary" @click="loadUploadDir" style="margin-left: 10px">
                  <el-icon><Refresh /></el-icon> 刷新
                </el-button>
              </div>
            </el-form-item>
            <el-form-item label="头像目录">
              <el-input :model-value="actualUploadDir + '/avatars'" disabled />
            </el-form-item>
            <el-form-item label="合同目录">
              <el-input :model-value="actualUploadDir + '/contracts'" disabled />
            </el-form-item>
            <el-form-item label="发票目录">
              <el-input :model-value="actualUploadDir + '/invoices'" disabled />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" @click="saveAdvancedConfig" :loading="saving">保存设置</el-button>
              <el-button type="warning" @click="showCleanupDialog = true" :loading="cleaning">
                <el-icon><Delete /></el-icon> 清理未使用文件
              </el-button>
            </el-form-item>
          </el-form>
          <el-divider />
          <el-table :data="settingsList" style="width: 100%" border>
            <el-table-column prop="key" label="设置键" width="200" />
            <el-table-column prop="value" label="设置值" />
            <el-table-column prop="value_type" label="类型" width="100" />
            <el-table-column prop="description" label="描述" width="200" />
            <el-table-column label="操作" width="150" fixed="right">
              <template #default="scope">
                <el-button link type="primary" @click="editSetting(scope.row)">编辑</el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>
        <!-- 系统维护 -->
        <el-tab-pane label="系统维护" name="maintenance">
          <div class="maintenance-section">
            <!-- 磁盘使用情况 -->
            <el-card shadow="never" class="maintenance-card">
              <template #header>
                <div class="maintenance-card-header">
                  <span>磁盘使用情况</span>
                  <el-button link type="primary" @click="loadDiskUsage" :loading="loadingDisk">
                    <el-icon><Refresh /></el-icon> 刷新
                  </el-button>
                </div>
              </template>
              <div class="disk-usage-grid">
                <div class="disk-item">
                  <div class="disk-item-icon" style="background: #ecf5ff">
                    <el-icon :size="24" color="#409eff"><Coin /></el-icon>
                  </div>
                  <div class="disk-item-info">
                    <div class="disk-item-label">数据库</div>
                    <div class="disk-item-value">{{ formatFileSize(diskUsage.db_size) }}</div>
                  </div>
                </div>
                <div class="disk-item">
                  <div class="disk-item-icon" style="background: #f0f9eb">
                    <el-icon :size="24" color="#67c23a"><Folder /></el-icon>
                  </div>
                  <div class="disk-item-info">
                    <div class="disk-item-label">上传文件</div>
                    <div class="disk-item-value">{{ formatFileSize(diskUsage.uploads_size) }}</div>
                  </div>
                </div>
                <div class="disk-item">
                  <div class="disk-item-icon" style="background: #fdf6ec">
                    <el-icon :size="24" color="#e6a23c"><Box /></el-icon>
                  </div>
                  <div class="disk-item-info">
                    <div class="disk-item-label">备份文件 ({{ diskUsage.backup_count }} 份)</div>
                    <div class="disk-item-value">{{ formatFileSize(diskUsage.backups_size) }}</div>
                  </div>
                </div>
                <div class="disk-item disk-item-total">
                  <div class="disk-item-icon" style="background: #fef0f0">
                    <el-icon :size="24" color="#f56c6c"><DataLine /></el-icon>
                  </div>
                  <div class="disk-item-info">
                    <div class="disk-item-label">总计占用</div>
                    <div class="disk-item-value">{{ formatFileSize(diskUsage.total_size) }}</div>
                  </div>
                </div>
              </div>
              <el-progress
                v-if="diskUsage.total_size > 0"
                :percentage="Math.round(diskUsage.db_size / diskUsage.total_size * 100)"
                :color="['#409eff', '#67c23a', '#e6a23c']"
                style="margin-top: 16px"
              >
                <template #default="{ percentage }">
                  <span style="font-size: 12px; color: #909399">
                    数据库占比 {{ percentage }}%，上传文件 {{ Math.round(diskUsage.uploads_size / diskUsage.total_size * 100) }}%，备份 {{ Math.round(diskUsage.backups_size / diskUsage.total_size * 100) }}%
                  </span>
                </template>
              </el-progress>
            </el-card>

            <!-- 数据备份 -->
            <el-card shadow="never" class="maintenance-card">
              <template #header>
                <div class="maintenance-card-header">
                  <span>数据备份</span>
                </div>
              </template>
              <div class="backup-section">
                <div class="backup-desc">
                  <p>手动创建数据库和上传文件的完整备份。备份文件保存在服务器 <code>backups/</code> 目录下，自动保留最近 7 天。</p>
                </div>
                <el-button type="primary" @click="handleBackup" :loading="backingUp">
                  <el-icon><Box /></el-icon> 立即备份
                </el-button>
              </div>
              <el-divider />
              <div class="backup-info">
                <div class="backup-info-item">
                  <span class="backup-info-label">备份目录：</span>
                  <code>backups/</code>（位于项目根目录，每次备份创建时间戳子目录）
                </div>
                <div class="backup-info-item">
                  <span class="backup-info-label">保留策略：</span>
                  <span>自动保留最近 7 天的备份，超过 7 天的自动清理</span>
                </div>
                <div class="backup-info-item">
                  <span class="backup-info-label">恢复方法：</span>
                  <span>将备份目录中的 <code>crm.db</code> 复制回 <code>data/</code> 目录，重启容器即可。上传文件解压 <code>uploads.tar.gz</code> 到 <code>data/uploads/</code></span>
                </div>
              </div>
            </el-card>
          </div>
        </el-tab-pane>
      </el-tabs>
    </el-card>

    <!-- 编辑设置对话框 -->
    <el-dialog v-model="editDialogVisible" title="编辑设置" width="500px">
      <el-form :model="editingSetting" label-width="100px">
        <el-form-item label="设置键">
          <el-input v-model="editingSetting.key" disabled />
        </el-form-item>
        <el-form-item label="设置值">
          <el-input v-model="editingSetting.value" type="textarea" :rows="3" />
        </el-form-item>
        <el-form-item label="描述">
          <el-input v-model="editingSetting.description" :rows="2" type="textarea" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editDialogVisible = false">取消</el-button>
        <el-button type="primary" @click="saveEditSetting">确定</el-button>
      </template>
    </el-dialog>

    <!-- 清理文件确认对话框 -->
    <el-dialog v-model="showCleanupDialog" title="清理未使用文件" width="500px">
      <div class="cleanup-info">
        <p>系统将清理以下未使用的文件：</p>
        <ul>
          <li>未关联用户的头像文件</li>
          <li>未关联合同的上传文件</li>
        </ul>
        <p class="cleanup-tip">注意：发票文件不会被清理（因为发票可独立存在）</p>
        <p class="cleanup-tip">注意：此操作不可恢复，请确认后再执行！</p>
      </div>
      <template #footer>
        <el-button @click="showCleanupDialog = false">取消</el-button>
        <el-button type="danger" @click="handleCleanup" :loading="cleaning">确定清理</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { computed, ref, reactive, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Refresh, Delete, Folder, Box, Coin, DataLine } from '@element-plus/icons-vue'
import { createSetting, getSettings, getCompanyInfo, getUploadDirectory, updateSetting, initSettings, cleanupUnusedFiles, getDiskUsage, createBackup } from '@/api/setting'
import { migrateReimbursementExpenseCategory } from '@/api/reimbursement'
import { getAIServiceStatus, saveAiConfig as apiSaveAiConfig } from '@/api/document'
import { getUserList } from '@/api/user'
import { downloadSigningPublicKey, getSigningKeyStatus, importSigningKey } from '@/api/certificate'
import { formatDate, parseBackendDate } from '@/utils/datetime'

const activeTab = ref('company')
const saving = ref(false)
const settingsList = ref([])
const editDialogVisible = ref(false)
const editingSetting = ref({})
const savingAi = ref(false)
const aiHealthStatus = ref('unknown')
const aiLastHealthCheck = ref(null)
const actualUploadDir = ref('')
const showCleanupDialog = ref(false)
const cleaning = ref(false)
const loadingDisk = ref(false)
const backingUp = ref(false)
const users = ref([])
const currentUser = (() => {
  try {
    return JSON.parse(localStorage.getItem('user') || '{}')
  } catch {
    return {}
  }
})()
const isAdmin = computed(() => currentUser.role === 'admin')
const importingSigningKey = ref(false)
const privateKeyFile = ref(null)
const publicKeyFile = ref(null)
const privateKeyInput = ref(null)
const publicKeyInput = ref(null)
const signingKeyStatus = reactive({
  configured: false,
  algorithm: '',
  fingerprint: '',
  imported_at: null,
})
const diskUsage = reactive({
  db_size: 0,
  uploads_size: 0,
  backups_size: 0,
  total_size: 0,
  backup_count: 0,
})

const isAuthError = (error) => {
  const status = error?.response?.status
  return status === 401 || status === 403
}

// 公司信息表单
const companyForm = reactive({
  company_name: '',
  company_tax_id: '',
  company_bank_account: '',
  company_address: '',
  company_phone: '',
  company_email: '',
})

// 数据库配置表单
const databaseForm = reactive({
  database_directory: '',
})

// AI 配置表单
const aiForm = reactive({
  enabled: true,
  api_base_url: '',
  api_key: '',
  model: '',
})

// 功能开关表单
const featureForm = reactive({
  ocr_enabled: true,
})

// 报销设置表单
const reimbursementForm = reactive({
  default_approver_id: '',
  default_payer_id: '',
  payer_companies: [],
  expense_categories: [],
})

// 证书设置表单
const certificateForm = reactive({
  first_approver_id: '',
  second_approver_id: '',
  product_names: [],
  private_key_password: '',
})

// 按名称去重：模板用 :key="item.name"，重名会产生重复 key 并可能删错行。
// 旧实现靠加载时的 new Set 达到同样效果，本次在加载与保存两端都保证。
const dedupeProductsByName = (list) => {
  const seen = new Set()
  return (list || []).filter(entry => {
    const name = (entry?.name || '').trim()
    if (!name || seen.has(name)) return false
    seen.add(name)
    return true
  })
}

const newCertificateProduct = ref('')

const addCertificateProduct = () => {
  const name = (newCertificateProduct.value || '').trim()
  if (!name) return
  if (certificateForm.product_names.some(entry => entry.name === name)) {
    ElMessage.warning('该产品名称已存在')
    return
  }
  certificateForm.product_names.push({ name, code: '' })
  newCertificateProduct.value = ''
}

const removeCertificateProduct = (index) => {
  certificateForm.product_names.splice(index, 1)
}

const handlePrivateKeyFile = (event) => {
  privateKeyFile.value = event.target.files?.[0] || null
}

const handlePublicKeyFile = (event) => {
  publicKeyFile.value = event.target.files?.[0] || null
}

const loadSigningKeyStatus = async () => {
  try {
    const status = await getSigningKeyStatus()
    Object.assign(signingKeyStatus, status)
  } catch (error) {
    if (!isAuthError(error)) {
      console.error('加载签发密钥状态失败:', error)
    }
  }
}

const handleImportSigningKey = async () => {
  if (!privateKeyFile.value || !publicKeyFile.value) {
    ElMessage.warning('请选择匹配的 RSA 私钥和公钥文件')
    return
  }

  let replaceExisting = false
  if (signingKeyStatus.configured) {
    try {
      await ElMessageBox.confirm(
        '更换密钥后，旧程序无法验证新许可证。请确认已经安排更新所有产品中的内置公钥。',
        '确认更换签发密钥',
        { confirmButtonText: '确认更换', cancelButtonText: '取消', type: 'warning' }
      )
      replaceExisting = true
    } catch {
      return
    }
  }

  importingSigningKey.value = true
  try {
    const formData = new FormData()
    formData.append('private_key', privateKeyFile.value)
    formData.append('public_key', publicKeyFile.value)
    formData.append('private_key_password', certificateForm.private_key_password || '')
    formData.append('replace_existing', String(replaceExisting))
    const status = await importSigningKey(formData)
    Object.assign(signingKeyStatus, status)
    certificateForm.private_key_password = ''
    privateKeyFile.value = null
    publicKeyFile.value = null
    if (privateKeyInput.value) privateKeyInput.value.value = ''
    if (publicKeyInput.value) publicKeyInput.value.value = ''
    ElMessage.success('签发密钥对导入成功')
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || '密钥对导入失败')
  } finally {
    importingSigningKey.value = false
  }
}

const handleDownloadPublicKey = async () => {
  try {
    const blob = await downloadSigningPublicKey()
    const url = window.URL.createObjectURL(blob)
    const link = document.createElement('a')
    link.href = url
    link.download = 'license_public_key.pem'
    link.click()
    window.URL.revokeObjectURL(url)
  } catch (error) {
    ElMessage.error(error.response?.data?.detail || '公钥下载失败')
  }
}

const newPayerCompany = ref('')
const newExpenseCategory = ref('')

const addPayerCompany = () => {
  const name = (newPayerCompany.value || '').trim()
  if (!name) return
  if (reimbursementForm.payer_companies.some(item => item === name)) {
    ElMessage.warning('该公司已存在')
    return
  }
  reimbursementForm.payer_companies.push(name)
  newPayerCompany.value = ''
}

const removePayerCompany = (index) => {
  reimbursementForm.payer_companies.splice(index, 1)
}

const addExpenseCategory = () => {
  const label = (newExpenseCategory.value || '').trim()
  if (!label) return
  if (reimbursementForm.expense_categories.some(item => item.label === label || item.value === label)) {
    ElMessage.warning('该分类已存在')
    return
  }
  reimbursementForm.expense_categories.push({ value: label, label, _original_value: label })
  newExpenseCategory.value = ''
}

const removeExpenseCategory = (index) => {
  reimbursementForm.expense_categories.splice(index, 1)
}

const onExpenseCategoryValueChange = (index) => {
  // 仅记录，保存时统一处理迁移
}

// 把加载到的分类每项加 _original_value，用于检测 value 是否被改过
const tagOriginalValues = () => {
  reimbursementForm.expense_categories.forEach(item => {
    if (!Object.prototype.hasOwnProperty.call(item, '_original_value')) {
      item._original_value = item.value
    }
  })
}

// 高级设置表单
const advancedForm = reactive({
  upload_directory: '',
})

const activeUsers = computed(() => users.value.filter(user => user.is_active))

const formatUserOption = (user) => {
  const roleLabel = user.role === 'admin' ? '管理员' : '普通用户'
  return `${user.username}（${roleLabel}）`
}

// 加载设置
const loadSettings = async () => {
  try {
    // 加载公司信息
    const companyData = await getCompanyInfo()
    if (companyData) {
      Object.assign(companyForm, companyData)
    }

    // 加载所有设置
    const response = await getSettings({ page: 1, page_size: 100 })
    let runtimeDirectories = null
    try {
      runtimeDirectories = await getUploadDirectory()
    } catch (error) {
      runtimeDirectories = null
    }
    settingsList.value = response.items || []

    // 查找数据库目录设置
    const dbSetting = response.items?.find(item => item.key === 'database_directory')
    if (dbSetting) {
      databaseForm.database_directory = dbSetting.value || runtimeDirectories?.database_directory || ''
    } else {
      databaseForm.database_directory = runtimeDirectories?.database_directory || ''
    }

    // 查找功能开关设置
    const ocrSetting = response.items?.find(item => item.key === 'ocr_enabled')
    if (ocrSetting) {
      featureForm.ocr_enabled = ocrSetting.value === 'true'
    }

    // 查找报销设置
    const reimbursementApproverSetting = response.items?.find(item => item.key === 'reimbursement_default_approver_id')
    const reimbursementPayerSetting = response.items?.find(item => item.key === 'reimbursement_default_payer_id')
    reimbursementForm.default_approver_id = reimbursementApproverSetting?.value || ''
    reimbursementForm.default_payer_id = reimbursementPayerSetting?.value || ''
    const payerCompaniesSetting = response.items?.find(item => item.key === 'reimbursement_payer_companies')
    let payerCompanies = []
    if (payerCompaniesSetting?.value) {
      try {
        const parsed = JSON.parse(payerCompaniesSetting.value)
        if (Array.isArray(parsed)) {
          payerCompanies = parsed.map(v => String(v).trim()).filter(Boolean)
        }
      } catch (e) {
        payerCompanies = []
      }
    }
    reimbursementForm.payer_companies = payerCompanies

    const expenseCategoriesSetting = response.items?.find(item => item.key === 'reimbursement_expense_categories')
    let expenseCategories = []
    if (expenseCategoriesSetting?.value) {
      try {
        const parsed = JSON.parse(expenseCategoriesSetting.value)
        if (Array.isArray(parsed)) {
          expenseCategories = parsed
            .map(item => {
              if (typeof item === 'string') {
                const v = item.trim()
                return v ? { value: v, label: v } : null
              }
              if (item && typeof item === 'object') {
                const value = String(item.value || '').trim()
                const label = String(item.label || value || '').trim()
                if (value) return { value, label: label || value }
              }
              return null
            })
            .filter(Boolean)
        }
      } catch (e) {
        expenseCategories = []
      }
    }
    reimbursementForm.expense_categories = expenseCategories
    tagOriginalValues()

    // 查找证书设置
    const certFirstApproverSetting = response.items?.find(item => item.key === 'cert_first_approver_id')
    if (certFirstApproverSetting) {
      certificateForm.first_approver_id = certFirstApproverSetting.value || ''
    }
    const certSecondApproverSetting = response.items?.find(item => item.key === 'cert_second_approver_id')
    if (certSecondApproverSetting) {
      certificateForm.second_approver_id = certSecondApproverSetting.value || ''
    }
    const certProductNamesSetting = response.items?.find(item => item.key === 'cert_product_names')
    try {
      const parsed = JSON.parse(certProductNamesSetting?.value || '[]')
      certificateForm.product_names = Array.isArray(parsed)
        ? dedupeProductsByName(
            parsed.map(entry => {
              if (entry && typeof entry === 'object') {
                return { name: String(entry.name ?? '').trim(), code: String(entry.code ?? '').trim() }
              }
              return { name: String(entry ?? '').trim(), code: '' }
            })
          )
        : []
    } catch {
      certificateForm.product_names = []
    }

    // 查找文件目录设置
    const uploadSetting = response.items?.find(item => item.key === 'upload_directory')
    if (uploadSetting) {
      advancedForm.upload_directory = uploadSetting.value || runtimeDirectories?.upload_directory || ''
    } else {
      advancedForm.upload_directory = runtimeDirectories?.upload_directory || ''
    }

    actualUploadDir.value = runtimeDirectories?.upload_directory || advancedForm.upload_directory || ''
  } catch (error) {
    console.error('加载设置失败:', error)
    if (!isAuthError(error)) {
      ElMessage.error('加载设置失败：' + (error.message || '未知错误'))
    }
  }
}

const loadUsers = async () => {
  try {
    users.value = await getUserList()
  } catch (error) {
    console.error('加载用户列表失败:', error)
    if (!isAuthError(error)) {
      ElMessage.error('加载用户列表失败')
    }
  }
}

// 加载实际上传目录
const loadUploadDirLegacy = async () => {
  try {
    const data = await getUploadDirectory()
    actualUploadDir.value = data.upload_directory || ''
    if (!databaseForm.database_directory) {
      databaseForm.database_directory = data.database_directory || ''
    }
    if (!advancedForm.upload_directory) {
      advancedForm.upload_directory = data.upload_directory || ''
    }
  } catch (error) {
    // API 可能不存在（后端未重启），使用设置中的值
    actualUploadDir.value = advancedForm.upload_directory || ''
  }
}

// 清理未使用的文件
const loadUploadDir = () => {
  actualUploadDir.value = advancedForm.upload_directory || ''
}

const handleCleanup = async () => {
  try {
    await ElMessageBox.confirm('确定要清理未使用的文件吗？此操作不可恢复！', '警告', {
      type: 'warning'
    })
    cleaning.value = true
    const result = await cleanupUnusedFiles()
    ElMessage.success(`清理完成！共删除 ${result.deleted_count} 个文件，释放 ${formatFileSize(result.deleted_size)} 空间`)
    showCleanupDialog.value = false
  } catch (error) {
    if (error !== 'cancel') {
      console.error('清理文件失败:', error)
      ElMessage.error(error.response?.data?.detail || '清理失败')
    }
  } finally {
    cleaning.value = false
  }
}

// 格式化文件大小
const formatFileSize = (bytes) => {
  if (bytes === 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return (bytes / Math.pow(k, i)).toFixed(2) + ' ' + sizes[i]
}

// 检查 AI 服务状态
const checkAiService = async () => {
  try {
    const status = await getAIServiceStatus()
    aiHealthStatus.value = status.health_status || 'unknown'
    aiLastHealthCheck.value = status.last_health_check
    aiForm.enabled = status.enabled
    aiForm.api_base_url = status.api_base_url || ''
    aiForm.model = status.model || ''
    aiForm.api_key = status.has_api_key ? 'saved-but-hidden' : ''
  } catch (error) {
    console.error('检查 AI 服务失败:', error)
    if (isAuthError(error)) {
      return
    }
    aiHealthStatus.value = 'unhealthy'
  }
}

// 格式化健康检查时间
const formatHealthTime = (isoString) => {
  if (!isoString) return '从未'
  const date = parseBackendDate(isoString)
  if (!date) return '从未'
  const now = new Date()
  const diff = now - date

  if (diff < 60000) return '刚刚'
  if (diff < 3600000) return `${Math.floor(diff / 60000)}分钟前`
  if (diff < 86400000) return `${Math.floor(diff / 3600000)}小时前`
  return formatDate(isoString)
}

// 保存 AI 配置
const saveAiConfig = async () => {
  savingAi.value = true
  try {
    const config = {
      service_type: 'openai_compatible',
      api_base_url: aiForm.api_base_url,
      api_key: aiForm.api_key === 'saved-but-hidden' ? '' : aiForm.api_key,
      model: aiForm.model,
      enabled: aiForm.enabled,
    }
    await apiSaveAiConfig(config)
    ElMessage.success('AI 配置保存成功')
    await checkAiService()
  } catch (error) {
    console.error('保存 AI 配置失败:', error)
    ElMessage.error(error.response?.data?.detail || '保存失败')
  } finally {
    savingAi.value = false
  }
}

// 保存公司信息
const saveCompanyInfo = async () => {
  saving.value = true
  try {
    const settingsToUpdate = [
      { key: 'company_name', value: companyForm.company_name, description: '公司名称', is_public: true },
      { key: 'company_tax_id', value: companyForm.company_tax_id, description: '公司税号', is_public: true },
      { key: 'company_bank_account', value: companyForm.company_bank_account, description: '公司银行账号', is_public: true },
      { key: 'company_address', value: companyForm.company_address, description: '公司地址', is_public: true },
      { key: 'company_phone', value: companyForm.company_phone, description: '公司电话', is_public: true },
      { key: 'company_email', value: companyForm.company_email, description: '公司邮箱', is_public: true },
    ]

    for (const setting of settingsToUpdate) {
      try {
        await updateSetting(setting.key, setting)
      } catch {
        // 如果设置不存在则创建
        await initSettings()
        await updateSetting(setting.key, setting)
      }
    }

    ElMessage.success('公司信息保存成功')
  } catch (error) {
    console.error('保存公司信息失败:', error)
    ElMessage.error('保存失败：' + (error.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

// 保存数据库配置
const saveDatabaseConfig = async () => {
  saving.value = true
  try {
    await updateSetting('database_directory', {
      value: databaseForm.database_directory,
      description: '数据库目录',
      is_public: false,
    })
    ElMessage.success('数据库配置保存成功')
  } catch (error) {
    console.error('保存数据库配置失败:', error)
    ElMessage.error('保存失败：' + (error.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

// 保存功能开关
const saveFeatures = async () => {
  saving.value = true
  try {
    await updateSetting('ocr_enabled', {
      value: featureForm.ocr_enabled ? 'true' : 'false',
      description: '是否启用 OCR 功能',
      is_public: false,
      value_type: 'boolean',
    })
    ElMessage.success('功能开关保存成功')
  } catch (error) {
    console.error('保存功能开关失败:', error)
    ElMessage.error('保存失败：' + (error.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

const upsertSetting = async (key, payload) => {
  try {
    await updateSetting(key, payload)
  } catch (error) {
    if (error?.response?.status !== 404) {
      throw error
    }
    await createSetting({ key, ...payload })
  }
}

// 保存报销设置
const saveReimbursementConfig = async () => {
  saving.value = true
  try {
    await upsertSetting('reimbursement_default_approver_id', {
      value: reimbursementForm.default_approver_id || '',
      description: '默认报销审核人',
      is_public: false,
      value_type: 'string',
    })
    await upsertSetting('reimbursement_default_payer_id', {
      value: reimbursementForm.default_payer_id || '',
      description: '默认报销支付确认人',
      is_public: false,
      value_type: 'string',
    })
    await upsertSetting('reimbursement_payer_companies', {
      value: JSON.stringify(reimbursementForm.payer_companies || []),
      description: '报销支付方公司名称列表',
      is_public: true,
      value_type: 'json',
    })
    await upsertSetting('reimbursement_expense_categories', {
      value: JSON.stringify((reimbursementForm.expense_categories || []).map(item => ({ value: item.value, label: item.label }))),
      description: '报销费用分类列表',
      is_public: true,
      value_type: 'json',
    })
    // 检测分类 value 是否被修改过，需要把已有报销单的旧 value 也迁移到新 value
    const migrations = []
    const seenNewValues = new Set()
    for (const item of reimbursementForm.expense_categories || []) {
      const oldValue = item._original_value
      const newValue = (item.value || '').trim()
      if (!newValue) {
        ElMessage.warning(`分类「${item.label || oldValue}」的 value 不能为空`)
        saving.value = false
        return
      }
      if (seenNewValues.has(newValue)) {
        ElMessage.warning(`分类 value「${newValue}」重复，请改成唯一值`)
        saving.value = false
        return
      }
      seenNewValues.add(newValue)
      if (oldValue && oldValue !== newValue) {
        migrations.push({ oldValue, newValue })
      }
    }
    if (migrations.length) {
      try {
        let totalUpdated = 0
        for (const m of migrations) {
          const res = await migrateReimbursementExpenseCategory(m.oldValue, m.newValue)
          totalUpdated += res.updated || 0
        }
        ElMessage.success(`报销设置保存成功，已迁移 ${totalUpdated} 张历史报销单的 expense_category`)
      } catch (error) {
        ElMessage.warning(`报销设置已保存，但部分历史报销单迁移失败：${error.response?.data?.detail || error.message}`)
      }
    } else {
      ElMessage.success('报销设置保存成功')
    }
    // 迁移完成后，把当前 value 标记为新的 original
    tagOriginalValues()
    await loadSettings()
  } catch (error) {
    console.error('保存报销设置失败:', error)
    ElMessage.error(error.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

// 保存证书设置
const saveCertificateConfig = async () => {
  saving.value = true
  try {
    await upsertSetting('cert_first_approver_id', {
      value: certificateForm.first_approver_id || '',
      description: '证书一级审批人',
      is_public: false,
      value_type: 'string',
    })
    await upsertSetting('cert_second_approver_id', {
      value: certificateForm.second_approver_id || '',
      description: '证书二级审批人',
      is_public: false,
      value_type: 'string',
    })
    await upsertSetting('cert_product_names', {
      value: JSON.stringify(dedupeProductsByName(certificateForm.product_names)),
      description: '证书管理中的软件产品名称与产品代码列表',
      is_public: false,
      value_type: 'json',
    })
    ElMessage.success('证书设置保存成功')
  } catch (error) {
    console.error('保存证书设置失败:', error)
    ElMessage.error(error.response?.data?.detail || '保存失败')
  } finally {
    saving.value = false
  }
}

// 保存高级配置
const saveAdvancedConfig = async () => {
  saving.value = true
  try {
    await updateSetting('upload_directory', {
      value: advancedForm.upload_directory,
      description: '文件上传目录',
      is_public: false,
    })
    ElMessage.success('文件目录配置保存成功')
  } catch (error) {
    console.error('保存文件目录配置失败:', error)
    ElMessage.error('保存失败：' + (error.message || '未知错误'))
  } finally {
    saving.value = false
  }
}

// 编辑设置
const editSetting = (setting) => {
  editingSetting.value = { ...setting }
  editDialogVisible.value = true
}

// 保存编辑的设置
const saveEditSetting = async () => {
  try {
    await updateSetting(editingSetting.value.key, editingSetting.value)
    ElMessage.success('设置更新成功')
    editDialogVisible.value = false
    loadSettings()
  } catch (error) {
    console.error('更新设置失败:', error)
    ElMessage.error('更新失败：' + (error.message || '未知错误'))
  }
}

// 磁盘使用情况
const loadDiskUsage = async () => {
  loadingDisk.value = true
  try {
    const data = await getDiskUsage()
    Object.assign(diskUsage, data)
  } catch (error) {
    console.error('加载磁盘使用情况失败:', error)
    ElMessage.error('加载磁盘使用情况失败')
  } finally {
    loadingDisk.value = false
  }
}

// 手动备份
const handleBackup = async () => {
  try {
    await ElMessageBox.confirm(
      '确定要立即创建数据备份吗？备份会包含数据库和所有上传文件。',
      '确认备份',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'info' }
    )
    backingUp.value = true
    const result = await createBackup()
    ElMessage.success(`备份完成！已保存到 backups/${result.backup_dir}`)
    if (result.deleted_old_backups > 0) {
      ElMessage.info(`已自动清理 ${result.deleted_old_backups} 个旧备份`)
    }
    loadDiskUsage()
  } catch (error) {
    if (error !== 'cancel') {
      console.error('备份失败:', error)
      ElMessage.error(error.response?.data?.detail || '备份失败')
    }
  } finally {
    backingUp.value = false
  }
}

onMounted(() => {
  loadSettings()
  loadUsers()
  if (isAdmin.value) loadSigningKeyStatus()
  checkAiService()
  loadDiskUsage()
})
</script>

<style scoped>
.settings-container {
  padding: 20px;
}

.settings-card {
  max-width: 1200px;
  margin: 0 auto;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.form-tip {
  font-size: 12px;
  color: #909399;
  margin-top: 5px;
}

.signing-key-status {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 8px;
  width: 100%;
}

.signing-key-status code {
  max-width: 100%;
  overflow-wrap: anywhere;
  color: #606266;
}

.key-file-input {
  width: 100%;
  padding: 8px;
  border: 1px solid #dcdfe6;
  border-radius: 4px;
}

:deep(.el-tabs__content) {
  padding: 20px;
}

.ai-help {
  background-color: #f5f7fa;
  padding: 16px;
  border-radius: 8px;
  margin-top: 10px;
}

.ai-help h4 {
  margin: 0 0 8px 0;
  color: #303133;
  font-size: 14px;
}

.ai-help ol {
  margin: 0;
  padding-left: 20px;
  color: #606266;
  font-size: 13px;
}

.ai-help li {
  margin-bottom: 6px;
}

.ai-help a {
  color: #409eff;
}

.ai-help-tip {
  margin-top: 12px;
  padding: 8px 12px;
  background-color: #ecf5ff;
  border-radius: 4px;
  color: #409eff;
  font-size: 13px;
}

.dir-path {
  font-family: 'Consolas', 'Monaco', monospace;
  font-size: 12px;
  color: #606266;
  background-color: #f5f7fa;
  padding: 2px 6px;
  border-radius: 3px;
}

.cleanup-info {
  color: #606266;
  font-size: 14px;
}

.cleanup-info ul {
  margin: 10px 0;
  padding-left: 20px;
}

.cleanup-info li {
  margin-bottom: 6px;
}

.cleanup-tip {
  margin-top: 12px;
  padding: 8px 12px;
  background-color: #fef0f0;
  border-radius: 4px;
  color: #f56c6c;
  font-size: 13px;
}

.payer-companies-box {
  width: 100%;
}

.certificate-products-box {
  width: 100%;
}

.payer-companies-list {
  min-height: 32px;
  padding: 8px;
  border: 1px dashed #dcdfe6;
  border-radius: 6px;
  background: #fafafa;
  margin-bottom: 10px;
}

.payer-companies-add {
  display: flex;
  gap: 10px;
  align-items: center;
}

.product-name-row {
  display: flex;
  gap: 8px;
  align-items: center;
  margin-bottom: 8px;
}

.expense-categories-box {
  width: 100%;
}

.expense-categories-add {
  display: flex;
  gap: 10px;
  align-items: center;
}

.category-value {
  font-family: monospace;
  color: #909399;
  font-size: 12px;
}

.maintenance-section {
  display: flex;
  flex-direction: column;
  gap: 20px;
}

.maintenance-card {
  border: 1px solid #e4e7ed;
}

.maintenance-card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.disk-usage-grid {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 16px;
}

.disk-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 16px;
  border: 1px solid #ebeef5;
  border-radius: 8px;
  background: #fafafa;
}

.disk-item-total {
  border-color: #f56c6c33;
  background: #fef0f0;
}

.disk-item-icon {
  width: 48px;
  height: 48px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}

.disk-item-info {
  flex: 1;
  min-width: 0;
}

.disk-item-label {
  font-size: 12px;
  color: #909399;
  margin-bottom: 4px;
}

.disk-item-value {
  font-size: 18px;
  font-weight: 600;
  color: #303133;
}

.backup-section {
  display: flex;
  justify-content: space-between;
  align-items: flex-start;
  gap: 24px;
}

.backup-desc {
  flex: 1;
  color: #606266;
  font-size: 14px;
  line-height: 1.6;
}

.backup-desc p {
  margin: 0;
}

.backup-desc code {
  background: #f5f7fa;
  padding: 2px 6px;
  border-radius: 3px;
  font-family: monospace;
  font-size: 13px;
}

.backup-info {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.backup-info-item {
  font-size: 13px;
  color: #606266;
}

.backup-info-label {
  color: #909399;
}

.backup-info-item code {
  background: #f5f7fa;
  padding: 1px 5px;
  border-radius: 3px;
  font-family: monospace;
  font-size: 12px;
}

@media (max-width: 900px) {
  .disk-usage-grid {
    grid-template-columns: repeat(2, 1fr);
  }
}
</style>
