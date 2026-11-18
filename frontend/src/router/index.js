import { createRouter, createWebHistory } from 'vue-router'
import { normalizeUser, useUserStore } from '@/store/user'
import { ElMessage } from 'element-plus'

const routes = [
  {
    path: '/login',
    name: 'Login',
    component: () => import('@/views/Login.vue'),
  },
  {
    path: '/',
    name: 'Layout',
    component: () => import('@/views/Layout.vue'),
    redirect: '/dashboard',
    children: [
      {
        path: 'dashboard',
        name: 'Dashboard',
        component: () => import('@/views/Dashboard.vue'),
        meta: { title: '仪表盘' },
      },
      {
        path: 'customers',
        name: 'Customers',
        component: () => import('@/views/Customers.vue'),
        meta: { title: '客户列表' },
      },
      {
        path: 'customers/map',
        name: 'CustomerMap',
        component: () => import('@/views/CustomerMap.vue'),
        meta: { title: '客户分布' },
      },
      {
        path: 'contracts',
        name: 'Contracts',
        component: () => import('@/views/Contracts.vue'),
        meta: { title: '合同管理' },
      },
      {
        path: 'contracts/new',
        name: 'ContractNew',
        component: () => import('@/views/ContractDetail.vue'),
        meta: { title: '新增合同' },
      },
      {
        path: 'contracts/:id',
        name: 'ContractDetail',
        component: () => import('@/views/ContractDetail.vue'),
        meta: { title: '合同详情' },
      },
      {
        path: 'invoices',
        name: 'Invoices',
        component: () => import('@/views/Invoices.vue'),
        meta: { title: '发票管理' },
      },
      {
        path: 'receivables',
        name: 'Receivables',
        component: () => import('@/views/Receivables.vue'),
        meta: { title: '应收款管理' },
      },
      {
        path: 'reimbursements',
        name: 'Reimbursements',
        component: () => import('@/views/Reimbursements.vue'),
        meta: { title: '报销管理' },
      },
      {
        path: 'suppliers',
        name: 'Suppliers',
        component: () => import('@/views/Suppliers.vue'),
        meta: { title: '收款方管理' },
      },
      {
        path: 'products',
        name: 'Products',
        component: () => import('@/views/Products.vue'),
        meta: { title: '产品库存' },
      },
      {
        path: 'projects',
        name: 'Projects',
        component: () => import('@/views/Projects.vue'),
        meta: { title: '项目进度' },
      },
      {
        path: 'incomes',
        name: 'Incomes',
        component: () => import('@/views/Incomes.vue'),
        meta: { title: '收入管理' },
      },
      {
        path: 'expenses',
        name: 'Expenses',
        component: () => import('@/views/Expenses.vue'),
        meta: { title: '支出管理' },
      },
      {
        path: 'profile',
        name: 'Profile',
        component: () => import('@/views/Profile.vue'),
        meta: { title: '个人中心' },
      },
      {
        path: 'users',
        name: 'Users',
        component: () => import('@/views/Users.vue'),
        meta: { title: '用户管理' },
      },
      {
        path: 'certificates',
        name: 'Certificates',
        component: () => import('@/views/Certificates.vue'),
        meta: { title: '证书管理' },
      },
      {
        path: 'certificates/guide',
        name: 'CertificateGuide',
        component: () => import('@/views/CertificateGuide.vue'),
        meta: { title: '使用指南' },
      },
      {
        path: 'settings',
        name: 'Settings',
        component: () => import('@/views/Settings.vue'),
        meta: { title: '系统设置' },
      },
      {
        path: 'settings/docs',
        name: 'SystemDocs',
        component: () => import('@/views/SystemDocs.vue'),
        meta: { title: '系统文档' },
      },
    ],
  },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

// 检查 token 是否过期
function isTokenExpired(token) {
  if (!token) return true
  try {
    const payload = JSON.parse(atob(token.split('.')[1]))
    return payload.exp ? Date.now() >= payload.exp * 1000 : false
  } catch {
    return true
  }
}

// 路由守卫
router.beforeEach((to, from, next) => {
  const userStore = useUserStore()
  // 以 localStorage 为准：刷新失败时 request.js 只清理了存储，
  // 若这里仍读 Pinia 里的旧 token 会与登录页来回跳转。
  const storedToken = localStorage.getItem('token')
  const hasRefreshToken = !!localStorage.getItem('refresh_token')

  // 未登录检查
  if (to.path !== '/login' && !storedToken && !hasRefreshToken) {
    next('/login')
    return
  }

  // 访问令牌过期：有刷新令牌就放行，由请求拦截器静默续期
  if (to.path !== '/login' && storedToken && isTokenExpired(storedToken)) {
    if (hasRefreshToken) {
      next()
      return
    }
    userStore.logout()
    next('/login')
    return
  }

  // 已登录访问登录页，重定向到首页
  if (to.path === '/login' && storedToken && !isTokenExpired(storedToken)) {
    next('/dashboard')
    return
  }

  // 登录页直接访问
  if (to.path === '/login') {
    next()
    return
  }

  // 检查菜单权限
  const user = normalizeUser(userStore.user)
  if (user) {
    // 管理员可以访问所有页面
    if (user.role !== 'admin') {
      const menuPermissions = user.menu_permissions || []

      // 定义每个路由需要的权限
      const menuMap = {
        'Dashboard': 'dashboard',
        'Customers': 'customers',
        'CustomerMap': 'customers',
        'Contracts': 'contracts',
        'ContractNew': 'contracts',
        'ContractDetail': 'contracts',
        'Invoices': 'invoices',
        'Receivables': 'receivables',
        'Reimbursements': 'reimbursements',
        'Suppliers': 'suppliers',
        'Products': 'products',
        'Projects': 'projects',
        'Incomes': 'cashflow',
        'Expenses': 'cashflow',
        'Certificates': 'certificates',
        'CertificateGuide': 'certificates',
        'Profile': 'profile',
        'Users': 'users',
        'Settings': 'settings',
        'SystemDocs': 'settings',
      }

      // 权限到路由路径的映射（用于动态跳转）
      const permissionToPath = {
        'dashboard': '/dashboard',
        'customers': '/customers',
        'contracts': '/contracts',
        'invoices': '/invoices',
        'receivables': '/receivables',
        'reimbursements': '/reimbursements',
        'suppliers': '/suppliers',
        'products': '/products',
        'projects': '/projects',
        'cashflow': '/incomes',
        'certificates': '/certificates',
      }

      const requiredMenu = menuMap[to.name]

      // Users 和 Settings 页面需要 admin 角色
      if (to.name === 'Users' || to.name === 'Settings') {
        ElMessage.error('没有权限访问该页面')
        redirectToFirstAllowedPage(menuPermissions, permissionToPath, next)
        return
      }

      // Profile 页面所有登录用户可访问
      if (to.name === 'Profile') {
        next()
        return
      }

      // 其他页面检查权限
      if (requiredMenu && !menuPermissions.includes(requiredMenu)) {
        ElMessage.error('没有权限访问该页面')
        redirectToFirstAllowedPage(menuPermissions, permissionToPath, next)
        return
      }
    }
  }

  next()
})

// 动态跳转到用户第一个有权限的页面
function redirectToFirstAllowedPage(menuPermissions, permissionToPath, next) {
  // 查找第一个有权限且有对应路由的页面
  for (const permission of menuPermissions) {
    const path = permissionToPath[permission]
    if (path) {
      next(path)
      return
    }
  }
  // 如果没有任何业务页面权限，跳转到个人中心
  next('/profile')
}

export default router
