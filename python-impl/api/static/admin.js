/**
 * 管理后台 JS
 */
const $ = (s, c = document) => c.querySelector(s)
const state = {
  token: localStorage.getItem('cs_token') || '',
  enterpriseId: localStorage.getItem('cs_enterprise_id') || '',
  role: localStorage.getItem('cs_role') || '',
}

function authHeaders() {
  return {
    'Content-Type': 'application/json',
    'Authorization': `Bearer ${state.token}`,
  }
}

function logout() {
  ['cs_token','cs_enterprise_id','cs_user_id','cs_username','cs_display_name','cs_role'].forEach(k => localStorage.removeItem(k))
  window.location.href = '/login'
}

function showMsg(text, ok = true) {
  const el = $('#msg')
  el.textContent = text
  el.className = 'admin-msg ' + (ok ? 'ok' : 'err')
  el.style.display = 'block'
  setTimeout(() => el.style.display = 'none', 4000)
}

// ── Tab 切换 ──
document.querySelectorAll('.nav-item').forEach(a => {
  a.addEventListener('click', e => {
    e.preventDefault()
    const tab = a.dataset.tab
    document.querySelectorAll('.nav-item').forEach(n => n.classList.remove('active'))
    a.classList.add('active')
    document.querySelectorAll('.tab-content').forEach(t => t.classList.remove('active'))
    $('#tab-' + tab).classList.add('active')
    if (tab === 'dashboard') loadDashboard()
    if (tab === 'tickets') loadTickets()
    if (tab === 'users') loadUsers()
    if (tab === 'enterprises') loadEnterprises()
  })
})

// ── 仪表盘 ──
async function loadDashboard() {
  const resp = await fetch('/api/admin/dashboard', { headers: authHeaders() })
  if (resp.status === 401 || resp.status === 403) { logout(); return }
  const d = await resp.json()
  let html = ''
  const cards = [
    ['🏢 企业数', d.enterprise_count],
    ['👥 用户数', d.user_count],
    ['🎫 工单总数', d.ticket_total],
    ['📅 今日新增', d.ticket_today],
    ['⏳ 待处理', d.pending_tickets],
    ['🚨 已升级', d.escalated_tickets],
  ]
  cards.forEach(c => { html += `<div class="stat-card"><div class="stat-num">${c[1]}</div><div>${c[0]}</div></div>` })
  $('#stats').innerHTML = html

  // 状态分布
  const counts = d.ticket_by_status || {}
  const labels = { created: '已创建', processing: '处理中', pending_review: '待审核', resolved: '已解决', closed: '已关闭', escalated: '已升级' }
  let chartHtml = ''
  for (const [st, cnt] of Object.entries(counts)) {
    chartHtml += `<span class="status-tag">${labels[st] || st}: ${cnt}</span> `
  }
  $('#ticket-chart').innerHTML = chartHtml || '<span>暂无工单</span>'

  // 企业列表
  let rows = ''
  d.enterprises.forEach(e => { rows += `<tr><td>${e.id}</td><td>${e.name}</td></tr>` })
  $('#ent-summary tbody').innerHTML = rows

  // 企业下拉
  loadEnterpriseOptions()
}

// ── 工单 ──
async function loadTickets() {
  const ent = $('#filter-enterprise').value
  const st = $('#filter-status').value
  const url = '/api/admin/tickets?' + new URLSearchParams({ enterprise_id: ent, status: st }).toString()
  const resp = await fetch(url, { headers: authHeaders() })
  const d = await resp.json()
  const statusLabels = { created: '已创建', processing: '处理中', pending_review: '待审核', resolved: '已解决', closed: '已关闭', escalated: '🚨已升级' }
  const priorityLabels = { low: '普通', medium: '中等', high: '高', urgent: '🔥紧急' }
  let rows = ''
  d.tickets.forEach(t => {
    rows += `<tr>
      <td><code>${t.ticket_id}</code></td>
      <td>${t.enterprise_id || ''}</td>
      <td>${t.type}</td>
      <td>${priorityLabels[t.priority] || t.priority}</td>
      <td>${statusLabels[t.status] || t.status}</td>
      <td>${(t.summary || '').slice(0, 30)}</td>
      <td>
        <button onclick="viewTicket('${t.ticket_id}')">查看</button>
        <button onclick="quickStatus('${t.ticket_id}','processing')">处理</button>
        <button onclick="quickStatus('${t.ticket_id}','resolved')">解决</button>
      </td>
    </tr>`
  })
  $('#tickets-table tbody').innerHTML = rows
  loadEnterpriseOptions()
}

