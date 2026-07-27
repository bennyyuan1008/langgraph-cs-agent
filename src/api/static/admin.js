/**
 * 管理后台 JS
 */
document.addEventListener('DOMContentLoaded', function () {

const $ = (s, c) => (c || document).querySelector(s)

const state = {
  token: localStorage.getItem('cs_token') || '',
  enterpriseId: localStorage.getItem('cs_enterprise_id') || '',
  role: localStorage.getItem('cs_role') || '',
}

function authHeaders() {
  return { 'Content-Type': 'application/json', 'Authorization': `Bearer ${state.token}` }
}

function logout() {
  ['cs_token','cs_enterprise_id','cs_user_id','cs_username','cs_display_name','cs_role']
    .forEach(k => localStorage.removeItem(k))
  window.location.href = '/login'
}
window._logout = logout

function showMsg(text, ok) {
  var el = $('#msg')
  if (!el) return
  el.textContent = text
  el.className = 'admin-msg ' + (ok !== false ? 'ok' : 'err')
  el.style.display = 'block'
  setTimeout(function () { el.style.display = 'none' }, 4000)
}

// ── Tab 切换 ──
document.querySelectorAll('.nav-item').forEach(function (a) {
  a.addEventListener('click', function (e) {
    e.preventDefault()
    var tab = a.dataset.tab
    document.querySelectorAll('.nav-item').forEach(function (n) { n.classList.remove('active') })
    a.classList.add('active')
    document.querySelectorAll('.tab-content').forEach(function (t) { t.classList.remove('active') })
    var el = $('#tab-' + tab)
    if (el) el.classList.add('active')
    if (tab === 'dashboard') loadDashboard()
    if (tab === 'tickets') loadTickets()
    if (tab === 'users') loadUsers()
    if (tab === 'enterprises') loadEnterprises()
    if (tab === 'knowledge') loadKnowledge()
  })
})

// ── 仪表盘 ──
async function loadDashboard() {
  try {
    var resp = await fetch('/api/admin/dashboard', { headers: authHeaders() })
    if (resp.status === 401 || resp.status === 403) { logout(); return }
    var d = await resp.json()

    // 顶部摘要
    var summary = $('#dash-summary')
    if (summary) summary.innerHTML = '<span class=\"dash-num\">' + d.ticket_total + '</span> 工单总量 &nbsp;|&nbsp; <span class=\"dash-num\">' + d.pending_tickets + '</span> 待处理 &nbsp;|&nbsp; <span class=\"dash-num\">' + d.enterprise_count + '</span> 企业'

    // 核心卡片
    var cardDefs = [
      { icon: '🎫', label: '工单总数', num: d.ticket_total, color: '#3b82f6' },
      { icon: '📅', label: '今日新增', num: d.ticket_today, color: '#10b981' },
      { icon: '⏳', label: '待处理', num: d.pending_tickets, color: '#f59e0b' },
      { icon: '🚨', label: '已升级', num: d.escalated_tickets, color: '#ef4444' },
      { icon: '👥', label: '用户数', num: d.user_count, color: '#8b5cf6' },
    ]
    var cardsHtml = ''
    cardDefs.forEach(function (c) {
      cardsHtml += '<div class=\"dash-card\" style=\"border-top:3px solid ' + c.color + '\">'
        + '<div class=\"dash-card-icon\">' + c.icon + '</div>'
        + '<div class=\"dash-card-num\">' + c.num + '</div>'
        + '<div class=\"dash-card-label\">' + c.label + '</div></div>'
    })
    var stats = $('#stats'); if (stats) stats.innerHTML = cardsHtml

    // 状态分布 - 进度条风格
    var counts = d.ticket_by_status || {}
    var labels = { created:'已创建', processing:'处理中', pending_review:'待审核', resolved:'已解决', closed:'已关闭', escalated:'🚨已升级' }
    var colors = { created:'#3b82f6', processing:'#f59e0b', pending_review:'#8b5cf6', resolved:'#10b981', closed:'#6b7280', escalated:'#ef4444' }
    var total = d.ticket_total || 1
    var chartHtml = ''
    for (var st in counts) {
      var pct = Math.round(counts[st] / total * 100)
      chartHtml += '<div class=\"chart-row\"><span class=\"chart-label\">' + (labels[st]||st) + '</span>'
        + '<div class=\"chart-bar-bg\"><div class=\"chart-bar-fill\" style=\"width:' + pct + '%;background:' + (colors[st]||'#999') + '\"></div></div>'
        + '<span class=\"chart-num\">' + counts[st] + '</span></div>'
    }
    var chart = $('#ticket-chart'); if (chart) chart.innerHTML = chartHtml || '<div class=\"chart-empty\">暂无工单数据</div>'

    // 各企业工单表格
    var entHtml = ''
    var entStats = d.enterprise_stats || []
    if (entStats.length > 0) {
      entHtml += '<table class=\"data-table\"><thead><tr><th>企业</th><th>总量</th><th>今日</th><th>待处理</th><th>已解决</th><th>已升级</th></tr></thead><tbody>'
      entStats.forEach(function (e) {
        entHtml += '<tr><td><b>' + e.name + '</b><br><small>' + e.enterprise_id + '</small></td>'
          + '<td>' + e.total + '</td><td>' + e.today + '</td>'
          + '<td><span style=\"color:#f59e0b\">' + (e.created + e.processing) + '</span></td>'
          + '<td><span style=\"color:#10b981\">' + e.resolved + '</span></td>'
          + '<td><span style=\"color:#ef4444\">' + e.escalated + '</span></td></tr>'
      })
      entHtml += '</tbody></table>'
    } else {
      entHtml = '<div class=\"chart-empty\">暂无企业数据</div>'
    }
    var entDiv = $('#ent-stats'); if (entDiv) entDiv.innerHTML = entHtml

    loadEnterpriseOptions()
  } catch (err) { console.error('dashboard', err) }
}

// ── 工单 ──
async function loadTickets() {
  try {
    var ent = $('#filter-enterprise'), st = $('#filter-status')
    var params = new URLSearchParams()
    if (ent && ent.value) params.set('enterprise_id', ent.value)
    if (st && st.value) params.set('status', st.value)
    var resp = await fetch('/api/admin/tickets?' + params.toString(), { headers: authHeaders() })
    var d = await resp.json()
    var sl = { created:'已创建', processing:'处理中', pending_review:'待审核', resolved:'已解决', closed:'已关闭', escalated:'🚨已升级' }
    var statColors = { escalated:'#ef4444', processing:'#f59e0b', created:'#3b82f6', pending_review:'#8b5cf6', resolved:'#10b981', closed:'#6b7280' }
    var html = ''
    ;(d.tickets||[]).forEach(function (t) {
      html += '<div class=\"ticket-card' + (t.status==='escalated'?' ticket-card-urgent':'') + '\" onclick=\"window._viewTicket(\'' + t.ticket_id + '\')\">'
        + '<div class=\"ticket-card-header\"><code>' + t.ticket_id + '</code>'
        + '<span class=\"ticket-status-dot\" style=\"background:' + (statColors[t.status]||'#999') + '\"></span>'
        + '<span style=\"color:' + (statColors[t.status]||'#999') + ';font-weight:600;font-size:12px\">' + (sl[t.status]||t.status) + '</span>'
        + '<span style=\"margin-left:auto;font-size:11px;color:var(--text-tertiary)\">' + (t.enterprise_id||'') + '</span></div>'
        + '<div class=\"ticket-card-body\">' + (t.summary||'无摘要').slice(0,60) + '</div>'
        + '<div class=\"ticket-card-footer\">' + (t.created_at||'').slice(0,16) + '</div></div>'
    })
    var list = $('#tickets-list'); if (list) list.innerHTML = html || '<div class=\"ticket-empty\">暂无工单</div>'
    loadEnterpriseOptions()
  } catch (err) { console.error('tickets', err) }
}

var _wsAdmin = null

window._viewTicket = async function (tid) {
  // 断开旧连接
  if (_wsAdmin) { _wsAdmin.close(); _wsAdmin = null }

  // 高亮左侧选中卡片
  document.querySelectorAll('.ticket-card').forEach(function (c) { c.classList.remove('active') })
  var card = document.querySelector('.ticket-card[onclick*=\"' + tid + '\"]')
  if (card) card.classList.add('active')

  try {
    var resp = await fetch('/api/admin/tickets/' + tid, { headers: authHeaders() })
    var d = await resp.json()
  } catch (e) { console.error('viewTicket fetch error', e); return }

  var t = d.ticket, msgs = d.messages || []
  if (!t) { var panel2 = $('#ticket-detail'); if (panel2) panel2.innerHTML = '<div class=\"ticket-empty\">工单不存在或已被删除</div>'; return }
  var panel = $('#ticket-detail'); if (!panel) return
  panel.innerHTML = '<div style=\"padding:4px\"><h3 style=\"margin-bottom:12px\">工单: ' + t.ticket_id + '</h3>'
    + '<div class=\"ticket-meta\"><span>🏢 ' + (t.enterprise_id||'') + '</span><span>👤 ' + (t.user_id||'').slice(-12) + '</span><span>📝 ' + t.type + '</span><span>⚡ ' + t.priority + '</span><span>📊 ' + t.status + '</span></div>'
    + '<p style=\"margin:8px 0;color:var(--text-secondary);font-size:13px\"><b>摘要:</b> ' + (t.summary||'') + '</p>'
    + '<p style=\"margin:8px 0;color:var(--text-secondary);font-size:13px\"><b>详情:</b> ' + (t.details||'') + '</p>'
    + '<div style=\"margin-bottom:12px\">'
    + '<button onclick=\"window._quickStatus(\'' + t.ticket_id + '\',\'processing\')\" style=\"margin-right:4px\">处理中</button>'
    + '<button onclick=\"window._quickStatus(\'' + t.ticket_id + '\',\'pending_review\')\" style=\"margin-right:4px\">待审核</button>'
    + '<button onclick=\"window._quickStatus(\'' + t.ticket_id + '\',\'resolved\')\" style=\"margin-right:4px\">已解决</button>'
    + '<button onclick=\"window._quickStatus(\'' + t.ticket_id + '\',\'closed\')\">关闭</button></div>'
    + '<div id=\"ticket-chat\" style=\"border-top:1px solid var(--border);padding-top:12px\"><b>💬 对话记录</b><div id=\"ticket-msgs\" style=\"max-height:350px;overflow-y:auto;margin:8px 0\">加载中...</div>'
    + '<div style=\"display:flex;gap:8px\"><input id=\"ticket-reply-input\" placeholder=\"输入回复...\" style=\"flex:1;padding:6px 10px;border:1px solid var(--border);border-radius:4px;font-size:13px\"><button onclick=\"window._replyTicket(\'' + t.ticket_id + '\')\">发送</button></div></div></div>'

  _connectAdminWS(tid)
  // 渲染对话历史
  _renderMsgs(msgs)
  // Enter 键发送
  setTimeout(function () {
    var inp = document.getElementById('ticket-reply-input')
    if (inp) inp.addEventListener('keydown', function (e) { if (e.key === 'Enter') window._replyTicket(tid) })
  }, 100)
}

window._closeTicketDetail = function () {
  if (_wsAdmin) { _wsAdmin.close(); _wsAdmin = null }
  var el = $('#ticket-detail'); if (el) el.innerHTML = '<div class=\"ticket-empty\">👈 点击左侧工单查看详情</div>'
}

function _scrollMsgs() {
  var el = document.getElementById('ticket-msgs')
  if (el) el.scrollTop = el.scrollHeight
}

function _renderMsgs(msgs) {
  msgs = msgs || []
  var html = ''
  msgs.forEach(function (m) {
    var isUser = m.role === 'user'
    var content = m.content || ''
    var isAdminReply = !isUser && content.indexOf('🎧') === 0
    var label = isUser ? '🙋 用户' : (isAdminReply ? '🎧 人工回复' : '🤖 系统')
    var bg = isUser ? 'background:#dbeafe;color:#1f2937;' : (isAdminReply ? 'background:#dcfce7;color:#1f2937;' : 'background:#f3f4f6;color:#1f2937;')
    html += '<div class=\"ticket-msg\" style=\"margin:4px 0;padding:4px 8px;border-radius:6px;' + bg + '\"><b>' + label + ':</b> ' + content.slice(0,200) + '</div>'
  })
  var el = document.getElementById('ticket-msgs')
  if (el) el.innerHTML = html || '<div style=\"color:var(--text-tertiary)\">暂无对话记录</div>'
  _scrollMsgs()
}

window._replyTicket = async function (tid) {
  var input = document.getElementById('ticket-reply-input')
  if (!input) return
  var content = input.value.trim()
  if (!content) return

  // WS 未连就先连，再等 500ms 重试发送
  if (!_wsAdmin || (_wsAdmin.readyState !== WebSocket.OPEN && _wsAdmin.readyState !== WebSocket.CONNECTING)) {
    _connectAdminWS(tid)
  }
  input.value = ''
  var el = document.getElementById('ticket-msgs')
  if (el) el.innerHTML += '<div class=\"ticket-msg\" style=\"margin:4px 0;padding:4px 8px;border-radius:6px;background:#dcfce7;color:#1f2937;\"><b>🎧 我:</b> ' + content + '</div>'
  _scrollMsgs()

  // 等 WS 就绪后发送，最多重试 10 次（2s）
  var retries = 0
  var trySend = function () {
    if (_wsAdmin && _wsAdmin.readyState === WebSocket.OPEN) {
      _wsAdmin.send(JSON.stringify({ type: 'reply', content: content }))
    } else if (retries < 10) {
      retries++
      setTimeout(trySend, 200)
    } else {
      showMsg('发送失败，请刷新页面重试', false)
    }
  }
  trySend()
}

// 连接管理端 WebSocket
function _connectAdminWS(tid) {
  if (_wsAdmin) _wsAdmin.close()
  var proto = location.protocol === 'https:' ? 'wss' : 'ws'
  var url = proto + '://' + location.host + '/ws/admin/ticket/' + tid + '?token=' + encodeURIComponent(state.token)
  _wsAdmin = new WebSocket(url)
  _wsAdmin.onopen = function () { console.log('[Admin WS] connected to', tid) }
  _wsAdmin.onmessage = function (e) {
    try {
      var d = JSON.parse(e.data)
      if (d.type === 'chat') {
        var el = document.getElementById('ticket-msgs')
        if (el) el.innerHTML += '<div class=\"ticket-msg\" style=\"margin:4px 0;padding:4px 8px;border-radius:6px;background:#dbeafe;color:#1f2937;\"><b>🙋 用户:</b> ' + (d.content||'').slice(0,300) + '</div>'
        _scrollMsgs()
      }
    } catch(ex) { console.error('[Admin WS] msg error', ex) }
  }
  _wsAdmin._tid = tid  // 记住 ticket_id 用于重连
  _wsAdmin.onclose = function (e) {
    _wsAdmin = null
    console.log('[Admin WS] closed', e.code)
    // 非主动关闭（不是切换工单），3s 后重连
    if (e.code !== 1000 && e.code !== 1005) {
      setTimeout(function () { if (!_wsAdmin && document.getElementById('ticket-detail').style.display !== 'none') _connectAdminWS(tid) }, 3000)
    }
  }
  _wsAdmin.onerror = function (e) { console.error('[Admin WS] error') }
}

window._quickStatus = async function (tid, status) {
  await fetch('/api/admin/tickets/' + tid + '/status', { method:'PATCH', headers:authHeaders(), body:JSON.stringify({status:status}) })
  showMsg('工单 ' + tid + ' → ' + status)
  loadTickets()
}

// ── 用户 ──
async function loadUsers() {
  try {
    var ent = $('#user-filter-ent')
    var url = '/api/admin/users' + (ent && ent.value ? '?enterprise_id=' + ent.value : '')
    var resp = await fetch(url, { headers: authHeaders() })
    var d = await resp.json()
    var rows = ''
    ;(d.users||[]).forEach(function (u) {
      rows += '<tr><td><code>' + u.user_id.slice(-12) + '</code></td><td>' + u.enterprise_id + '</td><td>' + u.username + '</td><td>' + u.display_name + '</td><td>' + (u.role==='admin'?'⭐管理员':'用户') + '</td><td>'
        + '<button onclick="window._showEditUser(\'' + u.user_id + '\',\'' + u.display_name + '\',\'' + u.role + '\')">编辑</button> '
        + '<button onclick="window._deleteUser(\'' + u.user_id + '\')">删除</button></td></tr>'
    })
    var tb = $('#users-table tbody'); if (tb) tb.innerHTML = rows
    loadEnterpriseOptions()
  } catch (err) { console.error('users', err) }
}

window._showAddUser = async function () {
  var resp = await fetch('/api/admin/enterprises', { headers: authHeaders() })
  var d = await resp.json()
  var opts = (d.enterprises||[]).map(function (e) {
    return '<option value="' + e.enterprise_id + '"' + (e.enterprise_id===state.enterpriseId?' selected':'') + '>' + (e.name||e.enterprise_id) + '</option>'
  }).join('')
  var panel = $('#user-form'); if (!panel) return
  panel.style.display = 'block'
  panel.innerHTML = '<h3>新增用户</h3>'
    + '<select id="new-user-ent">' + opts + '</select><br>'
    + '<input id="new-user-name" placeholder="用户名"><br>'
    + '<input id="new-user-pass" type="password" placeholder="密码"><br>'
    + '<input id="new-user-display" placeholder="显示名"><br>'
    + '<button onclick="window._createUser()">创建</button> '
    + '<button onclick=\"document.getElementById(\'user-form\').style.display=\'none\'\">取消</button>'
}

window._createUser = async function () {
  var resp = await fetch('/api/admin/users', { method:'POST', headers:authHeaders(),
    body:JSON.stringify({ enterprise_id:$('#new-user-ent').value, username:$('#new-user-name').value,
      password:$('#new-user-pass').value, display_name:$('#new-user-display').value }) })
  if (resp.ok) { showMsg('用户创建成功'); loadUsers(); var f = $('#user-form'); if (f) f.style.display = 'none' }
  else { var e = await resp.json(); showMsg(e.detail||'创建失败', false) }
}

window._showEditUser = function (uid, dname, role) {
  var panel = $('#user-form'); if (!panel) return
  panel.style.display = 'block'
  panel.innerHTML = '<h3>编辑用户</h3>'
    + '<input id="edit-user-id" type="hidden" value="' + uid + '">'
    + '<input id="edit-display" placeholder="显示名" value="' + dname + '"><br>'
    + '<select id="edit-role"><option value="member"' + (role==='member'?' selected':'') + '>用户</option><option value="admin"' + (role==='admin'?' selected':'') + '>管理员</option></select><br>'
    + '<input id="edit-pass" type="password" placeholder="新密码（留空不修改）"><br>'
    + '<button onclick="window._updateUser()">保存</button> '
    + '<button onclick=\"document.getElementById(\'user-form\').style.display=\'none\'\">取消</button>'
}

window._updateUser = async function () {
  var body = { display_name: $('#edit-display').value, role: $('#edit-role').value }
  var pass = $('#edit-pass').value; if (pass) body.password = pass
  await fetch('/api/admin/users/' + $('#edit-user-id').value, { method:'PUT', headers:authHeaders(), body:JSON.stringify(body) })
  showMsg('保存成功'); loadUsers(); var f = $('#user-form'); if (f) f.style.display = 'none'
}

window._deleteUser = async function (uid) {
  if (!confirm('确认删除该用户？')) return
  await fetch('/api/admin/users/' + uid, { method:'DELETE', headers:authHeaders() })
  showMsg('已删除'); loadUsers()
}

// ── 企业 ──
async function loadEnterprises() {
  try {
    var resp = await fetch('/api/admin/enterprises', { headers: authHeaders() })
    var d = await resp.json()
    var rows = ''
    ;(d.enterprises||[]).forEach(function (e) {
      rows += '<tr><td>' + e.enterprise_id + '</td><td>' + e.name + '</td><td>' + (e.created_at||'').slice(0,10) + '</td><td>'
        + '<button onclick="window._showEditEnterprise(\'' + e.enterprise_id + '\',\'' + (e.name||'').replace(/'/g,'\\\'') + '\')">编辑</button> '
        + '<button onclick="window._deleteEnterprise(\'' + e.enterprise_id + '\')">删除</button></td></tr>'
    })
    var tb = $('#enterprises-table tbody'); if (tb) tb.innerHTML = rows
  } catch (err) { console.error('enterprises', err) }
}

window._showAddEnterprise = function () {
  var panel = $('#ent-form'); if (!panel) return
  panel.style.display = 'block'
  panel.innerHTML = '<h3>新增企业</h3>'
    + '<input id="new-ent-id" placeholder="企业ID"><br>'
    + '<input id="new-ent-name" placeholder="企业名称"><br>'
    + '<button onclick="window._createEnterprise()">创建</button> '
    + '<button onclick=\"document.getElementById(\'ent-form\').style.display=\'none\'\">取消</button>'
}

window._createEnterprise = async function () {
  var resp = await fetch('/api/admin/enterprises', {
    method:'POST', headers:authHeaders(),
    body:JSON.stringify({ enterprise_id:$('#new-ent-id').value, name:$('#new-ent-name').value })
  })
  if (resp.ok) { showMsg('企业创建成功'); loadEnterprises(); var f = $('#ent-form'); if (f) f.style.display = 'none' }
  else { var e = await resp.json(); showMsg(e.detail||'创建失败', false) }
}

window._showEditEnterprise = function (eid, name) {
  var panel = $('#ent-form'); if (!panel) return
  panel.style.display = 'block'
  panel.innerHTML = '<h3>编辑企业: ' + eid + '</h3>'
    + '<input id="edit-ent-name" placeholder="企业名称" value="' + name + '"><br>'
    + '<button onclick="window._updateEnterprise(\'' + eid + '\')">保存</button> '
    + '<button onclick=\"document.getElementById(\'ent-form\').style.display=\'none\'\">取消</button>'
}

window._updateEnterprise = async function (eid) {
  var resp = await fetch('/api/admin/enterprises/' + eid, {
    method:'PUT', headers:authHeaders(),
    body:JSON.stringify({ name:$('#edit-ent-name').value })
  })
  if (resp.ok) { showMsg('保存成功'); loadEnterprises(); var f = $('#ent-form'); if (f) f.style.display = 'none' }
  else { var e = await resp.json(); showMsg(e.detail||'更新失败', false) }
}

window._deleteEnterprise = async function (eid) {
  if (!confirm('确认删除企业 ' + eid + '？将同时删除该企业所有用户。')) return
  await fetch('/api/admin/enterprises/' + eid, { method:'DELETE', headers:authHeaders() })
  showMsg('已删除'); loadEnterprises()
}

// ── 知识库 ──
async function loadKnowledge() {
  try {
    var resp = await fetch('/api/admin/knowledge', { headers: authHeaders() })
    var d = await resp.json()
    var rows = ''
    ;(d.knowledge||[]).forEach(function (k) {
      rows += '<tr><td><b>' + k.name + '</b><br><small>' + k.kb_id + '</small></td>'
        + '<td>' + (k.description||'') + '</td>'
        + '<td>' + (k.enterprises||[]).join(', ') + '</td>'
        + '<td>'
        + '<button onclick="window._importToKb(\'' + k.kb_id + '\')">📥 导入</button> '
        + '<button onclick="window._assignKb(\'' + k.kb_id + '\',\'' + (k.enterprises||[]).join(',') + '\')">🔗 分配</button> '
        + '<button onclick="window._deleteKb(\'' + k.kb_id + '\')">删除</button>'
        + '</td></tr>'
    })
    var tb = $('#knowledge-table tbody'); if (tb) tb.innerHTML = rows
  } catch (err) { console.error('knowledge', err) }
}

window._showAddKb = async function () {
  var enterprises = await fetch('/api/admin/enterprises', { headers: authHeaders() }).then(r => r.json())
  var panel = $('#kb-form'); if (!panel) return
  panel.style.display = 'block'
  var checks = ''
  ;(enterprises.enterprises||[]).forEach(function(e) {
    checks += '<label style=\"display:flex;align-items:center;gap:6px;margin:4px 0;cursor:pointer\"><input type=\"checkbox\" class=\"new-kb-ent\" value=\"' + e.enterprise_id + '\"> ' + (e.name||e.enterprise_id) + ' (' + e.enterprise_id + ')</label>'
  })
  panel.innerHTML = '<h3>新建知识库</h3>'
    + '<input id=\"new-kb-name\" placeholder=\"知识库名称\"><br>'
    + '<input id=\"new-kb-desc\" placeholder=\"描述\"><br>'
    + '<p style=\"margin:8px 0 4px;font-size:13px\">分配给企业：</p>' + checks
    + '<button onclick=\"window._createKb()\">创建</button> '
    + '<button onclick="document.getElementById(\'kb-form\').style.display=\'none\'">取消</button>'
}

window._createKb = async function () {
  var checks = document.querySelectorAll('.new-kb-ent')
  var entIds = []
  checks.forEach(function(cb) { if (cb.checked) entIds.push(cb.value) })
  var resp = await fetch('/api/admin/knowledge', {
    method: 'POST', headers: authHeaders(),
    body: JSON.stringify({ name: $('#new-kb-name').value, description: $('#new-kb-desc').value, enterprise_ids: entIds })
  })
  if (resp.ok) { showMsg('知识库创建成功'); loadKnowledge(); var f = $('#kb-form'); if (f) f.style.display = 'none' }
  else { var e = await resp.json(); showMsg(e.detail || '创建失败', false) }
}

window._deleteKb = async function (kbId) {
  if (!confirm('确认删除该知识库？关联分配也会删除。')) return
  await fetch('/api/admin/knowledge/' + kbId, { method: 'DELETE', headers: authHeaders() })
  showMsg('已删除'); loadKnowledge()
}

window._assignKb = async function (kbId, currentEnts) {
  var enterprises = await fetch('/api/admin/enterprises', { headers: authHeaders() }).then(r => r.json())
  var curList = currentEnts ? currentEnts.split(',').map(function(s){ return s.trim() }).filter(Boolean) : []
  var panel = $('#kb-form'); if (!panel) return
  panel.style.display = 'block'
  var checks = ''
  ;(enterprises.enterprises||[]).forEach(function(e) {
    var checked = curList.indexOf(e.enterprise_id) >= 0 ? ' checked' : ''
    checks += '<label style=\"display:flex;align-items:center;gap:6px;margin:4px 0;cursor:pointer\"><input type=\"checkbox\" class=\"kb-ent-check\" value=\"' + e.enterprise_id + '\"' + checked + '> ' + (e.name||e.enterprise_id) + ' (' + e.enterprise_id + ')</label>'
  })
  panel.innerHTML = '<h3>分配企业</h3>' + checks
    + '<button onclick="window._saveAssignKb(\'' + kbId + '\',\'' + currentEnts + '\')">保存</button> '
    + '<button onclick="document.getElementById(\'kb-form\').style.display=\'none\'">取消</button>'
}

window._saveAssignKb = async function (kbId, currentEnts) {
  var curList = currentEnts ? currentEnts.split(',').map(function(s){ return s.trim() }).filter(Boolean) : []
  var checks = document.querySelectorAll('.kb-ent-check')
  var newEnts = []
  checks.forEach(function(cb) { if (cb.checked) newEnts.push(cb.value) })
  // 取消未选中的
  for (var i = 0; i < curList.length; i++) {
    if (newEnts.indexOf(curList[i]) === -1) {
      await fetch('/api/admin/knowledge/' + kbId + '/assign', {
        method: 'POST', headers: authHeaders(),
        body: JSON.stringify({ enterprise_id: curList[i], remove: true })
      })
    }
  }
  // 添加新选中的
  for (var j = 0; j < newEnts.length; j++) {
    if (curList.indexOf(newEnts[j]) === -1) {
      await fetch('/api/admin/knowledge/' + kbId + '/assign', {
        method: 'POST', headers: authHeaders(),
        body: JSON.stringify({ enterprise_id: newEnts[j] })
      })
    }
  }
  showMsg('分配已更新'); loadKnowledge()
  var panel = $('#kb-form'); if (panel) panel.style.display = 'none'
}

window._importToKb = async function (kbId) {
  var input = document.createElement('input')
  input.type = 'file'; input.accept = '.json,.csv,.txt'
  input.onchange = async function () {
    var file = input.files[0]; if (!file) return
    var formData = new FormData()
    formData.append('file', file)
    formData.append('format', file.name.endsWith('.json') ? 'json' : file.name.endsWith('.csv') ? 'csv' : 'txt')
    formData.append('content_field', 'content')
    showMsg('导入中...')
    var resp = await fetch('/api/admin/knowledge/' + kbId + '/import', { method: 'POST', headers: authHeaders(), body: formData })
    var d = await resp.json()
    showMsg('导入完成: ' + d.imported + ' 条文档, ' + (d.duration_ms||0) + 'ms')
    loadKnowledge()
  }
  input.click()
}

// ── 工具 ──
async function loadEnterpriseOptions() {
  try {
    var resp = await fetch('/api/admin/enterprises', { headers: authHeaders() })
    var d = await resp.json()
    var opts = '<option value="">全部企业</option>' + (d.enterprises||[]).map(function (e) {
      return '<option value="' + e.enterprise_id + '">' + (e.name||e.enterprise_id) + '</option>'
    }).join('')
    var s1 = $('#filter-enterprise'); if (s1) s1.innerHTML = opts
    var s2 = $('#user-filter-ent'); if (s2) s2.innerHTML = opts
  } catch (err) {}
}

// ── 初始化 ──
if (!state.token || state.role !== 'admin') {
  window.location.href = '/login'
} else {
  var nm = $('#admin-name'); if (nm) nm.textContent = localStorage.getItem('cs_display_name') || '管理员'
  loadDashboard()
}

// ── 按钮事件绑定 ──
var btnFt = $('#btn-filter-tickets'); if (btnFt) btnFt.addEventListener('click', loadTickets)
var btnFu = $('#btn-filter-users'); if (btnFu) btnFu.addEventListener('click', loadUsers)
var btnAu = $('#btn-add-user'); if (btnAu) btnAu.addEventListener('click', window._showAddUser)
var btnAe = $('#btn-add-enterprise'); if (btnAe) btnAe.addEventListener('click', window._showAddEnterprise)
var btnAk = $('#btn-add-kb'); if (btnAk) btnAk.addEventListener('click', window._showAddKb)

}) // DOMContentLoaded
