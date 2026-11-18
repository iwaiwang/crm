import request from './request'

// 用户登录
export function login(data) {
  return request.post('/auth/login', data)
}

// 用户登出（吊销刷新令牌）
export function logout(data) {
  return request.post('/auth/logout', data)
}

// 获取当前用户信息
export function getCurrentUser() {
  return request.get('/auth/me')
}

// 两步验证
export function setup2fa() {
  return request.post('/auth/2fa/setup')
}

export function verify2faSetup(data) {
  return request.post('/auth/2fa/verify-setup', data)
}

export function verify2fa(data) {
  return request.post('/auth/2fa/verify', data)
}

export function disable2fa(data) {
  return request.post('/auth/2fa/disable', data)
}
