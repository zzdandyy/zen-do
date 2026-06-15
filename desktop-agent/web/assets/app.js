/* Zendo Web UI — Timeline + Summary */

const ICONS = {
  'desktop.git.commit': '&#x1F4DD;',
  'desktop.shell.command': '&#x2328;',
  'desktop.file.edit': '&#x1F4C4;',
  'desktop.system.lock': '&#x1F512;',
  'desktop.system.unlock': '&#x1F513;',
  'desktop.system.sleep': '&#x1F4A4;',
  'desktop.system.wake': '&#x26A1;',
  'desktop.browser.visit': '&#x1F310;',
  'mobile.voice': '&#x1F3A4;',
  'mobile.sensor.nfc': '&#x1F4F1;',
  'mobile.sensor.step': '&#x1F463;',
  'ai.parsed': '&#x1F9E0;',
  'ai.summary.daily': '&#x2728;',
};

const EVENT_LABELS = {
  'desktop.git.commit': 'Git 提交',
  'desktop.shell.command': '终端命令',
  'desktop.file.edit': '编辑文件',
  'desktop.system.lock': '锁屏',
  'desktop.system.unlock': '解锁',
  'desktop.system.sleep': '休眠',
  'desktop.system.wake': '唤醒',
  'desktop.browser.visit': '浏览网页',
  'mobile.voice': '语音记录',
  'mobile.sensor.nfc': 'NFC',
  'mobile.sensor.step': '步数',
  'ai.parsed': 'AI 解析',
  'ai.summary.daily': '日终总结',
};

// ─── State ──────────────────────────────────────

const state = {
  serverUrl: localStorage.getItem('zendo_server') || 'http://localhost:8765',
  events: [],
  currentDate: new Date().toISOString().slice(0, 10),
  view: 'timeline',
  loading: false,
  error: null,
  connected: false,
};

// ─── Bootstrap ──────────────────────────────────

async function init() {
  const params = new URLSearchParams(window.location.search);
  const server = params.get('server');
  if (server) {
    state.serverUrl = server;
    localStorage.setItem('zendo_server', server);
  } else {
    // Discover API URL from the agent
    try {
      const r = await fetch('/api/config');
      if (r.ok) {
        const cfg = await r.json();
        if (cfg.api_url) state.serverUrl = cfg.api_url;
      }
    } catch {}
  }

  document.getElementById('btnPrev').addEventListener('click', () => changeDate(-1));
  document.getElementById('btnNext').addEventListener('click', () => changeDate(1));
  document.getElementById('btnToday').addEventListener('click', () => {
    state.currentDate = new Date().toISOString().slice(0, 10);
    loadEvents();
  });
  document.getElementById('btnTimeline').addEventListener('click', () => switchView('timeline'));
  document.getElementById('btnSummary').addEventListener('click', () => switchView('summary'));

  updateDateTitle();
  checkServerHealth().then(() => loadEvents());
  setInterval(checkServerHealth, 30000);
}

// ─── Data ───────────────────────────────────────

async function checkServerHealth() {
  try {
    const r = await fetch(`${state.serverUrl}/ping`);
    if (r.ok) {
      state.connected = true;
      state.error = null;
    }
  } catch {
    state.connected = false;
  }
  updateStatus();
}

async function loadEvents() {
  state.loading = true;
  state.error = null;
  render();

  try {
    const date = state.currentDate;
    const r = await fetch(`${state.serverUrl}/events/default?limit=200`);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();

    // Filter by selected date
    state.events = (data.events || []).filter(e =>
      (e.timestamp || '').startsWith(date)
    );
    state.loading = false;
  } catch (e) {
    state.error = e.message;
    state.loading = false;
  }
  render();
  updateDateTitle();
}

async function loadSummary() {
  state.loading = true;
  state.error = null;
  render();

  try {
    const date = state.currentDate;
    const r = await fetch(`${state.serverUrl}/summary/default/${date}`, { method: 'POST', body: '{}' });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const data = await r.json();
    state.summaryData = data;
    state.loading = false;
  } catch (e) {
    state.error = e.message;
    state.loading = false;
  }
  render();
}

