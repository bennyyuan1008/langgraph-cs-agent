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
    var cards = [
      ['🏢 企业数', d.enterprise_count], ['👥 用户数', d.user_count],
      ['🎫 工单总数', d.ticket_total], ['📅 今日新增', d.ticket_today],
      ['⏳ 待处理', d.pending_tickets], ['🚨 已升级', d.escalated_tickets],
    ]
    var html = ''
    cards.forEach(function (c) { html += '<div class="stat-card"><div class="stat-num">' + c[1] + '</div><div>' + c[0] + '</div></div>' })
    var stats = $('#stats'); if (stats) stats.innerHTML = html

    var counts = d.ticket_by_status || {}
    var labels = { created:'已创建', processing:'处理中', pending_review:'待审核', resolved:'已解决', closed:'已关闭', escalated:'已升级' }
    var chartHtml = ''
    for (var st in counts) { chartHtml += '<span class="status-tag">' + (labels[st]||st) + ': ' + counts[st] + '</span> ' }
    var chart = $('#ticket-chart'); if (chart) chart.innerHTML = chartHtml || '<span>暂无工单</span>'

    var rows = ''
    ;(d.enterprises||[]).forEach(function (e) { rows += '<tr><td>' + e.id + '</td><td>' + e.name + '</td></tr>' })
    var tbody = $('#ent-summary tbody'); if (tbody) tbody.innerHTML = rows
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
    var pl = { low:'普通', medium:'中等', high:'高', urgent:'🔥紧急' }
    var rows = ''
    ;(d.tickets||[]).forEach(function (t) {
      rows += '<tr><td><code>' + t.ticket_id + '</code></td><td>' + (t.enterprise_id||'') + '</td><td>' + t.type + '</td><td>' + (pl[t.priority]||t.priority) + '</td><td>' + (sl[t.status]||t.status) + '</td><td>' + (t.summary||'').slice(0,30) + '</td><td>'
        + '<button onclick="window._viewTicket(\'' + t.ticket_id + '\')">查看</button> '
        + '<button onclick="window._quickStatus(\'' + t.ticket_id + '\',\'processing\')">处理</button> '
        + '<button onclick="window._quickStatus(\'' + t.ticket_id + '\',\'resolved\')">解决</button></td></tr>'
    })
    var tb = $('#tickets-table tbody'); if (tb) tb.innerHTML = rows
    loadEnterpriseOptions()
  } catch (err) { console.error('tickets', err) }
}

window._viewTicket = async function (tid) {
  var resp = await fetch('/api/admin/tickets/' + tid, { headers: authHeaders() })
  var d = await resp.json(), t = d.ticket
  var panel = $('#ticket-detail'); if (!panel) return
  panel.style.display = 'block'
  panel.innerHTML = '<h3>工单: ' + t.ticket_id + '</h3>'
    + '<p><b>企业:</b> ' + t.enterprise_id + ' | <b>类型:</b> ' + t.type + ' | <b>优先级:</b> ' + t.priority + ' | <b>状态:</b> ' + t.status + '</p>'
    + '<p><b>摘要:</b> ' + t.summary + '</p><p><b>详情:</b> ' + t.details + '</p>'
    + '<p><b>创建:</b> ' + t.created_at + ' | <b>更新:</b> ' + t.updated_at + '</p>'
    + '<div style="margin-top:8px">'
    + '<button onclick="window._quickStatus(\'' + t.ticket_id + '\',\'processing\')">标记处理中</button> '
    + '<button onclick="window._quickStatus(\'' + t.ticket_id + '\',\'pending_review\')">待审核</button> '
    + '<button onclick="window._quickStatus(\'' + t.ticket_id + '\',\'resolved\')">已解决</button> '
    + '<button onclick="window._quickStatus(\'' + t.ticket_id + '\',\'closed\')">关闭</button></div>'
    + '<button onclick=\"document.getElementById(\'ticket-detail\').style.display=\'none\'\" style=\"margin-top:8px\">关闭</button>'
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
      rows += '<tr><td>' + k.enterprise_id + '</td><td>' + k.name + '</td><td>' + k.document_count + '</td></tr>'
    })
    var tb = $('#knowledge-table tbody'); if (tb) tb.innerHTML = rows
  } catch (err) { console.error('knowledge', err) }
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

}) // DOMContentLoaded
