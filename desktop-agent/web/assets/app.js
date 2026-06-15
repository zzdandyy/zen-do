// Zendo Web UI — Three-column Dashboard v3
(function () {
  'use strict';

  // Lucide icon names by event type
  const ICONS = {
    'android.device.battery':'battery-charging','android.device.screen_on':'sun','android.device.screen_off':'moon',
    'android.device.unlock':'lock-open','android.device.boot':'power','android.device.power_connected':'plug',
    'android.device.brightness':'sun-dim','android.device.dnd_changed':'bell-off','android.network.wifi_connected':'wifi',
    'android.network.wifi_disconnected':'wifi-off','android.network.bluetooth_connected':'bluetooth',
    'android.sensor.steps':'footprints','android.sensor.activity':'activity','android.sensor.ambient':'thermometer',
    'android.location.position':'map-pin','android.bluetooth.scan':'radio','android.usage.foreground':'app-window',
    'android.notification.posted':'message-circle','android.telephony.call':'phone','android.telephony.sms':'message-square',
    'android.media.playback':'music','android.media.screenshot':'camera','android.media.camera_photo':'image',
    'android.clipboard.copy':'clipboard','mobile.voice':'mic',
    'desktop.file.edit':'file-edit','desktop.app.foreground':'monitor','desktop.git.commit':'git-commit',
    'desktop.shell.command':'terminal','desktop.clipboard.copy':'clipboard','desktop.system.lock':'lock',
    'desktop.system.unlock':'lock-open','desktop.system.stats':'cpu','desktop.browser.visit':'globe',
    'desktop.browser.idle':'coffee','desktop.media.playback':'music',
    'desktop.network.wifi_connected':'wifi','desktop.network.wifi_disconnected':'wifi-off',
    'desktop.bluetooth.devices':'bluetooth','desktop.usb.devices':'usb',
    'ai.parsed':'sparkles','ai.summary.daily':'sparkles','ai.summary.interval':'sparkles',
    'ai.summary.weekly':'bar-chart-2','ai.summary.monthly':'trending-up','ai.insight':'lightbulb',
  };
  const CARD_ICONS = {
    'steps':'footprints','coding_minutes':'code-2','total_spent':'shopping-cart',
    'screen_minutes':'smartphone','notification_count':'bell','sleep_hours':'moon',
  };
  function iconEl(name, cls) { return '<i data-lucide="' + name + '" class="' + (cls || '') + '"></i>'; }

  const state = {
    serverUrl: localStorage.getItem('zendo_server') || window.ZENDO_API_URL || 'http://localhost:8765',
    currentDate: new Date().toISOString().slice(0,10), loading: false, error: null, connected: false,
    intervals: [], summaryText: '', overviewData: null, insights: [],
    summaryType: 'day', // day | week | month
  };

  const D = id => document.getElementById(id);

  async function init() {
    const params = new URLSearchParams(location.search);
    if (params.get('server')) { state.serverUrl = params.get('server'); localStorage.setItem('zendo_server', state.serverUrl); }
    try { const r = await fetch('/api/config'); if (r.ok) { const c = await r.json(); if (c.api_url) state.serverUrl = c.api_url; } } catch (_) {}
    D('btnPrev').onclick = () => changeDate(-1);
    D('btnNext').onclick = () => changeDate(1);
    D('dateTitle').onclick = () => { state.currentDate = new Date().toISOString().slice(0,10); refresh(); };
    D('btnGenSummary').onclick = genSummary;
    D('btnSummaryDay').onclick = () => switchSummary('day');
    D('btnSummaryWeek').onclick = () => switchSummary('week');
    D('btnSummaryMonth').onclick = () => switchSummary('month');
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
    try { const d = await api('/ping'); state.connected = d.status === 'ok'; state.error = null; }
    catch (e) { state.connected = false; state.error = '无法连接'; }
    const dot = D('statusDot'), txt = D('statusText');
    if (state.connected) { dot.classList.remove('offline'); txt.textContent = '已连接'; }
    else { dot.classList.add('offline'); txt.textContent = '未连接'; }
  }

  // ─── Data Loading ────────────────────────────

  async function loadIntervals() {
    // Fetch only interval summaries for the date
    const all = await api(`/events/default?type=ai.summary.interval&limit=50`);
    state.intervals = (all.events || []).filter(e => (e.timestamp || '').startsWith(state.currentDate));
  }

  async function loadOverview() {
    try { state.overviewData = await api(`/overview/default?date=${state.currentDate}`); }
    catch (_) { state.overviewData = null; }
  }

  async function loadInsights() {
    try {
      const data = await api(`/stats/default?period=today&with_insights=true&date=${state.currentDate}`);
      state.insights = data.insights || [];
    } catch (_) { state.insights = []; }
  }

  function switchSummary(type) {
    state.summaryType = type;
    ['btnSummaryDay','btnSummaryWeek','btnSummaryMonth'].forEach(id => D(id).classList.remove('active'));
    D('btnSummary' + type.charAt(0).toUpperCase() + type.slice(1)).classList.add('active');
    loadSummary();
  }

  async function loadSummary() {
    const typeMap = { day: 'ai.summary.daily', week: 'ai.summary.weekly', month: 'ai.summary.monthly' };
    const eventType = typeMap[state.summaryType];
    const allEvents = await api(`/events/default?type=${eventType}&limit=5`);
    const match = (allEvents.events || []).find(e => (e.timestamp || '').startsWith(state.currentDate));
    if (match) {
      try {
        const raw = typeof match.raw_data === 'string' ? JSON.parse(match.raw_data) : match.raw_data;
        state.summaryText = (raw.summary || '').trim();
      } catch (_) { state.summaryText = ''; }
    } else { state.summaryText = ''; }
  }

  async function refresh() {
    state.loading = true; state.error = null; updateDateLabel();
    try { await Promise.all([loadIntervals(), loadOverview(), loadInsights(), loadSummary()]); }
    catch (e) { state.error = e.message; }
    state.loading = false;
    render();
  }

  function changeDate(delta) {
    const d = new Date(state.currentDate + 'T12:00:00'); d.setDate(d.getDate() + delta);
    state.currentDate = d.toISOString().slice(0,10); refresh();
  }

  function updateDateLabel() {
    const today = new Date().toISOString().slice(0,10);
    const d = new Date(state.currentDate + 'T12:00:00');
    const days = Math.round((d - new Date(today+'T12:00:00')) / 86400000);
    D('dateTitle').textContent = ({0:'今天','-1':'昨天',1:'明天'})[days] || d.toLocaleDateString('zh-CN',{weekday:'short',month:'short',day:'numeric'});
    D('btnNext').style.visibility = state.currentDate >= today ? 'hidden' : 'visible';
  }

  async function genSummary() {
    D('btnGenSummary').textContent = '生成中…'; D('btnGenSummary').disabled = true;
    try { await api(`/summary/default/${state.currentDate}`, { method: 'POST' }); await refresh(); }
    catch (e) { state.error = '生成失败: ' + e.message; }
    D('btnGenSummary').textContent = '生成日终总结'; D('btnGenSummary').disabled = false;
  }
  window._gen = genSummary;

  // ─── Hour detail loading ─────────────────────

  async function loadHourDetail(hour, cardEl) {
    const block = cardEl.parentElement;
    const existing = block.querySelector('.raw-events');
    if (existing) { existing.remove(); cardEl.classList.remove('expanded'); return; }

    const loading = document.createElement('div');
    loading.className = 'load-more'; loading.textContent = '加载中…';
    block.appendChild(loading);

    try {
      const data = await api(`/events/default/hour?date=${state.currentDate}&hour=${parseInt(hour)}&limit=100`);
      const events = data.events || [];
      let html = '<div class="raw-events" style="max-height:400px;overflow-y:auto">';
      if (!events.length) {
        html += '<div class="empty-hint" style="padding:8px;font-size:12px">暂无事件</div>';
      } else {
        // Merge consecutive notifications
        const merged = []; let pending = null;
        for (const e of events) {
          const raw = typeof e.raw_data === 'string' ? JSON.parse(e.raw_data || '{}') : (e.raw_data || {});
          if (e.event_type === 'android.notification.posted') {
            const app = raw.app_name || raw.package_name || '';
            if (pending && pending.appKey === app + '|' + e.source) {
              pending.count++; continue;
            }
            pending = { e, raw, appKey: app + '|' + e.source, count: 1 };
            merged.push(pending);
          } else { pending = null; merged.push({ e, raw, count: 1 }); }
        }
        html += merged.map(item => {
          const e = item.e, raw = item.raw, time = utcToBeijingTime(e.timestamp);
          if (item.count > 1 && item.appKey) {
            return '<div class="raw-event">' + iconEl('messages-square', 're-icon') +
              '<span class="re-title">' + item.count + ' 条通知 · ' + esc(raw.app_name || raw.package_name || '') + '</span>' +
              '<span class="re-time">' + time + '</span></div>';
          }
          return '<div class="raw-event">' + iconEl(ICONS[e.event_type] || 'help-circle', 're-icon') +
            '<span class="re-title">' + esc(fmtTitle(e, raw)) + '</span>' +
            '<span class="re-time">' + time + '</span></div>';
        }).join('');
      }
      html += '</div>';
      loading.insertAdjacentHTML('beforebegin', html);
    } catch (_) {
      loading.textContent = '加载失败';
    }
    loading.remove();
    cardEl.classList.add('expanded');
    if (window.lucide) lucide.createIcons();
  }
  window._loadHour = loadHourDetail;

  // ─── Card click ──────────────────────────────

  window._cardClick = function(card) {
    const key = card.dataset.key;
    const detail = D('cardDetail');
    if (detail.dataset.activeKey === key) { detail.style.display = 'none'; detail.dataset.activeKey = ''; return; }
    const c = (state.overviewData?.cards || []).find(x => x.key === key);
    if (!c) return;
    detail.dataset.activeKey = key; detail.style.display = 'block';
    const iconName = CARD_ICONS[c.key] || c.icon || 'help-circle';
    detail.innerHTML =
      '<div class="card-detail-header">' + iconEl(iconName, '') + ' ' + c.label + ' 详情</div>' +
      '<div class="card-detail-value">' + c.value + '<span class="stat-unit">' + c.unit + '</span></div>' +
      (c.compare ? '<div class="card-detail-compare ' + (c.trend || '') + '">对比昨天：' + c.compare + '</div>' : '');
    if (window.lucide) lucide.createIcons();
  };

  // ─── Render ──────────────────────────────────

  function render() {
    renderSummary();
    renderTimeline();
    renderOverview();
    if (window.lucide) lucide.createIcons();
  }

  function renderSummary() {
    const el = D('summaryContent'), actions = D('summaryActions');
    if (state.loading) { el.innerHTML = Array(3).fill('<div class="skeleton"></div>').join(''); actions.style.display = 'none'; return; }
    const labels = { day: '每日总结', week: '周报', month: '月报' };
    const emptyLabels = { day: '暂无总结<br>将在凌晨自动生成', week: '暂无周报<br>将在周一自动生成', month: '暂无月报<br>将在月初自动生成' };
    if (state.summaryText) {
      el.innerHTML = '<div class="summary-body">' + md(state.summaryText) + '</div>';
      actions.style.display = 'none';
    } else {
      el.innerHTML = '<div class="empty-hint">' + iconEl('sparkles', 'empty-icon') + '<br>' + (emptyLabels[state.summaryType] || '暂无') + '</div>';
      // Only show manual trigger for daily
      actions.style.display = state.summaryType === 'day' ? 'block' : 'none';
    }
  }

  function renderTimeline() {
    const el = D('timelineContent'), countEl = D('eventCount');
    if (state.loading) { el.innerHTML = Array(5).fill('<div class="skeleton"></div>').join(''); countEl.textContent = ''; return; }

    // Group intervals by UTC+8 hour
    const groups = {};
    for (const s of state.intervals) {
      try {
        const raw = typeof s.raw_data === 'string' ? JSON.parse(s.raw_data) : (s.raw_data || {});
        const ws = raw.window_start; const summary = raw.summary;
        if (ws && summary) {
          const h = utcToBeijingHour(ws);
          if (!groups[h]) groups[h] = [];
          groups[h].push({ summary, count: raw.event_count || 0, ts: s.timestamp });
        }
      } catch (_) {}
    }

    const hours = Object.keys(groups).sort();
    countEl.textContent = hours.length + ' 快照';

    if (!hours.length) {
      el.innerHTML = '<div class="empty-hint">' + iconEl('moon', 'empty-icon') + '还没有记录</div>';
      return;
    }

    let html = '';
    for (const h of hours) {
      const items = groups[h];
      html += '<div class="activity-hour">' + h + ':00</div>';
      for (const item of items) {
        html += '<div class="activity-block" data-hour="' + h + '">' +
          '<div class="activity-summary-card" onclick="window._loadHour(\'' + h + '\',this)">' +
          '<div class="summary-text">' + esc(item.summary) + '</div>' +
          '<div class="expand-hint"><span class="arrow">▸</span> 查看详情</div>' +
          '</div></div>';
      }
    }
    el.innerHTML = html;
  }

  function renderOverview() {
    const ov = state.overviewData;
    // AI overview text
    if (ov?.text) {
      D('overviewText').innerHTML = '<p>' + esc(ov.text) + '</p>';
      D('overviewText').style.display = '';
    } else { D('overviewText').style.display = 'none'; }

    // Clickable stat cards
    if (ov?.cards?.length) {
      D('statsGrid').innerHTML = '<div class="stats-grid">' + ov.cards.map(c => {
        const trendClass = c.trend === 'up' ? 'up' : c.trend === 'down' ? 'down' : '';
        const iconName = CARD_ICONS[c.key] || c.icon || 'help-circle';
        return '<div class="stat-card clickable" data-key="' + c.key + '" onclick="window._cardClick(this)">' +
          iconEl(iconName, 'stat-icon') +
          '<div class="stat-value">' + c.value + '<span class="stat-unit">' + c.unit + '</span></div>' +
          '<div class="stat-label">' + c.label +
          (c.compare ? ' <span class="stat-compare ' + trendClass + '">' + c.compare + '</span>' : '') +
          '</div></div>';
      }).join('') + '</div>';
    } else { D('statsGrid').innerHTML = ''; }

    D('cardDetail').innerHTML = ''; D('cardDetail').style.display = 'none';

    // Insights
    if (state.insights.length) {
      const lvlI = { warning: 'alert-triangle', praise: 'trophy', info: 'info', anomaly: 'alert-circle' };
      D('insightsList').innerHTML = state.insights.map(i =>
        '<div class="insight-card ' + (i.level || 'info') + '">' +
        '<div class="insight-header">' + iconEl(lvlI[i.level] || 'lightbulb', 'insight-level-icon') +
        '<span class="insight-title">' + esc(i.title) + '</span></div>' +
        '<div class="insight-detail">' + esc(i.detail) + '</div>' +
        (i.suggestion ? '<div class="insight-suggestion">' + esc(i.suggestion) + '</div>' : '') + '</div>'
      ).join('');
    } else { D('insightsList').innerHTML = '<div class="empty-hint" style="padding:10px;font-size:13px">暂无洞察</div>'; }
  }

  // ─── Helpers ─────────────────────────────────

  function fmtTitle(e, raw) {
    const t = e.event_type;
    if (t === 'desktop.git.commit') return raw.message?.slice(0, 80) || 'commit';
    if (t === 'desktop.shell.command') return '> ' + (raw.cmd?.slice(0, 80) || '');
    if (t === 'desktop.file.edit') return '编辑了 ' + (raw.count || raw.files?.length || 0) + ' 个文件';
    if (t === 'desktop.app.foreground') return (raw.app_name || '') + (raw.window_title ? ' — ' + raw.window_title.slice(0, 40) : '');
    if (t === 'desktop.browser.visit') return (raw.title || raw.url || '').slice(0, 60);
    if (t === 'desktop.system.stats') return 'CPU ' + (raw.cpu_percent || '?') + '% 内存 ' + (raw.memory_percent || '?') + '%';
    if (t === 'desktop.network.wifi_connected') return 'WiFi: ' + (raw.ssid || '');
    if (t === 'desktop.network.wifi_disconnected') return 'WiFi 断开';
    if (t === 'desktop.bluetooth.devices') return (raw.device_count || 0) + ' 个蓝牙设备';
    if (t === 'desktop.usb.devices') return (raw.device_count || 0) + ' 个USB设备';
    if (t === 'desktop.media.playback') return (raw.source || '') + ': ' + (raw.title || '') + ' — ' + (raw.artist || '');
    if (t === 'desktop.system.lock') return '锁屏'; if (t === 'desktop.system.unlock') return '解锁';
    if (t === 'desktop.clipboard.copy') return '复制了 ' + (raw.length || 0) + ' 字';
    if (t === 'desktop.browser.idle') return '浏览器 ' + ({ active: '活跃', idle: '空闲', locked: '锁屏' }[raw.state] || raw.state);
    if (t === 'android.usage.foreground') return raw.app_name || raw.package_name || '';
    if (t === 'android.notification.posted') return (raw.app_name || raw.package_name || '') + ': ' + (raw.title || raw.text || '').slice(0, 50);
    if (t === 'android.telephony.call') return (raw.type || '') + ' ' + (raw.contact_name || raw.number || '');
    if (t === 'android.telephony.sms') return 'SMS ' + (raw.address || '') + ': ' + (raw.body || '').slice(0, 40);
    if (t === 'android.media.playback') return raw.title || '';
    if (t === 'android.media.screenshot') return '截图 ' + (raw.file_name || '');
    if (t === 'android.media.camera_photo') return '拍照 ' + (raw.file_name || '');
    if (t === 'android.sensor.steps') return (raw.cumulative_steps || 0) + ' 步';
    if (t === 'android.sensor.ambient') {
      const p = []; if (raw.light_lux != null) p.push(raw.light_lux + 'lux'); if (raw.pressure_hpa != null) p.push(raw.pressure_hpa + 'hPa');
      return p.join(', ') || '环境';
    }
    if (t === 'android.location.position') {
      if (raw.lat) return '(' + raw.lat.toFixed(2) + ', ' + raw.lng.toFixed(2) + ') ' + (raw.is_moving ? '移动' : '静止');
      return '位置更新';
    }
    if (t === 'android.bluetooth.scan') return '附近 ' + (raw.device_count || 0) + ' 个蓝牙';
    if (t === 'android.device.battery') {
      const l = raw.level > 1 ? raw.level : Math.round((raw.level || 0) * 100);
      return l + '% ' + (raw.charging ? '充电' : '放电');
    }
    if (t === 'android.device.dnd_changed') return '勿扰: ' + (raw.mode || '');
    if (t === 'mobile.voice') return (raw.transcript || '').slice(0, 80);
    if (t === 'ai.parsed') {
      const d = raw.data || {};
      if (raw.result_type === 'consumption') return (d.item || '') + ' ¥' + (d.amount || 0);
      if (raw.result_type === 'todo') return d.title || '';
      if (raw.result_type === 'note') return (d.content || '').slice(0, 60);
      return 'AI 解析';
    }
    if (t === 'ai.insight') return (raw.insights?.length || 0) + ' 条洞察';
    if (t === 'ai.summary.daily') return '每日总结'; if (t === 'ai.summary.interval') return '时段总结';
    if (t === 'ai.summary.weekly') return '周报 (' + (raw.week || '') + ')'; if (t === 'ai.summary.monthly') return '月报 (' + (raw.month || '') + ')';
    return t;
  }

  function utcToBeijingHour(ts) {
    if (!ts) return '—';
    try { const d = new Date(ts); return String((d.getUTCHours() + 8) % 24).padStart(2, '0'); }
    catch (_) { return '—'; }
  }
  function utcToBeijingTime(ts) {
    if (!ts) return '';
    try { const d = new Date(ts); return String((d.getUTCHours() + 8) % 24).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0'); }
    catch (_) { return ''; }
  }
  function md(m) {
    let h = esc(m);
    h = h.replace(/^#### (.+)$/gm, '<h4>$1</h4>'); h = h.replace(/^### (.+)$/gm, '<h3>$1</h3>');
    h = h.replace(/^## (.+)$/gm, '<h2>$1</h2>'); h = h.replace(/^# (.+)$/gm, '<h1>$1</h1>');
    h = h.replace(/\*\*(.+?)\*\*/g, '<strong>$1</strong>'); h = h.replace(/^- (.+)$/gm, '<li>$1</li>');
    h = h.replace(/(<li>.*<\/li>\n?)+/g, '<ul>$&</ul>'); h = h.replace(/\n\n/g, '</p><p>');
    h = '<p>' + h + '</p>'; h = h.replace(/<p>\s*<\/p>/g, '');
    return h;
  }
  function esc(s) { return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }

  init();
})();
