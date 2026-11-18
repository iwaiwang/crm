import axios from 'axios'
import { ElMessage } from 'element-plus'
import router from '@/router'

// 创建 axios 实例
const request = axios.create({
  baseURL: '/api',
  timeout: 120000,  // 120 秒超时，给 AI 解析足够的时间
})

const REFRESH_TOKEN_KEY = 'refresh_token'
const AUTH_ENDPOINTS = ['/auth/login', '/auth/2fa/verify', '/auth/refresh']

let refreshPromise = null

const clearAuth = () => {
  localStorage.removeItem('token')
  localStorage.removeItem(REFRESH_TOKEN_KEY)
  localStorage.removeItem('user')
}

const redirectToLogin = (message) => {
  clearAuth()
  if (router.currentRoute.value.path !== '/login') {
    router.push('/login')
    ElMessage.error(message || '登录已过期，请重新登录')
  }
}

// 单飞刷新：并发 401 只触发一次刷新请求
const refreshAccessToken = () => {
  const refreshToken = localStorage.getItem(REFRESH_TOKEN_KEY)
  if (!refreshToken) {
    return Promise.reject(new Error('No refresh token'))
  }

  if (!refreshPromise) {
    refreshPromise = axios
      .post('/api/auth/refresh', { refresh_token: refreshToken })
      .then((response) => {
        localStorage.setItem('token', response.data.access_token)
        localStorage.setItem(REFRESH_TOKEN_KEY, response.data.refresh_token)
        return response.data.access_token
      })
      .finally(() => {
        refreshPromise = null
      })
  }
  return refreshPromise
}

// 请求拦截器
request.interceptors.request.use(
  (config) => {
    const token = localStorage.getItem('token')
    if (token) {
      config.headers.Authorization = `Bearer ${token}`
    }
    // 过滤掉空值参数
    if (config.params) {
      Object.keys(config.params).forEach(key => {
        if (config.params[key] === '' || config.params[key] === null || config.params[key] === undefined) {
          delete config.params[key]
        }
      })
    }
    return config
  },
  (error) => {
    return Promise.reject(error)
  }
)

// 响应拦截器
request.interceptors.response.use(
  (response) => {
    return response.data
  },
  async (error) => {
    if (!error.response) {
      ElMessage.error('网络错误，请检查网络连接')
      return Promise.reject(error)
    }

    const { status, data } = error.response
    const url = error.config?.url || ''
    const isAuthEndpoint = AUTH_ENDPOINTS.some(endpoint => url.includes(endpoint))

    if (status === 401) {
      // 访问令牌过期时，先用刷新令牌静默续期，再重试原请求一次
      if (!isAuthEndpoint && !error.config._retry && localStorage.getItem(REFRESH_TOKEN_KEY)) {
        error.config._retry = true
        const usedRefreshToken = localStorage.getItem(REFRESH_TOKEN_KEY)
        try {
          await refreshAccessToken()
          return request(error.config)
        } catch (refreshError) {
          // 另一个标签页已完成轮换：用共享存储里的新令牌重试，不要清掉赢家的会话
          const currentRefreshToken = localStorage.getItem(REFRESH_TOKEN_KEY)
          if (currentRefreshToken && currentRefreshToken !== usedRefreshToken) {
            return request(error.config)
          }
          redirectToLogin('登录已过期，请重新登录')
          return Promise.reject(refreshError)
        }
      }

      if (url.includes('/auth/login') || url.includes('/auth/2fa/verify')) {
        ElMessage.error(data.detail || '用户名或密码错误')
      } else {
        redirectToLogin(data.detail || '登录已过期，请重新登录')
      }
    } else if (status === 403) {
      ElMessage.error('没有权限访问此资源')
    } else if (status === 429) {
      ElMessage.error(data.detail || '操作过于频繁，请稍后再试')
    } else if (status === 404) {
      ElMessage.error('请求的资源不存在')
    } else if (status === 500) {
      ElMessage.error(data.detail || '服务器错误')
    } else {
      ElMessage.error(data.detail || '请求失败')
    }
    return Promise.reject(error)
  }
)

export default request
