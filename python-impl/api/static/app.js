/**
 * 智能客服系统 — 前端逻辑
 *
 * 依赖: marked.js (通过 CDN 加载, 用于 Markdown 渲染)
 * 无其他外部依赖, 纯原生 JavaScript
 *
 * 多租户 + 会话持久化:
 * - 登录后从 localStorage 获取 JWT token
 * - 所有请求带 Authorization header
 * - logout() 只清除 auth keys，保留 cs_session_id
 * - 登回后自动加载上次会话历史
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
const sessionsList = $('#sessions-list')
const newChatBtn = $('#new-chat-btn')
const escalateBtn = $('#escalate-btn')
const sidebarToggle = $('#sidebar-toggle')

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

/** 登出 — 只清认证，保留 session_id */
function logout() {
  const keepSessionId = state.sessionId
  const keys = ['cs_token', 'cs_enterprise_id', 'cs_user_id', 'cs_username', 'cs_display_name', 'cs_role']
  for (const key of keys) {
    localStorage.removeItem(key)
  }
  // 保留 session_id，以便登回后继续
  if (keepSessionId) {
    localStorage.setItem('cs_session_id', keepSessionId)
  }
  state.token = ''
  window.location.href = '/login'
}

/** 新建会话 */
function newChat() {
  state.sessionId = uuidv4()
  localStorage.setItem('cs_session_id', state.sessionId)
  showWelcome()
  loadSessions()
}

/* ============================================================
   渲染函数
   ============================================================ */

/** 设置状态栏 */
function setStatus(intent, compliance) {
  if (intent === undefined) {
    statusBar.textContent = compliance || '就绪，请输入问题开始对话'
    return
  }
  const pass = compliance === true
  const label = intent === 'greeting' ? '问候' :
                intent === 'clarify' ? '追问' : intent
  statusBar.innerHTML =
    `<span class="intent-label">意图：${escapeHtml(label)}</span>` +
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

  const avatar = document.createElement('div')
  avatar.className = 'avatar'
  avatar.textContent = isUser ? '🙋' : '🤖'

  const bubble = document.createElement('div')
  bubble.className = 'bubble'
  if (isUser) {
    bubble.textContent = content
  } else {
    bubble.innerHTML = marked.parse(content, { breaks: true })
  }

  div.appendChild(avatar)
  div.appendChild(bubble)
  chatContainer.appendChild(div)

  if (!isHistory) {
    exampleChipsContainer?.classList.add('hide')
  }

  scrollToBottom()
  return div
}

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

function showWelcome() {
  chatContainer.innerHTML = ''
  const welcome = document.createElement('div')
  welcome.className = 'message welcome'
  const bubble = document.createElement('div')
  bubble.className = 'bubble'
  bubble.innerHTML = '👋 您好！我是智能客服助手。<br>请描述您的问题，我将为您解答。'
  welcome.appendChild(bubble)
  chatContainer.appendChild(welcome)
  exampleChipsContainer?.classList.remove('hide')
  setStatus()
}

/* ============================================================
   会话列表
   ============================================================ */

async function loadSessions() {
  if (!state.token) return
  try {
    const resp = await fetch('/api/sessions', { headers: authHeaders() })
    if (resp.status === 401) { logout(); return }
    if (!resp.ok) return
    const data = await resp.json()
    const sessions = data.sessions || []

    if (!sessionsList) return
    sessionsList.innerHTML = ''

    // 当前选中的 session
    const activeId = state.sessionId

    for (const s of sessions) {
      const item = document.createElement('div')
      item.className = `session-item${s.session_id === activeId ? ' active' : ''}`
      item.dataset.sessionId = s.session_id
      item.innerHTML = `
        <span class="session-preview">${escapeHtml(s.first_message || '新会话')}</span>
        <span class="session-meta">${s.msg_count} 条 · ${s.updated_at.slice(0, 10)}</span>
      `
      item.addEventListener('click', () => switchSession(s.session_id))
      sessionsList.appendChild(item)
    }
  } catch {
    // 静默
  }
}

async function switchSession(sessionId) {
  state.sessionId = sessionId
  localStorage.setItem('cs_session_id', sessionId)
  showWelcome()
  await loadHistory(sessionId)
  loadSessions()
}

/* ============================================================
   对话历史
   ============================================================ */

async function loadHistory(sessionId) {
  try {
    const resp = await fetch(`/api/history/${encodeURIComponent(sessionId)}`, {
      headers: authHeaders(),
    })
    if (resp.status === 401) { logout(); return }
    if (!resp.ok) { return }
    const data = await resp.json()
    const messages = data.messages || []
    if (messages.length === 0) return

    chatContainer.innerHTML = ''
    exampleChipsContainer?.classList.add('hide')
    for (const msg of messages) {
      addMessage(msg.role, msg.content, true)
    }
    setStatus()
  } catch {
    // 静默
  }
}

