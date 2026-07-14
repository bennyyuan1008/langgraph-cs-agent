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
  ws: null,
  escalated: localStorage.getItem('cs_escalated') === '1',
  ticketId: localStorage.getItem('cs_ticket_id') || '',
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
  disconnectWS()
  state.escalated = false
  state.ticketId = ''
  localStorage.removeItem('cs_escalated')
  localStorage.removeItem('cs_ticket_id')
  if (escalateBtn) { escalateBtn.textContent = '🎧 转人工'; escalateBtn.classList.remove('active'); escalateBtn.title = '转人工客服' }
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

    const activeId = state.sessionId
    // 如果当前 session 不在列表中，补到最前面
    if (activeId && !sessions.some(s => s.session_id === activeId)) {
      sessions.unshift({ session_id: activeId, first_message: '', msg_count: 0, updated_at: '' })
    }

    for (const s of sessions) {
      const item = document.createElement('div')
      item.className = `session-item${s.session_id === activeId ? ' active' : ''}`
      item.dataset.sessionId = s.session_id
      item.innerHTML = `
        <div class="session-row">
          <span class="session-preview">${escapeHtml(s.first_message || '💬 新会话')}</span>
          <span class="session-actions">
            <button class="session-btn" title="重命名" onclick="event.stopPropagation();renameSession('${s.session_id}')">✏️</button>
            <button class="session-btn" title="删除" onclick="event.stopPropagation();deleteSession('${s.session_id}')">🗑</button>
          </span>
        </div>
        <span class="session-meta">${s.msg_count ? s.msg_count + ' 条' : ''}${s.updated_at ? ' · ' + s.updated_at.slice(0, 10) : ''}</span>
      `
      item.addEventListener('click', () => switchSession(s.session_id))
      sessionsList.appendChild(item)
    }
  } catch {
    // 静默
  }
}

async function renameSession(sessionId) {
  const name = prompt('新名称：')
  if (!name || !name.trim()) return
  await fetch(`/api/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'PUT', headers: authHeaders(),
    body: JSON.stringify({ name: name.trim() })
  })
  loadSessions()
}

async function deleteSession(sessionId) {
  if (!confirm('确认删除该会话？')) return
  await fetch(`/api/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE', headers: authHeaders()
  })
  // 如果删除的是当前会话，新建一个
  if (state.sessionId === sessionId) {
    state.sessionId = uuidv4()
    localStorage.setItem('cs_session_id', state.sessionId)
    showWelcome()
  }
  loadSessions()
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
    if (!resp.ok) {
      console.warn('loadHistory failed:', resp.status)
      return
    }
    const data = await resp.json()
    const messages = data.messages || []
    if (messages.length === 0) {
      console.log('loadHistory: no messages for', sessionId)
      return
    }

    chatContainer.innerHTML = ''
    exampleChipsContainer?.classList.add('hide')
    for (const msg of messages) {
      addMessage(msg.role, msg.content, true)
      // 检测是否在转人工中（历史里有 🎧 消息）
      if (msg.content && msg.content.includes('🎧')) {
        state.escalated = true
      }
    }
    setStatus()
    // 如果在转人工中，自动重连 WebSocket
    if (state.escalated && state.sessionId) {
      connectWS()
    }
  } catch (err) {
    console.error('loadHistory error:', err)
  }
}

/* ============================================================
   核心功能：发送消息
   ============================================================ */