async function triggerSummary() {
  const date = state.currentDate;
  const r = await fetch(`${state.serverUrl}/summary/default/${date}`, { method: 'POST', body: '{}' });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

// ─── Navigation ─────────────────────────────────

function changeDate(delta) {
  const d = new Date(state.currentDate);
  d.setDate(d.getDate() + delta);
  state.currentDate = d.toISOString().slice(0, 10);
  loadEvents();
}

function switchView(view) {
  state.view = view;
  document.getElementById('btnTimeline').classList.toggle('active', view === 'timeline');
  document.getElementById('btnSummary').classList.toggle('active', view === 'summary');

  if (view === 'timeline') loadEvents();
  else loadSummary();
}

function updateDateTitle() {
  const d = new Date(state.currentDate);
  const today = new Date().toISOString().slice(0, 10);
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);
  const yesterday = new Date(Date.now() - 86400000).toISOString().slice(0, 10);

  let label;
  if (state.currentDate === today) label = '今天';
  else if (state.currentDate === yesterday) label = '昨天';
  else if (state.currentDate === tomorrow) label = '明天';
  else label = d.toLocaleDateString('zh-CN', { month: 'long', day: 'numeric' });

  document.getElementById('dateTitle').textContent =
    `${label} · ${d.toLocaleDateString('zh-CN', { weekday: 'short' })}`;

  const isToday = state.currentDate === today;
  document.getElementById('btnNext').disabled = isToday;
}

function updateStatus() {
  const dot = document.getElementById('statusDot');
  const text = document.getElementById('statusText');
  if (state.connected) {
    dot.className = 'status-dot';
    text.textContent = '已连接';
  } else {
    dot.className = 'status-dot offline';
    text.textContent = '未连接';
  }
}

// ─── Render ─────────────────────────────────────

function render() {
  if (state.view === 'timeline') renderTimeline();
  else renderSummary();
}

function renderTimeline() {
  const el = document.getElementById('content');
  const errorHtml = state.error
    ? `<div class="error-banner">&#x26A0; ${escapeHtml(state.error)}</div>`
    : '';

  if (state.loading) {
    el.innerHTML = errorHtml + `
      <div class="loading-skeleton">
        ${'<div class="skeleton-card"></div>'.repeat(6)}
      </div>`;
    return;
  }

  if (!state.events.length) {
    el.innerHTML = errorHtml + `
      <div class="empty-state">
        <div class="empty-icon">&#x1F311;</div>
        <h3>今天还没有记录</h3>
        <p>去写点代码，或打开手机<br>长按悬浮球说句话</p>
      </div>`;
    return;
  }

  // Group events by hour
  let currentHour = -1;
  let html = errorHtml + '<div class="count-bar">' +
    `<span>${state.events.length} 条事件</span>` +
    `<span>${state.serverUrl}</span>` +
    '</div><div class="timeline">';

  for (const ev of state.events) {
    const ts = ev.timestamp || '';
    const hour = ts.slice(11, 13);
    const minute = ts.slice(14, 16);
    const source = ev.source || '';
    const etype = ev.event_type || '';
    const raw = typeof ev.raw_data === 'string' ? JSON.parse(ev.raw_data || '{}') : (ev.raw_data || {});

    if (hour !== currentHour) {
      currentHour = hour;
      html += `<div class="event-time">${hour}:00</div>`;
    }

    const icon = ICONS[etype] || '&#x25CF;';
    const label = EVENT_LABELS[etype] || etype;
    const title = formatTitle(etype, raw);
    const meta = formatMeta(etype, raw);
    const dotClass = source === 'mobile' ? 'source-mobile' : source === 'server' ? 'source-ai' : 'source-desktop';

    html += `
      <div class="event-group">
        <div class="event-dot ${dotClass}"></div>
        <div class="event-card" title="${escapeHtml(JSON.stringify(raw, null, 2))}">
          <div class="event-header">
            <span class="event-icon">${icon}</span>
            <span class="event-title">${escapeHtml(title)}</span>
          </div>
          ${meta ? `<div class="event-meta">${meta}</div>` : ''}
        </div>
      </div>`;
  }

  html += '</div>';
  el.innerHTML = html;
}

function renderSummary() {
  const el = document.getElementById('content');
  const errorHtml = state.error
    ? `<div class="error-banner">&#x26A0; ${escapeHtml(state.error)}</div>`
    : '';

  if (state.loading) {
    el.innerHTML = errorHtml + `
      <div class="loading-skeleton">
        ${'<div class="skeleton-card"></div>'.repeat(4)}
      </div>`;
    return;
  }

  if (!state.summaryData || state.summaryData.error) {
    el.innerHTML = errorHtml + `
      <div class="empty-state">
        <div class="empty-icon">&#x2728;</div>
        <h3>还没有总结</h3>
        <p>每天 22:00 自动生成<br>或者现在手动生成</p>
        <button id="btnGenSummary" style="margin-top:16px;padding:10px 24px;background:var(--accent-purple);border:none;border-radius:var(--radius-sm);color:#fff;font-size:14px;cursor:pointer;font-family:inherit;">
          立即生成
        </button>
      </div>`;
    document.getElementById('btnGenSummary')?.addEventListener('click', async () => {
      await triggerSummary();
      await loadSummary();
    });
    return;
  }

  const s = state.summaryData;
  const summaryHtml = s.summary
    ? renderMarkdown(s.summary)
    : '<p>暂无内容</p>';

  el.innerHTML = errorHtml + `
    <div class="summary-container">
      <div style="font-size:12px;color:var(--text-muted);margin-bottom:16px;">
        AI 生成 · ${new Date(s.date || state.currentDate).toLocaleDateString('zh-CN')}
        · ${s.event_count || 0} 条事件
      </div>
      <div class="summary-content">${summaryHtml}</div>
    </div>`;
}