async function viewTicket(tid) {
  const resp = await fetch('/api/admin/tickets/' + tid, { headers: authHeaders() })
  const d = await resp.json()
  const t = d.ticket
  const panel = $('#ticket-detail')
  panel.style.display = 'block'
  panel.innerHTML = `
    <h3>工单: ${t.ticket_id}</h3>
    <p><b>企业:</b> ${t.enterprise_id} | <b>类型:</b> ${t.type} | <b>优先级:</b> ${t.priority} | <b>状态:</b> ${t.status}</p>
    <p><b>摘要:</b> ${t.summary}</p>
    <p><b>详情:</b> ${t.details}</p>
    <p><b>创建:</b> ${t.created_at} | <b>更新:</b> ${t.updated_at}</p>
    <div style="margin-top:8px">
      <button onclick="quickStatus('${t.ticket_id}','processing')">标记处理中</button>
      <button onclick="quickStatus('${t.ticket_id}','pending_review')">待审核</button>
      <button onclick="quickStatus('${t.ticket_id}','resolved')">已解决</button>
      <button onclick="quickStatus('${t.ticket_id}','closed')">关闭</button>
    </div>
    <button onclick="$('#ticket-detail').style.display='none'" style="margin-top:8px">关闭</button>
  `
}

async function quickStatus(tid, status) {
  await fetch('/api/admin/tickets/' + tid + '/status', {
    method: 'PATCH', headers: authHeaders(),
    body: JSON.stringify({ status }),
  })
  showMsg('工单 ' + tid + ' → ' + status)
  loadTickets()
}

// ── 用户 ──
async function loadUsers() {
  const ent = $('#user-filter-ent').value
  const url = '/api/admin/users?' + new URLSearchParams(ent ? { enterprise_id: ent } : {}).toString()
  const resp = await fetch(url, { headers: authHeaders() })
  const d = await resp.json()
  let rows = ''
  d.users.forEach(u => {
    rows += `<tr>
      <td><code>${u.user_id.slice(-12)}</code></td><td>${u.enterprise_id}</td>
      <td>${u.username}</td><td>${u.display_name}</td>
      <td>${u.role === 'admin' ? '⭐管理员' : '用户'}</td>
      <td>
        <button onclick="showEditUser('${u.user_id}','${u.display_name}','${u.role}')">编辑</button>
        <button onclick="deleteUser('${u.user_id}')">删除</button>
      </td>
    </tr>`
  })
  $('#users-table tbody').innerHTML = rows
  loadEnterpriseOptions()
}

async function showAddUser() {
  // 加载企业列表作为下拉选项
  const resp = await fetch('/api/admin/enterprises', { headers: authHeaders() })
  const d = await resp.json()
  const options = d.enterprises.map(e => `<option value="${e.enterprise_id}" ${e.enterprise_id===state.enterpriseId?'selected':''}>${e.name || e.enterprise_id}</option>`).join('')

  const panel = $('#user-form')
  panel.style.display = 'block'
  panel.innerHTML = `
    <h3>新增用户</h3>
    <select id="new-user-ent">${options}</select><br>
    <input id="new-user-name" placeholder="用户名"><br>
    <input id="new-user-pass" type="password" placeholder="密码"><br>
    <input id="new-user-display" placeholder="显示名"><br>
    <button onclick="createUser()">创建</button>
    <button onclick="$('#user-form').style.display='none'">取消</button>
  `
}

async function createUser() {
  const resp = await fetch('/api/admin/users', {
    method: 'POST', headers: authHeaders(),
    body: JSON.stringify({
      enterprise_id: $('#new-user-ent').value,
      username: $('#new-user-name').value,
      password: $('#new-user-pass').value,
      display_name: $('#new-user-display').value,
    }),
  })
  if (resp.ok) { showMsg('用户创建成功'); loadUsers(); $('#user-form').style.display = 'none' }
  else { const e = await resp.json(); showMsg(e.detail || '创建失败', false) }
}

function showEditUser(uid, dname, role) {
  const panel = $('#user-form')
  panel.style.display = 'block'
  panel.innerHTML = `
    <h3>编辑用户</h3>
    <input id="edit-user-id" type="hidden" value="${uid}">
    <input id="edit-display" placeholder="显示名" value="${dname}"><br>
    <select id="edit-role"><option value="member" ${role==='member'?'selected':''}>用户</option><option value="admin" ${role==='admin'?'selected':''}>管理员</option></select><br>
    <input id="edit-pass" type="password" placeholder="新密码（留空不修改）"><br>
    <button onclick="updateUser()">保存</button>
    <button onclick="$('#user-form').style.display='none'">取消</button>
  `
}

