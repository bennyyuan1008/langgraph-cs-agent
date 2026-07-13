/**
 * 智能客服系统 — 登录页面逻辑
 *
 * 用户以 (企业ID, 用户名, 密码) 登录，获取 JWT 后存入 localStorage，
 * 跳转到主聊天页面。
 */

/* ============================================================
   状态
   ============================================================ */

const LOGIN_API = '/api/auth/login'

/* ============================================================
   DOM 缓存
   ============================================================ */

const $ = (sel, ctx = document) => ctx.querySelector(sel)
const loginForm = $('#login-form')
const enterpriseIdInput = $('#enterprise-id')
const usernameInput = $('#username')
const passwordInput = $('#password')
const loginBtn = $('#login-btn')
const loginError = $('#login-error')
const btnText = $('.btn-text', loginBtn)
const btnLoading = $('.btn-loading', loginBtn)

/* ============================================================
   工具函数
   ============================================================ */

function setLoading(loading) {
  loginBtn.disabled = loading
  btnText.style.display = loading ? 'none' : ''
  btnLoading.style.display = loading ? '' : 'none'
}

function showError(msg) {
  loginError.textContent = msg
  loginError.style.display = 'block'
}

function hideError() {
  loginError.style.display = 'none'
}

/* ============================================================
   登录逻辑
   ============================================================ */

async function handleLogin(e) {
  e.preventDefault()
  hideError()

  const enterpriseId = enterpriseIdInput.value.trim()
  const username = usernameInput.value.trim()
  const password = passwordInput.value.trim()

  if (!enterpriseId || !username || !password) {
    showError('请完整填写企业 ID、用户名和密码')
    return
  }

  setLoading(true)

  try {
    const resp = await fetch(LOGIN_API, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        enterprise_id: enterpriseId,
        username: username,
        password: password,
      }),
    })

    if (!resp.ok) {
      const errData = await resp.json().catch(() => ({}))
      showError(errData.detail || '登录失败，请检查账号密码')
      return
    }

    const data = await resp.json()

    // 持久化认证信息
    localStorage.setItem('cs_token', data.access_token)
    localStorage.setItem('cs_enterprise_id', data.enterprise_id)
    localStorage.setItem('cs_user_id', data.user_id)
    localStorage.setItem('cs_username', data.username)
    localStorage.setItem('cs_display_name', data.display_name)
    localStorage.setItem('cs_role', data.role)

    // 按角色跳转：admin → /admin，普通用户 → /
    window.location.href = data.role === 'admin' ? '/admin' : '/'
  } catch (err) {
    showError('网络连接失败，请确认后端服务已启动')
  } finally {
    setLoading(false)
  }
}

/* ============================================================
   页面初始化
   ============================================================ */

function init() {
  // 如果已有有效 token，直接跳转到主页面
  const token = localStorage.getItem('cs_token')
  if (token) {
    window.location.href = '/'
    return
  }

  // 事件绑定
  loginForm.addEventListener('submit', handleLogin)

  // 回车快捷登录
  passwordInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter') {
      loginForm.dispatchEvent(new Event('submit'))
    }
  })

  // 自动聚焦第一个输入框
  enterpriseIdInput.focus()
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init)
} else {
  init()
}