// ─── Helpers ────────────────────────────────────

function formatTitle(etype, raw) {
  switch (etype) {
    case 'desktop.git.commit':
      return raw.message || raw.branch || 'commit';
    case 'desktop.shell.command':
      return raw.cmd || 'command';
    case 'desktop.file.edit':
      return `编辑了 ${raw.count || raw.files?.length || 0} 个文件`;
    case 'desktop.system.lock': return '锁屏';
    case 'desktop.system.unlock': return '解锁';
    case 'desktop.system.sleep': return '休眠';
    case 'desktop.system.wake': return '唤醒';
    case 'mobile.voice':
      return (raw.transcript || '').slice(0, 80) + ((raw.transcript || '').length > 80 ? '...' : '');
    case 'mobile.sensor.nfc':
      return `触碰 NFC: ${raw.tag_id || '未知'}`;
    case 'mobile.sensor.step':
      return `步数: ${raw.steps || 0}`;
    case 'ai.parsed': {
      const data = raw.data || raw;
      if (raw.result_type === 'todo') return `TODO: ${data.title || ''}`;
      if (raw.result_type === 'consumption') return `${data.item || ''}${data.amount ? ` ¥${data.amount}` : ''}`;
      if (raw.result_type === 'command') return `执行: ${data.action || ''}`;
      if (raw.result_type === 'note') return (data.content || '').slice(0, 80);
      return 'AI 解析';
    }
    case 'ai.summary.daily':
      return '日终总结';
    default:
      return etype;
  }
}

function formatMeta(etype, raw) {
  let badges = '';

  switch (etype) {
    case 'desktop.git.commit':
      return `<span>${raw.branch || ''}</span>`;
    case 'desktop.shell.command':
      return `<span>${raw.cwd || ''}</span>`;
    case 'mobile.voice':
      badges += '<span class="event-badge badge-voice">语音</span>';
      break;
    case 'ai.parsed': {
      const t = raw.result_type || '';
      if (t === 'consumption') badges += '<span class="event-badge badge-command">消费</span>';
      else if (t === 'todo') badges += '<span class="event-badge badge-ai">任务</span>';
      else if (t === 'note') badges += '<span class="event-badge badge-ai">笔记</span>';
      else if (t === 'command') badges += '<span class="event-badge badge-command">命令</span>';
      break;
    }
    case 'ai.summary.daily':
      badges += '<span class="event-badge badge-ai">AI</span>';
      break;
  }

  return badges;
}

function renderMarkdown(md) {
  let html = md
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');

  // Headers
  html = html.replace(/^#### (.+)$/gm, '<h4>$1</h4>');
  html = html.replace(/^### (.+)$/gm, '<h3 style="font-size:15px;font-weight:600;color:var(--text-primary);margin:20px 0 10px;display:flex;align-items:center;gap:6px;">$1</h3>');
  html = html.replace(/^## (.+)$/gm, '<h2>$1</h2>');
  html = html.replace(/^# (.+)$/gm, '<h2>$1</h2>');

  // Bold
  html = html.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');

  // Lists
  html = html.replace(/^- (.+)$/gm, '<li>$1</li>');
  html = html.replace(/(<li>.*<\/li>\n?)+/g, '<ul style="list-style:none;padding:0;">$&</ul>');

  // Paragraphs
  html = html.replace(/\n\n/g, '</p><p>');
  html = '<p>' + html + '</p>';

  // Wrap sections in cards
  html = html.replace(/<h3(.+?)<\/h3>\s*<p>(.+?)<\/p>/g,
    '<h3$1</h3><div class="summary-card"><p>$2</p></div>');
  html = html.replace(/<h3(.+?)<\/h3>\s*<ul>/g,
    '<h3$1</h3><div class="summary-card"><ul>');
  html = html.replace(/<\/ul>\s*(?=<h3|$)/g, '</ul></div>');

  return html;
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

// ─── Start ──────────────────────────────────────

init();