/* ============================================================
   核心功能：发送消息
   ============================================================ */

async function sendMessage() {
  const text = messageInput.value.trim()
  if (!text || state.isLoading) return

  state.isLoading = true
  sendBtn.disabled = true
  messageInput.disabled = true
  messageInput.value = ''

  const sessionId = state.sessionId || uuidv4()
  if (!state.sessionId) {
    state.sessionId = sessionId
    localStorage.setItem('cs_session_id', sessionId)
  }

  addMessage('user', text)
  addTypingIndicator()
  statusBar.textContent = '⏳ 思考中，请稍候...'

  try {
    const controller = new AbortController()
    const timeoutId = setTimeout(() => controller.abort(), 120000)

    const resp = await fetch('/api/chat', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ message: text, session_id: sessionId }),
      signal: controller.signal,
    })
    clearTimeout(timeoutId)

    removeTypingIndicator()

    if (resp.status === 401) { logout(); return }

    if (!resp.ok) {
      const errText = await resp.text().catch(() => '')
      addMessage('assistant', `⚠️ **请求失败**：服务器返回 ${resp.status}${errText ? ` — ${errText}` : ''}`)
      setStatus(undefined, '⚠️ 请求异常')
      return
    }

    const data = await resp.json()

    if (data.session_id && data.session_id !== state.sessionId) {
      state.sessionId = data.session_id
      localStorage.setItem('cs_session_id', data.session_id)
    }

    addMessage('assistant', data.response || '抱歉，没有获取到回复')

    const intentLabel = data.intent || 'unknown'
    setStatus(intentLabel, data.compliance_passed !== false)

    // 刷新会话列表
    loadSessions()
  } catch (err) {
    removeTypingIndicator()
    if (err.name === 'AbortError') {
      addMessage('assistant', '⏰ **请求超时**：后端处理时间过长，请稍后重试。')
      setStatus(undefined, '⏰ 请求超时')
    } else if (err instanceof TypeError && err.message.includes('fetch')) {
      addMessage('assistant', '⚠️ **连接失败**：无法连接到后端服务。')
      setStatus(undefined, '⚠️ 连接异常')
    } else {
      addMessage('assistant', `⚠️ **请求出错**: ${escapeHtml(err.message)}`)
      setStatus(undefined, '⚠️ 异常')
    }
  } finally {
    state.isLoading = false
    sendBtn.disabled = false
    messageInput.disabled = false
    messageInput.focus()
  }
}

/* ============================================================
   转人工
   ============================================================ */

async function escalateToHuman() {
  if (state.isLoading) return
  if (!confirm('确认转接人工客服？')) return

  state.isLoading = true
  statusBar.textContent = '⏳ 转接中...'

  try {
    const resp = await fetch('/api/chat/escalate', {
      method: 'POST',
      headers: authHeaders(),
      body: JSON.stringify({ session_id: state.sessionId, reason: '用户请求转人工客服' }),
    })

    if (resp.status === 401) { logout(); return }

    const data = await resp.json()
    addMessage('assistant', `🎧 ${data.message}`)
    setStatus('escalated', true)
  } catch {
    addMessage('assistant', '⚠️ 转接失败，请重试')
  } finally {
    state.isLoading = false
  }
}

/* ============================================================
   初始化
   ============================================================ */

function init() {
  if (!state.token) {
    window.location.href = '/login'
    return
  }

  // 用户 badge
  if (userBadge) {
    const entName = state.enterpriseId
    const display = state.displayName || state.userId
    userBadge.textContent = `${entName} | ${display}`
  }

  if (logoutBtn) logoutBtn.style.display = ''

  // 加载会话列表
  loadSessions()

  // 恢复历史会话
  if (state.sessionId) {
    loadHistory(state.sessionId)
  } else {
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
  clearBtn.addEventListener('click', () => { showWelcome() })
  if (logoutBtn) logoutBtn.addEventListener('click', logout)
  if (newChatBtn) newChatBtn.addEventListener('click', newChat)
  if (escalateBtn) escalateBtn.addEventListener('click', escalateToHuman)
  if (sidebarToggle) {
    sidebarToggle.addEventListener('click', () => {
      document.body.classList.toggle('sidebar-open')
    })
  }

  // 示例问题点击
  for (const chip of exampleChips) {
    chip.addEventListener('click', () => {
      messageInput.value = chip.dataset.message
      sendMessage()
    })
  }

  messageInput.focus()
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init)
} else {
  init()
}
