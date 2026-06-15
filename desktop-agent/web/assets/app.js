// Zendo Web UI — Three-column Dashboard
(function () {
  'use strict';

  const ICONS = {
    'android.device.battery':'🔋','android.device.screen_on':'📱','android.device.screen_off':'🌙',
    'android.device.unlock':'🔓','android.device.boot':'⚡','android.device.power_connected':'🔌',
    'android.device.brightness':'☀️','android.device.dnd_changed':'🔕','android.network.wifi_connected':'📶',
    'android.network.wifi_disconnected':'📶','android.network.bluetooth_connected':'🎧',
    'android.sensor.steps':'👟','android.sensor.activity':'🏃','android.sensor.ambient':'🌡️',
    'android.location.position':'📍','android.bluetooth.scan':'📡','android.usage.foreground':'📲',
    'android.notification.posted':'💬','android.telephony.call':'📞','android.telephony.sms':'💬',
    'android.media.playback':'🎵','android.media.screenshot':'📸','android.media.camera_photo':'📷',
    'android.clipboard.copy':'📋','mobile.voice':'🎤',
    'desktop.file.edit':'📝','desktop.app.foreground':'💻','desktop.git.commit':'📌',
    'desktop.shell.command':'▸','desktop.clipboard.copy':'📋','desktop.system.lock':'🔒',
    'desktop.system.unlock':'🔓','desktop.system.stats':'📊','desktop.browser.visit':'🌐',
    'desktop.browser.idle':'💤','desktop.media.playback':'🎵',
    'desktop.network.wifi_connected':'📶','desktop.network.wifi_disconnected':'📶',
    'desktop.bluetooth.devices':'🎧','desktop.usb.devices':'🔌',
    'ai.parsed':'🧠','ai.summary.daily':'✨','ai.summary.interval':'✨',
    'ai.summary.weekly':'📊','ai.summary.monthly':'📈','ai.insight':'💡',
  };

  const EVENT_LABELS = {
    'android.device.battery':'电量','android.device.screen_on':'亮屏','android.device.screen_off':'息屏',
    'android.device.unlock':'解锁','android.network.wifi_connected':'WiFi','android.sensor.steps':'步数',
    'android.usage.foreground':'前台','android.notification.posted':'通知','android.media.playback':'播放',
    'android.media.screenshot':'截图','android.media.camera_photo':'拍照','android.location.position':'位置',
    'desktop.file.edit':'编辑','desktop.app.foreground':'窗口','desktop.git.commit':'提交',
    'desktop.shell.command':'终端','desktop.system.lock':'锁屏','desktop.system.unlock':'解锁',
    'desktop.browser.visit':'浏览','desktop.media.playback':'音乐','mobile.voice':'语音',
    'ai.parsed':'AI','ai.summary.daily':'日终','ai.summary.interval':'快照','ai.insight':'洞察',
  };

  const state = {
    serverUrl: localStorage.getItem('zendo_server') || window.ZENDO_API_URL || 'http://localhost:8765',
    events: [], currentDate: new Date().toISOString().slice(0,10),
    loading: false, error: null, connected: false,
    statsData: null, summaryText: '',
  };

  const D = id => document.getElementById(id);

  // ─── Init ────────────────────────────────────

  async function init() {
    const params = new URLSearchParams(location.search);
    if (params.get('server')) {
      state.serverUrl = params.get('server');
      localStorage.setItem('zendo_server', state.serverUrl);
    }
    try {
      const r = await fetch('/api/config');
      if (r.ok) {
        const c = await r.json();
        if (c.api_url) state.serverUrl = c.api_url;
      }
    } catch (_) {}

    D('btnPrev').onclick = () => changeDate(-1);
    D('btnNext').onclick = () => changeDate(1);
    D('dateTitle').onclick = () => {
      state.currentDate = new Date().toISOString().slice(0,10);
      refresh();
    };
    D('btnGenSummary').onclick = genSummary;

    updateDateLabel();
    await checkHealth();
    await refresh();
    setInterval(checkHealth, 30000);
  }

  async function api(path, opts) {
    const r = await fetch(`${state.serverUrl}${path}`, opts || {});
    if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
    return r.json();
  }

  async function checkHealth() {
    try {
      const d = await api('/ping');
      state.connected = d.status === 'ok';
      state.error = null;
    } catch (e) {
      state.connected = false;
      state.error = '无法连接';
    }
    const dot = D('statusDot');
    const txt = D('statusText');
    if (state.connected) {
      dot.classList.remove('offline');
      txt.textContent = '已连接';
    } else {
      dot.classList.add('offline');
      txt.textContent = '未连接';
    }
  }

  // ─── Data Loading ────────────────────────────

  async function loadEvents() {
    const all = await api(`/events/default?limit=500`);
    state.events = (all.events || []).filter(e =>
      (e.timestamp || '').startsWith(state.currentDate)
    );
  }

  async function loadStats() {
    try {
      state.statsData = await api(
        `/stats/default?period=today&with_insights=true&date=${state.currentDate}`
      );
    } catch (_) {
      state.statsData = null;
    }
  }

  async function loadSummary() {
    // Find daily summary from events
    const dailyEvent = state.events.find(e => e.event_type === 'ai.summary.daily');
    if (dailyEvent) {
      try {
        const raw = typeof dailyEvent.raw_data === 'string'
          ? JSON.parse(dailyEvent.raw_data)
          : dailyEvent.raw_data;
        state.summaryText = (raw.summary || '').trim();
      } catch (_) {
        state.summaryText = '';
      }
    } else {
      state.summaryText = '';
    }
  }

  async function refresh() {
    state.loading = true;
    state.error = null;
    updateDateLabel();

    try {
      await Promise.all([loadEvents(), loadStats()]);
    } catch (e) {
      state.error = e.message;
    }

    await loadSummary();
    state.loading = false;
    render();
  }

  function changeDate(delta) {
    const d = new Date(state.currentDate + 'T12:00:00');
    d.setDate(d.getDate() + delta);
    state.currentDate = d.toISOString().slice(0, 10);
    refresh();
  }

  function updateDateLabel() {
    const today = new Date().toISOString().slice(0, 10);
    const d = new Date(state.currentDate + 'T12:00:00');
    const days = Math.round(
      (d - new Date(today + 'T12:00:00')) / 86400000
    );
    const labels = { 0: '今天', '-1': '昨天', 1: '明天' };
    D('dateTitle').textContent =
      labels[days] ||
      d.toLocaleDateString('zh-CN', {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
      });
    D('btnNext').style.visibility =
      state.currentDate >= today ? 'hidden' : 'visible';
  }

  async function genSummary() {
    D('btnGenSummary').textContent = '生成中…';
    D('btnGenSummary').disabled = true;
    try {
      await api(`/summary/default/${state.currentDate}`, { method: 'POST' });
      await loadEvents();
      await loadSummary();
      render();
    } catch (e) {
      state.error = '生成失败: ' + e.message;
    }
    D('btnGenSummary').textContent = '生成总结';
    D('btnGenSummary').disabled = false;
  }

  // ─── Render ──────────────────────────────────

  function render() {
    renderSummary();
    renderTimeline();
    renderStats();
  }

  // ─── Render: AI Summary (left column) ────────

  function renderSummary() {
    const el = D('summaryContent');
    const actions = D('summaryActions');

    if (state.loading) {
      el.innerHTML = skel(3);
      actions.style.display = 'none';
      return;
    }

    if (state.summaryText) {
      el.innerHTML =
        '<div class="summary-body">' + md(state.summaryText) + '</div>';
      actions.style.display = 'none';
    } else {
      const today = new Date().toISOString().slice(0, 10);
      if (state.currentDate === today) {
        el.innerHTML =
          '<div class="empty-hint"><div class="empty-icon">✨</div>今天的总结尚未生成<br>将在凌晨自动生成，或点击下方按钮</div>';
      } else {
        el.innerHTML =
          '<div class="empty-hint"><div class="empty-icon">✨</div>暂无总结<br><button onclick="window._gen()" style="margin-top:8px;padding:6px 16px;border:1px solid var(--border-subtle);border-radius:6px;background:var(--bg-card);cursor:pointer;font-family:inherit;color:var(--text-secondary);">点击生成</button></div>';
      }
      actions.style.display = 'block';
    }
  }

  window._gen = genSummary;

  // ─── Render: Activity Timeline (center column) ──

  function renderTimeline() {
    const el = D('timelineContent');
    const countEl = D('eventCount');

    if (state.loading) {
      el.innerHTML = skel(5);
      countEl.textContent = '';
      return;
    }

    // Separate interval summaries from regular events
    const intervals = [];
    const regular = [];
    for (const e of state.events) {
      if (e.event_type === 'ai.summary.interval') {
        intervals.push(e);
      } else if (
        e.event_type !== 'ai.summary.daily' &&
        e.event_type !== 'ai.summary.weekly' &&
        e.event_type !== 'ai.summary.monthly'
      ) {
        regular.push(e);
      }
    }

    // Build interval lookup by UTC+8 hour
    const intervalByHour = {};
    for (const s of intervals) {
      try {
        const raw =
          typeof s.raw_data === 'string'
            ? JSON.parse(s.raw_data)
            : s.raw_data || {};
        const ws = raw.window_start;
        if (ws) {
          const h = utcToBeijingHour(ws);
          if (h != null) intervalByHour[h] = raw;
        }
      } catch (_) {}
    }

    // Group regular events by UTC+8 hour
    const groups = {};
    for (const e of regular) {
      const h = utcToBeijingHour(e.timestamp);
      if (!groups[h]) groups[h] = [];
      groups[h].push(e);
    }

    const hours = Object.keys(groups).sort();
    countEl.textContent = regular.length + ' 事件';

    if (!hours.length) {
      el.innerHTML =
        '<div class="empty-hint"><div class="empty-icon">🌙</div>今天还没有记录</div>';
      return;
    }

    let html = '';
    for (const h of hours) {
      const hourEvents = groups[h];
      const summary = intervalByHour[h];

      html += `<div class="activity-hour">${h}:00</div>`;

      if (summary && summary.summary) {
        // Has interval summary → show summary card with expandable raw events
        html += `<div class="activity-block" data-hour="${h}">
  <div class="activity-summary-card" onclick="window._toggleBlock(this)" title="点击查看原始事件">
    <div class="summary-text">${esc(summary.summary)}</div>
    <div class="expand-hint"><span class="arrow">▸</span> 查看 ${hourEvents.length} 条原始事件</div>
  </div>
  <div class="raw-events" style="display:none">`;
        html += renderRawEvents(hourEvents);
        html += `</div></div>`;
      } else {
        // No summary → show raw events directly
        html +=
          `<div class="event-list-card">` +
          renderRawEvents(hourEvents) +
          `</div>`;
      }
    }

    el.innerHTML = html;
  }

  function renderRawEvents(events) {
    // Merge consecutive notifications from same app
    const merged = [];
    let pending = null;
    for (const e of events) {
      const raw =
        typeof e.raw_data === 'string'
          ? JSON.parse(e.raw_data || '{}')
          : e.raw_data || {};
      if (e.event_type === 'android.notification.posted') {
        const app = raw.app_name || raw.package_name || '';
        if (pending && pending.appKey === app + '|' + e.source) {
          pending.count++;
          if (!pending.sample && (raw.title || raw.text)) {
            pending.sample = (raw.title || raw.text || '').slice(0, 40);
          }
          continue;
        }
        pending = {
          e,
          raw,
          appKey: app + '|' + e.source,
          count: 1,
          sample: (raw.title || raw.text || '').slice(0, 40),
        };
        merged.push(pending);
      } else {
        pending = null;
        merged.push({ e, raw, count: 1 });
      }
    }

    return merged
      .map(item => {
        const e = item.e;
        const raw = item.raw;
        const time = utcToBeijingTime(e.timestamp);
        if (item.count > 1 && item.appKey) {
          const appLabel = raw.app_name || raw.package_name || '';
          return `<div class="raw-event" title="${esc(JSON.stringify(raw))}">
            <span class="re-icon">💬</span>
            <span class="re-title">${item.count} 条通知 · ${esc(appLabel)}</span>
            <span class="re-time">${time}</span>
          </div>`;
        }
        return `<div class="raw-event" title="${esc(JSON.stringify(raw))}">
          <span class="re-icon">${ICONS[e.event_type] || '•'}</span>
          <span class="re-title">${esc(fmtTitle(e, raw))}</span>
          <span class="re-time">${time}</span>
        </div>`;
      })
      .join('');
  }

  // ─── Toggle raw events ───────────────────────

  window._toggleBlock = function (card) {
    const block = card.parentElement;
    const raw = block.querySelector('.raw-events');
    const isOpen = raw.style.display !== 'none';
    if (isOpen) {
      raw.style.display = 'none';
      card.classList.remove('expanded');
    } else {
      raw.style.display = 'block';
      card.classList.add('expanded');
    }
  };

  // ─── Render: Stats (right column) ────────────

  function renderStats() {
    const s = state.statsData?.stats;
    if (!s) {
      D('statsGrid').innerHTML =
        '<div class="empty-hint" style="padding:20px">暂无统计数据</div>';
      D('insightsList').innerHTML = '';
      D('notificationSources').innerHTML = '';
      return;
    }

    // Stats grid
    const items = [
      ['👟', '步数', fmtN(s.steps), '步'],
      ['💻', '编码', fmtM(s.coding_minutes), ''],
      ['💰', '消费', '¥' + (s.total_spent || 0).toFixed(0), ''],
      ['📱', '屏幕', fmtM(s.screen_minutes), ''],
      ['🔔', '通知', s.notification_count, '条'],
      ['🛌', '睡眠', s.sleep_hours > 0 ? s.sleep_hours + 'h' : '—', ''],
    ];
    D('statsGrid').innerHTML =
      '<div class="stats-grid">' +
      items
        .map(
          i => `
      <div class="stat-card">
        <div class="stat-icon">${i[0]}</div>
        <div class="stat-value">${i[2]}<span class="stat-unit">${i[3]}</span></div>
        <div class="stat-label">${i[1]}</div>
      </div>`
        )
        .join('') +
      '</div>';

    // Notification sources
    const nba = s.notification_by_app || [];
    if (nba.length > 0) {
      const top5 = nba.slice(0, 5);
      D('notificationSources').innerHTML =
        '<div class="section-divider"></div>' +
        '<div class="section-label">📱 通知来源</div>' +
        '<div class="notif-sources">' +
        top5
          .map(
            n => `
          <div class="notif-source">
            <span class="app-name">${esc(n.app)}</span>
            <span class="app-count">${n.count} 条</span>
          </div>`
          )
          .join('') +
        '</div>';
    } else {
      D('notificationSources').innerHTML = '';
    }

    // Insights
    const ins = state.statsData?.insights || [];
    if (ins.length) {
      const lvlI = { warning: '⚠️', praise: '🎉', info: 'ℹ️', anomaly: '🚨' };
      D('insightsList').innerHTML = ins
        .map(
          i => `
        <div class="insight-card ${i.level || 'info'}">
          <div class="insight-header">
            <span class="insight-level-icon">${lvlI[i.level] || '💡'}</span>
            <span class="insight-title">${esc(i.title)}</span>
          </div>
          <div class="insight-detail">${esc(i.detail)}</div>
          ${i.suggestion ? `<div class="insight-suggestion">${esc(i.suggestion)}</div>` : ''}
        </div>`
        )
        .join('');
    } else {
      D('insightsList').innerHTML =
        '<div class="empty-hint" style="padding:10px;font-size:12px">暂无洞察</div>';
    }
  }

  // ─── Formatting ──────────────────────────────

  function fmtTitle(e, raw) {
    const t = e.event_type;
    if (t === 'desktop.git.commit')
      return raw.message?.slice(0, 80) || 'commit';
    if (t === 'desktop.shell.command')
      return '> ' + (raw.cmd?.slice(0, 80) || '');
    if (t === 'desktop.file.edit')
      return '编辑了 ' + (raw.count || raw.files?.length || 0) + ' 个文件';
    if (t === 'desktop.app.foreground')
      return (
        (raw.app_name || '') +
        (raw.window_title ? ' — ' + raw.window_title.slice(0, 40) : '')
      );
    if (t === 'desktop.browser.visit')
      return (raw.title || raw.url || '').slice(0, 60);
    if (t === 'desktop.system.stats')
      return 'CPU ' + (raw.cpu_percent || '?') + '% 内存 ' + (raw.memory_percent || '?') + '%';
    if (t === 'desktop.network.wifi_connected')
      return 'WiFi: ' + (raw.ssid || '');
    if (t === 'desktop.network.wifi_disconnected') return 'WiFi 断开';
    if (t === 'desktop.bluetooth.devices')
      return (raw.device_count || 0) + ' 个蓝牙设备';
    if (t === 'desktop.usb.devices')
      return (raw.device_count || 0) + ' 个USB设备';
    if (t === 'desktop.media.playback')
      return (raw.source || '') + ': ' + (raw.title || '') + ' — ' + (raw.artist || '');
    if (t === 'desktop.system.lock') return '锁屏';
    if (t === 'desktop.system.unlock') return '解锁';
    if (t === 'desktop.clipboard.copy')
      return '复制了 ' + (raw.length || 0) + ' 字';
    if (t === 'desktop.browser.idle')
      return (
        '浏览器 ' +
        ({ active: '活跃', idle: '空闲', locked: '锁屏' }[raw.state] ||
          raw.state)
      );
    if (t === 'android.usage.foreground')
      return raw.app_name || raw.package_name || '';
    if (t === 'android.notification.posted')
      return (
        (raw.app_name || raw.package_name || '') +
        ': ' +
        (raw.title || raw.text || '').slice(0, 50)
      );
    if (t === 'android.telephony.call')
      return (raw.type || '') + ' ' + (raw.contact_name || raw.number || '');
    if (t === 'android.telephony.sms')
      return 'SMS ' + (raw.address || '') + ': ' + (raw.body || '').slice(0, 40);
    if (t === 'android.media.playback') return raw.title || '';
    if (t === 'android.media.screenshot')
      return '截图 ' + (raw.file_name || '');
    if (t === 'android.media.camera_photo')
      return '拍照 ' + (raw.file_name || '');
    if (t === 'android.sensor.steps')
      return (raw.cumulative_steps || 0) + ' 步';
    if (t === 'android.sensor.ambient') {
      const p = [];
      if (raw.light_lux != null) p.push(raw.light_lux + 'lux');
      if (raw.pressure_hpa != null) p.push(raw.pressure_hpa + 'hPa');
      return p.join(', ') || '环境';
    }
    if (t === 'android.location.position') {
      if (raw.lat)
        return (
          '(' +
          raw.lat.toFixed(2) +
          ', ' +
          raw.lng.toFixed(2) +
          ') ' +
          (raw.is_moving ? '移动' : '静止')
        );
      return '位置更新';
    }
    if (t === 'android.bluetooth.scan')
      return '附近 ' + (raw.device_count || 0) + ' 个蓝牙';
    if (t === 'android.device.battery') {
      const l =
        raw.level > 1 ? raw.level : Math.round((raw.level || 0) * 100);
      return l + '% ' + (raw.charging ? '充电' : '放电');
    }
    if (t === 'android.device.dnd_changed')
      return '勿扰: ' + (raw.mode || '');
    if (t === 'mobile.voice') return (raw.transcript || '').slice(0, 80);
    if (t === 'ai.parsed') {
      const d = raw.data || {};
      if (raw.result_type === 'consumption')
        return (d.item || '') + ' ¥' + (d.amount || 0);
      if (raw.result_type === 'todo') return d.title || '';
      if (raw.result_type === 'note') return (d.content || '').slice(0, 60);
      return 'AI 解析';
    }
    if (t === 'ai.insight')
      return (raw.insights?.length || 0) + ' 条洞察';
    if (t === 'ai.summary.daily') return '每日总结';
    if (t === 'ai.summary.interval') return '时段总结';
    if (t === 'ai.summary.weekly')
      return '周报 (' + (raw.week || '') + ')';
    if (t === 'ai.summary.monthly')
      return '月报 (' + (raw.month || '') + ')';
    return EVENT_LABELS[t] || t;
  }

  // ─── Time Helpers ────────────────────────────

  function utcToBeijingHour(ts) {
    if (!ts) return '—';
    try {
      const d = new Date(ts);
      if (isNaN(d)) return '—';
      return String((d.getUTCHours() + 8) % 24).padStart(2, '0');
    } catch (_) {
      return '—';
    }
  }

  function utcToBeijingTime(ts) {
    if (!ts) return '';
    try {
      const d = new Date(ts);
      if (isNaN(d)) return '';
      const h = String((d.getUTCHours() + 8) % 24).padStart(2, '0');
      const m = String(d.getUTCMinutes()).padStart(2, '0');
      return h + ':' + m;
    } catch (_) {
      return '';
    }
  }

  // ─── Markdown ────────────────────────────────

  function md(m) {
    let h = esc(m);
    // Headers
    h = h.replace(/^#### (.+)$/gm, '<h4>$1</h4>');
    h = h.replace(/^### (.+)$/gm, '<h3>$1</h3>');
    h = h.replace(/^## (.+)$/gm, '<h2>$1</h2>');
    h = h.replace(/^# (.+)$/gm, '<h1>$1</h1>');
    // Bold
    h = h.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>');
    // List items
    h = h.replace(/^- (.+)$/gm, '<li>$1</li>');
    h = h.replace(/(<li>.*<\/li>\n?)+/g, '<ul>$&</ul>');
    // Paragraphs
    h = h.replace(/\n\n/g, '</p><p>');
    h = '<p>' + h + '</p>';
    // Clean empty
    h = h.replace(/<p>\s*<\/p>/g, '');
    return h;
  }

  function esc(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function fmtN(n) {
    if (n == null) return '—';
    if (n >= 1000) return (n / 1000).toFixed(1) + 'k';
    return String(Math.round(n));
  }

  function fmtM(m) {
    if (!m || m <= 0) return '—';
    if (m >= 60) return (m / 60).toFixed(1) + 'h';
    return Math.round(m) + 'm';
  }

  function skel(n) {
    return (
      '<div style="padding-top:4px">' +
      Array(n)
        .fill('<div class="skeleton"></div>')
        .join('') +
      '</div>'
    );
  }

  init();
})();
