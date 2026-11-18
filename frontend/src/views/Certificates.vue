<template>
  <div class="certificates-page">
    <div class="page-header">
      <h2>证书管理</h2>
      <el-button type="primary" @click="openApplyDialog">
        <el-icon><Plus /></el-icon> 申请证书
      </el-button>
    </div>

    <!-- 搜索筛选 -->
    <el-card class="search-card">
      <el-form :inline="true" :model="searchForm">
        <el-form-item label="状态">
          <el-select v-model="searchForm.status" placeholder="全部" clearable @change="handleSearch">
            <el-option label="待审核" value="pending" />
            <el-option label="已审核" value="approved" />
            <el-option label="已签发" value="active" />
            <el-option label="即将过期" value="expiring_soon" />
            <el-option label="已过期" value="expired" />
            <el-option label="已驳回" value="rejected" />
            <el-option label="已吊销" value="revoked" />
          </el-select>
        </el-form-item>
        <el-form-item label="客户">
          <el-input v-model="searchForm.search" placeholder="医院名称" clearable @keyup.enter="handleSearch" />
        </el-form-item>
        <el-form-item label="产品分类">
          <el-select v-model="searchForm.product_name" placeholder="全部产品" clearable filterable @change="handleSearch" style="width: 220px">
            <el-option v-for="name in filterProductNames" :key="name" :label="name" :value="name" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" @click="handleSearch">搜索</el-button>
          <el-button @click="handleReset">重置</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 快速筛选标签 -->
    <div class="filter-tabs">
      <el-radio-group v-model="activeTab" @change="handleTabChange">
        <el-radio-button value="all">全部</el-radio-button>
        <el-radio-button value="active">已签发</el-radio-button>
        <el-radio-button value="expiring_soon">即将过期</el-radio-button>
        <el-radio-button value="expired">已过期</el-radio-button>
      </el-radio-group>
    </div>

    <!-- 证书列表 -->
    <el-card class="table-card">
      <el-table :data="tableData" v-loading="loading" border stripe>
        <el-table-column prop="cert_serial" label="证书序列号" width="200" show-overflow-tooltip />
        <el-table-column prop="customer_name" label="医院名称" width="200" />
        <el-table-column prop="product_name" label="软件产品" width="160" />
        <el-table-column label="有效期" width="240">
          <template #default="{ row }">
            <span>{{ row.start_date }}</span>
            <span style="margin: 0 6px; color: #909399">至</span>
            <span>{{ row.is_permanent ? '永久有效' : row.end_date }}</span>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="100" align="center">
          <template #default="{ row }">
            <el-tag :type="getStatusType(row)" :effect="row.status === 'expired' ? 'dark' : 'light'">
              {{ getStatusLabel(row) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="applicant_name" label="申请人" width="100" />
        <el-table-column label="剩余天数" width="100" align="center">
          <template #default="{ row }">
            <span v-if="row.status === 'active' && row.is_permanent" style="color: #67c23a">永久</span>
            <span v-else-if="row.status === 'active'" :style="{ color: getDaysColor(row) }">
              {{ getDaysRemaining(row) }} 天
            </span>
            <span v-else-if="row.status === 'expired'" style="color: #f56c6c">
              已过期 {{ getDaysOverdue(row) }} 天
            </span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <template v-if="row.status === 'pending'">
              <el-button link type="success" @click="handleApprove(row)">通过</el-button>
              <el-button link type="danger" @click="openRejectDialog(row)">驳回</el-button>
            </template>
            <template v-else-if="row.status === 'approved'">
              <el-button link type="success" @click="handleApprove(row)">签发证书</el-button>
            </template>
            <template v-else-if="row.status === 'active'">
              <el-button link type="primary" @click="handleDownload(row)">下载</el-button>
              <el-button link type="danger" @click="handleRevoke(row)">吊销</el-button>
            </template>
            <template v-else-if="row.status === 'expired'">
              <el-button link type="warning" @click="handleRenew(row)">续期</el-button>
            </template>
            <template v-else-if="row.status === 'rejected'">
              <el-tooltip :content="row.reject_reason" placement="top">
                <el-button link type="info" disabled>已驳回</el-button>
              </el-tooltip>
            </template>
          </template>
        </el-table-column>
      </el-table>
      <div class="pagination">
        <el-pagination
          v-model:current-page="pagination.page"
          v-model:page-size="pagination.page_size"
          :total="pagination.total"
          layout="total, sizes, prev, pager, next"
          @current-change="loadCertificates"
          @size-change="loadCertificates"
        />
      </div>
    </el-card>

    <!-- 申请证书抽屉 -->
    <el-drawer
      v-model="showApplyDrawer"
      title="申请数字证书"
      size="520px"
      direction="rtl"
    >
      <el-form :model="applyForm" :rules="applyRules" ref="applyFormRef" label-width="100px">
        <el-form-item label="医院来源">
          <el-radio-group v-model="applyForm.customer_mode" @change="handleCustomerModeChange">
            <el-radio value="linked">关联现有客户</el-radio>
            <el-radio value="manual">手动输入</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="applyForm.customer_mode === 'linked'" label="医院名称" prop="customer_id">
          <el-select
            v-model="applyForm.customer_id"
            placeholder="选择医院客户"
            filterable
            style="width: 100%"
            @change="syncMachineCodesFromCustomer"
          >
            <el-option
              v-for="c in customers"
              :key="c.id"
              :label="c.name"
              :value="c.id"
            />
          </el-select>
        </el-form-item>
        <el-form-item v-else label="医院名称" prop="customer_name">
          <el-input v-model="applyForm.customer_name" placeholder="请输入医院或机构名称" maxlength="200" show-word-limit />
        </el-form-item>
        <el-form-item label="软件产品" prop="product_code">
          <el-select
            v-model="applyForm.product_code"
            filterable
            placeholder="请选择已配置产品代码的产品"
            style="width: 100%"
            @change="handleApplyProductChange"
          >
            <el-option
              v-for="item in applyProductOptions"
              :key="item.code"
              :label="`${item.name}（${item.code}）`"
              :value="item.code"
            />
          </el-select>
        </el-form-item>
        <el-form-item label="绑定方式" prop="machine_binding">
          <el-select v-model="applyForm.machine_binding" placeholder="不绑定" clearable style="width: 100%">
            <el-option label="不绑定" value="" />
            <el-option label="严格绑定（限定服务器机器码）" value="strict" />
          </el-select>
        </el-form-item>
        <el-form-item v-if="applyForm.machine_binding === 'strict'" label="服务器机器码" prop="machine_codes">
          <div style="width: 100%">
            <div
              v-for="(code, index) in applyForm.machine_codes"
              :key="index"
              style="display: flex; gap: 8px; align-items: center; margin-bottom: 8px"
            >
              <el-input v-model="applyForm.machine_codes[index]" placeholder="客户服务器机器码" />
              <el-button link type="danger" @click="removeApplyMachineCode(index)">删除</el-button>
            </div>
            <el-button link type="primary" @click="addApplyMachineCode">+ 添加机器码</el-button>
          </div>
        </el-form-item>
        <el-form-item label="开始日期" prop="start_date">
          <el-date-picker
            v-model="applyForm.start_date"
            type="date"
            placeholder="选择开始日期"
            style="width: 100%"
            value-format="YYYY-MM-DD"
          />
        </el-form-item>
        <el-form-item label="有效期" prop="validity">
          <el-select v-model="applyForm.validity" style="width: 100%">
            <el-option label="3 个月" value="3" />
            <el-option label="6 个月" value="6" />
            <el-option label="12 个月" value="12" />
            <el-option label="24 个月" value="24" />
            <el-option label="36 个月" value="36" />
            <el-option label="永久有效" value="permanent" />
          </el-select>
        </el-form-item>
        <el-form-item label="截止日期">
          <el-input :model-value="computedEndDate" disabled />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showApplyDrawer = false">取消</el-button>
        <el-button type="primary" @click="handleApplySubmit" :loading="submitting">提交申请</el-button>
      </template>
    </el-drawer>

    <!-- 驳回对话框 -->
    <el-dialog v-model="showRejectDialog" title="驳回申请" width="450px">
      <el-form :model="rejectForm" :rules="rejectRules" ref="rejectFormRef">
        <el-form-item label="驳回原因" prop="reason">
          <el-input
            v-model="rejectForm.reason"
            type="textarea"
            :rows="3"
            placeholder="请输入驳回原因"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="showRejectDialog = false">取消</el-button>
        <el-button type="danger" @click="handleRejectSubmit">确认驳回</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup>
import { ref, reactive, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Plus } from '@element-plus/icons-vue'
import { getCertificates, getCertificateProducts, createCertificate, approveCertificate, rejectCertificate, revokeCertificate, renewCertificate, downloadCertificate } from '@/api/certificate'
import { getCustomers } from '@/api/customer'
import { parseBackendDate, todayLocalDate } from '@/utils/datetime'

const loading = ref(false)
const submitting = ref(false)
const showApplyDrawer = ref(false)
const showRejectDialog = ref(false)
const rejectFormRef = ref(null)
const applyFormRef = ref(null)
const activeTab = ref('all')

const tableData = ref([])
const customers = ref([])
const productOptions = ref([])
// 搜索筛选：全部历史产品名（含未配置代码的）
const filterProductNames = computed(() => productOptions.value.map(p => p.name))
// 申请表单：只能选择已配置产品代码的产品
const applyProductOptions = computed(() => productOptions.value.filter(p => p.code))
const pagination = reactive({ page: 1, page_size: 20, total: 0 })

const searchForm = reactive({
  status: '',
  search: '',
  product_name: '',
})

const applyForm = reactive({
  customer_mode: 'linked',
  customer_id: '',
  customer_name: '',
  product_name: '',
  product_code: '',
  start_date: todayLocalDate(),
  validity: '12',
  machine_binding: '',
  machine_codes: [],
})

const rejectForm = reactive({
  certificateId: '',
  reason: '',
})

const applyRules = {
  customer_id: [{ required: true, message: '请选择医院客户', trigger: 'change' }],
  customer_name: [{ required: true, message: '请输入医院或机构名称', trigger: 'blur' }],
  product_code: [{ required: true, message: '请选择产品', trigger: 'change' }],
  start_date: [{ required: true, message: '请选择开始日期', trigger: 'change' }],
  validity: [{ required: true, message: '请选择有效期', trigger: 'change' }],
  machine_codes: [{
    validator: (rule, value, callback) => {
      if (applyForm.machine_binding === 'strict'
          && !(value || []).some(c => (c || '').trim())) {
        callback(new Error('选择严格绑定后，请至少填写一个机器码'))
        return
      }
      callback()
    },
    trigger: 'change',
  }],
}

const rejectRules = {
  reason: [{ required: true, message: '请输入驳回原因', trigger: 'blur' }],
}

const computedEndDate = computed(() => {
  if (!applyForm.start_date) return ''
  if (applyForm.validity === 'permanent') return '永久有效'
  const d = new Date(applyForm.start_date)
  d.setMonth(d.getMonth() + Number(applyForm.validity))
  return d.toISOString().split('T')[0]
})

const loadCertificates = async () => {
  loading.value = true
  try {
    const params = { page: pagination.page, page_size: pagination.page_size }
    const tabStatus = activeTab.value
    if (tabStatus !== 'all') params.status = tabStatus
    if (searchForm.status) params.status = searchForm.status
    if (searchForm.search) params.search = searchForm.search
    if (searchForm.product_name) params.product_name = searchForm.product_name
    const res = await getCertificates(params)
    tableData.value = res.items
    pagination.total = res.total
  } catch (e) {
    console.error('加载证书列表失败:', e)
    ElMessage.error('加载证书列表失败')
  } finally {
    loading.value = false
  }
}

const loadCustomers = async () => {
  try {
    const res = await getCustomers({ page: 1, page_size: 100 })
    customers.value = res.items || []
  } catch { /* ignore */ }
}

const loadProductNames = async () => {
  try {
    productOptions.value = await getCertificateProducts()
  } catch {
    productOptions.value = []
  }
}

const getDaysRemaining = (row) => {
  const end = parseBackendDate(row.end_date)
  if (!end) return 0
  const now = new Date()
  return Math.max(0, Math.ceil((end - now) / (1000 * 60 * 60 * 24)))
}

const getDaysOverdue = (row) => {
  const end = parseBackendDate(row.end_date)
  if (!end) return 0
  const now = new Date()
  return Math.max(0, Math.ceil((now - end) / (1000 * 60 * 60 * 24)))
}

const getDaysColor = (row) => {
  const remaining = getDaysRemaining(row)
  if (remaining <= 30) return '#e6a23c'
  return '#67c23a'
}

const getStatusType = (row) => {
  if (!row.is_permanent && row.status === 'active' && getDaysRemaining(row) <= 30 && getDaysRemaining(row) > 0) return 'warning'
  const map = {
    pending: 'warning', approved: 'primary', active: 'success',
    expired: 'danger', rejected: 'info', revoked: 'info',
  }
  return map[row.status] || 'info'
}

const getStatusLabel = (row) => {
  if (!row.is_permanent && row.status === 'active' && getDaysRemaining(row) <= 30 && getDaysRemaining(row) > 0) return '即将过期'
  const map = {
    pending: '待审核', approved: '已审核', active: '已签发',
    expired: '已过期', rejected: '已驳回', revoked: '已吊销',
  }
  return map[row.status] || row.status
}

const handleTabChange = () => {
  searchForm.status = ''
  searchForm.search = ''
  pagination.page = 1
  loadCertificates()
}

const handleSearch = () => {
  pagination.page = 1
  loadCertificates()
}

const handleReset = () => {
  searchForm.status = ''
  searchForm.search = ''
  searchForm.product_name = ''
  activeTab.value = 'all'
  handleSearch()
}

const openApplyDialog = () => {
  showApplyDrawer.value = true
  applyForm.customer_mode = 'linked'
  applyForm.customer_id = ''
  applyForm.customer_name = ''
  applyForm.product_name = ''
  applyForm.product_code = ''
  applyForm.start_date = todayLocalDate()
  applyForm.validity = '12'
  applyForm.machine_binding = ''
  applyForm.machine_codes = []
}

// 受控产品下拉：选中值是产品代码，名称由所选项反查带出
const handleApplyProductChange = (code) => {
  const matched = applyProductOptions.value.find(item => item.code === code)
  applyForm.product_name = matched ? matched.name : ''
}

// 切到「手动输入」时清掉关联客户残留的状态：否则会带着 A 客户的机器码去绑定
// 手动填写的 B 医院，生成一张「名字是 B、却绑定到 A 服务器」的证书。
const handleCustomerModeChange = (mode) => {
  if (mode === 'manual') {
    applyForm.customer_id = ''
    applyForm.machine_codes = []
  }
}

// 机器码以客户为准：切换客户时用所选客户的机器码覆盖当前列表（用户的临时改动会被覆盖）
const syncMachineCodesFromCustomer = () => {
  const matched = customers.value.find(c => c.id === applyForm.customer_id)
  applyForm.machine_codes = [...(matched?.machine_codes || [])]
}

const addApplyMachineCode = () => {
  applyForm.machine_codes.push('')
}

const removeApplyMachineCode = (index) => {
  applyForm.machine_codes.splice(index, 1)
}

const handleApplySubmit = async () => {
  if (!applyFormRef.value) return
  await applyFormRef.value.validate(async (valid) => {
    if (!valid) return
    submitting.value = true
    try {
      await createCertificate({
        customer_id: applyForm.customer_mode === 'linked' ? applyForm.customer_id : null,
        customer_name: applyForm.customer_mode === 'manual' ? applyForm.customer_name : null,
        product_name: applyForm.product_name,
        product_code: applyForm.product_code || null,
        machine_binding: applyForm.machine_binding || null,
        machine_codes: applyForm.machine_binding === 'strict'
          ? applyForm.machine_codes.map(c => (c || '').trim()).filter(Boolean)
          : [],
        start_date: applyForm.start_date,
        duration_months: applyForm.validity === 'permanent' ? 12 : Number(applyForm.validity),
        is_permanent: applyForm.validity === 'permanent',
      })
      ElMessage.success('证书申请已提交')
      showApplyDrawer.value = false
      loadCertificates()
      loadProductNames()
    } catch (e) {
      ElMessage.error(e.response?.data?.detail || '提交失败')
    } finally {
      submitting.value = false
    }
  })
}

const openRejectDialog = (row) => {
  rejectForm.certificateId = row.id
  rejectForm.reason = ''
  showRejectDialog.value = true
}

const handleRejectSubmit = async () => {
  if (!rejectFormRef.value) return
  await rejectFormRef.value.validate(async (valid) => {
    if (!valid) return
    try {
      await rejectCertificate(rejectForm.certificateId, rejectForm.reason)
      ElMessage.success('已驳回')
      showRejectDialog.value = false
      loadCertificates()
    } catch (e) {
      ElMessage.error(e.response?.data?.detail || '驳回失败')
    }
  })
}

const handleApprove = async (row) => {
  const level = row.status === 'approved' ? '签发证书' : '通过申请'
  const msg = row.status === 'approved'
    ? '确认签发该许可证吗？系统将使用已导入的固定签发私钥生成 license.lic。'
    : '确认通过该申请吗？'
  try {
    await ElMessageBox.confirm(msg, '确认操作', {
      confirmButtonText: '确定', cancelButtonText: '取消', type: 'success'
    })
    await approveCertificate(row.id)
    ElMessage.success(row.status === 'approved' ? '证书已签发' : '已通过，等待二级审批')
    loadCertificates()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

const handleRevoke = async (row) => {
  try {
    await ElMessageBox.confirm(
      `确认吊销 ${row.customer_name} 的证书吗？吊销后医院端软件将无法通过验证。`,
      '确认吊销',
      { confirmButtonText: '确定吊销', cancelButtonText: '取消', type: 'warning' }
    )
    await revokeCertificate(row.id)
    ElMessage.success('证书已吊销')
    loadCertificates()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

const handleDownload = async (row) => {
  try {
    const blob = await downloadCertificate(row.id)
    const url = window.URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = row.license_version
      ? 'license.lic'
      : `certificate_${row.cert_serial}.zip`
    a.click()
    window.URL.revokeObjectURL(url)
    ElMessage.success('下载成功')
  } catch (e) {
    ElMessage.error('下载失败')
  }
}

const handleRenew = async (row) => {
  try {
    await ElMessageBox.confirm(
      `确认为 ${row.customer_name} 的证书申请续期吗？将创建新的申请记录。`,
      '确认续期',
      { confirmButtonText: '确定', cancelButtonText: '取消', type: 'info' }
    )
    await renewCertificate(row.id)
    ElMessage.success('续期申请已提交')
    loadCertificates()
  } catch (e) {
    if (e !== 'cancel') ElMessage.error(e.response?.data?.detail || '操作失败')
  }
}

onMounted(() => {
  loadCertificates()
  loadCustomers()
  loadProductNames()
})
</script>

<style scoped>
.page-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 20px; }
.search-card { margin-bottom: 16px; }
.filter-tabs { margin-bottom: 16px; }
.table-card { margin-bottom: 20px; }
.pagination { display: flex; justify-content: flex-end; margin-top: 16px; }
</style>
