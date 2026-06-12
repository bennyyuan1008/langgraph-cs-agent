/**
 * 智能客服系统 — 前端逻辑
 *
 * 依赖: marked.js (通过 CDN 加载, 用于 Markdown 渲染)
 * 无其他外部依赖, 纯原生 JavaScript
 *
 * 多租户支持:
 * - 登录后从 localStorage 获取 JWT token
 * - 所有请求带 Authorization header
 * - 401 时自动跳转登录页
 */

/* ============================================================
   状态管理
   ============================================================ */
const state = {
  sessionId: localStorage.getItem('cs_session_id') || '',
  isLoading: false,
  token: localStorage.getItem('cs_token') || '',
  enterpriseId: localStorage.getItem('cs_enterprise_id') || '',
  userId: localStorage.getItem('cs_user_id') || '',
  displayName: localStorage.getItem('cs_display_name') || '',
  role: localStorage.getItem('cs_role') || '',
}

/* ============================================================
   DOM 缓存
   ============================================================ */
const $ = (sel, ctx = document) => ctx.querySelector(sel)
const $$ = (sel, ctx = document) => [...ctx.querySelectorAll(sel)]

const chatContainer = $('#chat-container')
const messageInput = $('#message-input')
const sendBtn = $('#send-btn')
const clearBtn = $('#clear-btn')
const statusBar = $('#status-bar')
const exampleChips = $$('.example-chip')
const exampleChipsContainer = $('.example-chips')
const userBadge = $('#user-badge')
const logoutBtn = $('#logout-btn')

/* ============================================================
   工具函数
   ============================================================ */

/** 生成 v4 UUID */
function uuidv4() {
  if (crypto.randomUUID) return crypto.randomUUID()
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16)
  })
}

/** HTML 转义（用户消息防 XSS） */
function escapeHtml(str) {
  const div = document.createElement('div')
  div.textContent = str
  return div.innerHTML
}

/** 获取认证请求头 */
function authHeaders() {
  const headers = { 'Content-Type': 'application/json' }
  if (state.token) {
    headers['Authorization'] = `Bearer ${state.token}`
  }
  return headers
}

/** 滚动到底部 */
function scrollToBottom() {
  chatContainer.scrollTop = chatContainer.scrollHeight
}

/** 处理 401 未授权 */
function handleUnauthorized() {
  logout()
}

/** 登出 */
function logout() {
  // 清除所有认证信息
  const keys = ['cs_token', 'cs_enterprise_id', 'cs_user_id', 'cs_username', 'cs_display_name', 'cs_role', 'cs_session_id']
  for (const key of keys) {
    localStorage.removeItem(key)
  }
  state.token = ''
  window.location.href = '/login'
}

/* ============================================================
   渲染函数
   ============================================================ */

/** 设置状态栏 */
function setStatus(intent, compliance) {
  if (intent === undefined) {
    // 纯文本模式（错误/就绪状态）
    statusBar.textContent = compliance || '就绪，请输入问题开始对话'
    return
  }
  const pass = compliance === true
  statusBar.innerHTML =
    `<span class="intent-label">意图：${escapeHtml(intent)}</span>` +
    `&nbsp;&nbsp;|&nbsp;&nbsp;` +
    `<span class="dot ${pass ? 'pass' : 'fail'}"></span>` +
    `合规：${pass ? '✅ 通过' : '❌ 未通过'}`
}

/** 添加一条消息气泡 */
function addMessage(role, content, isHistory = false) {
  const isUser = role === 'user'
  const div = document.createElement('div')
  div.className = `message ${isUser ? 'user' : 'bot'}`
  if (isHistory) div.classList.add('no-animation')

  // 头像
  const avatar = document.createElement('div')
  avatar.className = 'avatar'
  avatar.textContent = isUser ? '🙋' : '🤖'

  // 气泡
  const bubble = document.createElement('div')
  bubble.className = 'bubble'
  if (isUser) {
    bubble.textContent = content // 用户文本纯文本
  } else {
    bubble.innerHTML = marked.parse(content, { breaks: true }) // 助手消息渲染 Markdown
  }

  div.appendChild(avatar)
  div.appendChild(bubble)
  chatContainer.appendChild(div)

  // 隐藏示例 chips
  if (!isHistory) {
    exampleChipsContainer?.classList.add('hide')
  }

  scrollToBottom()
  return div
}

/** 打字指示器 */
function addTypingIndicator() {
  const div = document.createElement('div')
  div.className = 'typing-indicator'
  div.id = 'typing-indicator'

  const avatar = document.createElement('div')
  avatar.className = 'avatar'
  avatar.textContent = '🤖'

  const dots = document.createElement('div')
  dots.className = 'dots'
  for (let i = 0; i < 3; i++) {
    const span = document.createElement('span')
    dots.appendChild(span)
  }

  div.appendChild(avatar)
  div.appendChild(dots)
  chatContainer.appendChild(div)
  scrollToBottom()
}

function removeTypingIndicator() {
  const el = document.getElementById('typing-indicator')
  if (el) el.remove()
}

/** 显示欢迎消息和示例 chips */
function showWelcome() {
  // 清空容器
  chatContainer.innerHTML = ''

  // 欢迎消息
  const welcome = document.createElement('div')
  welcome.className = 'message welcome'
  const bubble = document.createElement('div')
  bubble.className = 'bubble'
  bubble.innerHTML =
    '👋 您好！我是智能客服助手。<br>请描述您的问题，我将为您解答。'
  welcome.appendChild(bubble)
  chatContainer.appendChild(welcome)

  // 显示示例 chips
  exampleChipsContainer?.classList.remove('hide')
  setStatus()
}