async function updateUser() {
  const body = { display_name: $('#edit-display').value, role: $('#edit-role').value }
  const pass = $('#edit-pass').value
  if (pass) body.password = pass
  await fetch('/api/admin/users/' + $('#edit-user-id').value, {
    method: 'PUT', headers: authHeaders(), body: JSON.stringify(body),
  })
  showMsg('保存成功'); loadUsers(); $('#user-form').style.display = 'none'
}

async function deleteUser(uid) {
  if (!confirm('确认删除该用户？')) return
  await fetch('/api/admin/users/' + uid, { method: 'DELETE', headers: authHeaders() })
  showMsg('已删除'); loadUsers()
}

// ── 企业 ──
async function loadEnterprises() {
  const resp = await fetch('/api/admin/enterprises', { headers: authHeaders() })
  const d = await resp.json()
  let rows = ''
  d.enterprises.forEach(e => {
    rows += `<tr><td>${e.enterprise_id}</td><td id="ent-name-${e.enterprise_id}">${e.name}</td><td>${e.created_at.slice(0,10)}</td>
      <td>
        <button onclick="showEditEnterprise('${e.enterprise_id}','${e.name.replace(/'/g, \"\\'\")}')">编辑</button>
        <button onclick="deleteEnterprise('${e.enterprise_id}')">删除</button>
      </td></tr>`
  })
  $('#enterprises-table tbody').innerHTML = rows
}

function showAddEnterprise() {
  const panel = $('#ent-form')
  panel.style.display = 'block'
  panel.innerHTML = `
    <h3>新增企业</h3>
    <input id="new-ent-id" placeholder="企业ID"><br>
    <input id="new-ent-name" placeholder="企业名称"><br>
    <button onclick="createEnterprise()">创建</button>
    <button onclick="$('#ent-form').style.display='none'">取消</button>
  `
}

async function createEnterprise() {
  const resp = await fetch('/api/admin/enterprises', {
    method: 'POST', headers: authHeaders(),
    body: JSON.stringify({
      enterprise_id: $('#new-ent-id').value,
      name: $('#new-ent-name').value,
    }),
  })
  if (resp.ok) { showMsg('企业创建成功'); loadEnterprises(); $('#ent-form').style.display = 'none' }
  else { const e = await resp.json(); showMsg(e.detail || '创建失败', false) }
}

function showEditEnterprise(eid, name) {
  const panel = $('#ent-form')
  panel.style.display = 'block'
  panel.innerHTML = `
    <h3>编辑企业: ${eid}</h3>
    <input id="edit-ent-name" placeholder="企业名称" value="${name}"><br>
    <button onclick="updateEnterprise('${eid}')">保存</button>
    <button onclick="$('#ent-form').style.display='none'">取消</button>
  `
}

async function deleteEnterprise(eid) {
  if (!confirm('确认删除企业 ' + eid + '？将同时删除该企业所有用户。')) return
  await fetch('/api/admin/enterprises/' + eid, { method: 'DELETE', headers: authHeaders() })
  showMsg('已删除'); loadEnterprises()
}

async function updateEnterprise(eid) {
  const resp = await fetch('/api/admin/enterprises/' + eid, {
    method: 'PUT', headers: authHeaders(),
    body: JSON.stringify({ name: $('#edit-ent-name').value }),
  })
  if (resp.ok) {
    showMsg('保存成功'); loadEnterprises(); $('#ent-form').style.display = 'none'
  } else { const e = await resp.json(); showMsg(e.detail || '更新失败', false) }
}

// ── 工具 ──
async function loadEnterpriseOptions() {
  const resp = await fetch('/api/admin/enterprises', { headers: authHeaders() })
  const d = await resp.json()
  const opts = '<option value="">全部企业</option>' + d.enterprises.map(e => `<option value="${e.enterprise_id}">${e.name || e.enterprise_id}</option>`).join('')
  const sel1 = $('#filter-enterprise')
  const sel2 = $('#user-filter-ent')
  if (sel1) sel1.innerHTML = opts
  if (sel2) sel2.innerHTML = opts
}

// ── 初始化 ──
function init() {
  if (!state.token || state.role !== 'admin') {
    window.location.href = '/login'
    return
  }
  $('#admin-name').textContent = localStorage.getItem('cs_display_name') || '管理员'
  loadDashboard()
}
init()