async function sendMessage() {
  const text = messageInput.value.trim()
  if (!text || state.isLoading) return

  // 转人工模式 → WebSocket 发送
  if (state.escalated) {
    if (state.ws && (state.ws.readyState === WebSocket.OPEN || state.ws.readyState === WebSocket.CONNECTING)) {
      var sendFn = function () {
        if (state.ws && state.ws.readyState === WebSocket.OPEN) {
          state.ws.send(JSON.stringify({ type: 'chat', content: text }))
        } else { setTimeout(sendFn, 200) }
      }
      if (state.ws.readyState === WebSocket.OPEN) { state.ws.send(JSON.stringify({ type: 'chat', content: text })) }
      else { setTimeout(sendFn, 200) }
    } else {
      connectWS()
    }
    addMessage('user', text)
    messageInput.value = ''
    return
  }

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

function connectWS() {
  if (!state.token || !state.sessionId) return
  if (state.ws && state.ws.readyState === WebSocket.OPEN) return
  disconnectWS()
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const ws = new WebSocket(`${proto}://${location.host}/ws/chat?token=${encodeURIComponent(state.token)}&session_id=${encodeURIComponent(state.sessionId)}`)
  state.ws = ws
  ws.onopen = () => {
    console.log('[WS] connected, session:', state.sessionId)
    state.escalated = true
    localStorage.setItem('cs_escalated', '1')
  }
  ws.onmessage = (e) => {
    const d = JSON.parse(e.data)
    if (d.type === 'reply') {
      addMessage('assistant', d.content)
      setStatus('escalated', true)
    } else if (d.type === 'error') {
      addMessage('assistant', '⚠️ ' + d.content)
    }
  }
  ws.onclose = () => {
    state.ws = null
    // 3 秒后自动重连
    if (state.escalated) {
      setTimeout(() => { if (state.escalated && !state.ws) connectWS() }, 3000)
    }
  }
  ws.onerror = () => { state.ws = null }
}

function disconnectWS() {
  if (state.ws) { state.ws.close(); state.ws = null }
}

async function escalateToHuman() {
  if (state.isLoading) return

  // 已在人工服务中 → 提示
  if (state.escalated) {
    addMessage('assistant', '🎧 您已在人工服务中' + (state.ticketId ? '（工单号: ' + state.ticketId + '）' : '') + '，请直接发送消息')
    return
  }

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
    state.escalated = true
    state.ticketId = data.ticket_id || ''
    localStorage.setItem('cs_escalated', '1')
    localStorage.setItem('cs_ticket_id', state.ticketId)
    addMessage('assistant', `🎧 ${data.message}`)
    setStatus('escalated', true)
    if (escalateBtn) { escalateBtn.textContent = '🔴 人工服务中'; escalateBtn.classList.add('active'); escalateBtn.title = '点击结束人工服务' }
    connectWS()
  } catch {
    addMessage('assistant', '⚠️ 转接失败，请重试')
  } finally {
    state.isLoading = false
  }
}

async function endEscalation() {
  if (!state.escalated) return
  if (!confirm('确认结束人工服务？')) return
  // 标记 ticket resolved
  if (state.ticketId) {
    try {
      await fetch('/api/admin/tickets/' + state.ticketId + '/status', {
        method: 'PATCH', headers: authHeaders(),
        body: JSON.stringify({ status: 'resolved' })
      })
    } catch (e) {}
  }
  disconnectWS()
  state.escalated = false
  state.ticketId = ''
  localStorage.removeItem('cs_escalated')
  localStorage.removeItem('cs_ticket_id')
  if (escalateBtn) { escalateBtn.textContent = '🎧 转人工'; escalateBtn.classList.remove('active'); escalateBtn.title = '转人工客服' }
  addMessage('assistant', '✅ 人工服务已结束，您的问题得到解决了吗？如有需要可随时再次转接。')
  setStatus('resolved', true)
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

  // 如果之前就在转人工中，自动重连 WebSocket
  if (state.escalated) {
    connectWS()
    if (escalateBtn) { escalateBtn.textContent = '🔴 人工服务中'; escalateBtn.classList.add('active'); escalateBtn.title = '点击结束人工服务' }
  }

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
  if (logoutBtn) logoutBtn.addEventListener('click', logout)
  if (newChatBtn) newChatBtn.addEventListener('click', newChat)
  if (escalateBtn) {
    escalateBtn.addEventListener('click', function () {
      if (state.escalated) { endEscalation() } else { escalateToHuman() }
    })
    if (state.escalated) escalateBtn.textContent = '🎧 人工服务中'
  }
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