/* ============================================================
   对话历史
   ============================================================ */

/** 从后端恢复历史 */
async function loadHistory(sessionId) {
  try {
    const resp = await fetch(`/api/history/${encodeURIComponent(sessionId)}`, {
      headers: authHeaders(),
    })
    if (resp.status === 401) {
      handleUnauthorized()
      return
    }
    if (!resp.ok) {
      // 404 或其它错误 → 静默重置
      clearLocalSession()
      return
    }
    const data = await resp.json()
    const messages = data.messages || []
    if (messages.length === 0) {
      clearLocalSession()
      return
    }

    // 逐个渲染历史消息（无动画）
    for (const msg of messages) {
      addMessage(msg.role, msg.content, true)
    }

    // 已渲染历史则隐藏示例
    exampleChipsContainer?.classList.add('hide')
    setStatus()
  } catch {
    // 网络错误 → 静默重置
    clearLocalSession()
  }
}

function clearLocalSession() {
  state.sessionId = ''
  localStorage.removeItem('cs_session_id')
  showWelcome()
}

/* ============================================================
   获取/创建 Session ID
   ============================================================ */

function getOrCreateSessionId() {
  if (!state.sessionId) {
    state.sessionId = uuidv4()
    localStorage.setItem('cs_session_id', state.sessionId)
  }
  return state.sessionId
}

/* ============================================================
   核心功能：发送消息
   ============================================================ */

async function sendMessage() {
  const text = messageInput.value.trim()
  if (!text || state.isLoading) return

  // 锁定 UI
  state.isLoading = true
  sendBtn.disabled = true
  messageInput.disabled = true
  messageInput.value = ''

  // 获取 session
  const sessionId = getOrCreateSessionId()

  // 渲染用户消息
  addMessage('user', text)

  // 打字指示器
  addTypingIndicator()

  // 空状态栏
  statusBar.textContent = '⏳ 思考中，请稍候...'

  try {
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), 120000) // 120 秒超时

    const resp = await fetch('/api/chat', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({
        message: text,
        session_id: sessionId,
      }),
      signal: controller.signal,
    })
    clearTimeout(timeoutId)

    removeTypingIndicator()

    if (resp.status === 401) {
      handleUnauthorized()
      return
    }

    if (!resp.ok) {
      const errText = await resp.text().catch(() => '')
      addMessage(
        'assistant',
        `⚠️ **请求失败**：服务器返回 ${resp.status}${errText ? ` — ${errText}` : ''}`
      )
      setStatus(undefined, '⚠️ 请求异常')
      return
    }

    const data = await resp.json()

    // 如果后端返回了新的 session_id（首次对话时），更新
    if (data.session_id && data.session_id !== state.sessionId) {
      state.sessionId = data.session_id
      localStorage.setItem('cs_session_id', data.session_id)
    }

    // 渲染助手回复
    addMessage('assistant', data.response || '抱歉，没有获取到回复')

    // 更新状态栏
    setStatus(data.intent || 'unknown', data.compliance_passed !== false)
  } catch (err) {
    removeTypingIndicator()

    if (err.name === 'AbortError') {
      addMessage('assistant', '⏰ **请求超时**：后端处理时间过长，请稍后重试。')
      setStatus(undefined, '⏰ 请求超时')
    } else if (err instanceof TypeError && err.message.includes('fetch')) {
      addMessage(
        'assistant',
        '⚠️ **连接失败**：无法连接到后端服务，请确认后端已启动。'
      )
      setStatus(undefined, '⚠️ 连接异常')
    } else {
      addMessage('assistant', `⚠️ **请求出错**: ${escapeHtml(err.message)}`)
      setStatus(undefined, '⚠️ 异常')
    }
  } finally {
    // 解锁 UI
    state.isLoading = false
    sendBtn.disabled = false
    messageInput.disabled = false
    messageInput.focus()
  }
}

/* ============================================================
   清空对话
   ============================================================ */

function clearChat() {
  // 生成新 session
  state.sessionId = uuidv4()
  localStorage.setItem('cs_session_id', state.sessionId)

  // 重置 UI
  showWelcome()

  // 确保输入可用
  sendBtn.disabled = false
  messageInput.disabled = false
  messageInput.value = ''
  messageInput.focus()
}

/* ============================================================
   初始化
   ============================================================ */

function init() {
  // 认证检查：无 token 则跳转登录
  if (!state.token) {
    window.location.href = '/login'
    return
  }

  // 更新用户 badge
  if (userBadge) {
    const entName = state.enterpriseId
    const display = state.displayName || state.userId
    userBadge.textContent = `${entName} | ${display}`
  }

  // 显示退出按钮
  if (logoutBtn) {
    logoutBtn.style.display = ''
  }

  // 页面加载时尝试恢复历史
  if (state.sessionId) {
    loadHistory(state.sessionId)
  }

  if (!state.sessionId) {
    showWelcome()
  }

  // ── 事件绑定 ──

  sendBtn.addEventListener('click', sendMessage)

  messageInput.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  })

  clearBtn.addEventListener('click', clearChat)

  if (logoutBtn) {
    logoutBtn.addEventListener('click', logout)
  }

  // 示例问题点击
  for (const chip of exampleChips) {
    chip.addEventListener('click', () => {
      messageInput.value = chip.dataset.message
      sendMessage()
    })
  }

  // 聚焦输入框
  messageInput.focus()
}

// DOM 就绪后初始化
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init)
} else {
  init()
}
