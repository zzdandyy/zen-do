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
    'ai.parsed':'sparkles','ai.summary.daily':'sparkles','ai.stats.hourly':'activity',
    'ai.summary.weekly':'bar-chart-2','ai.summary.monthly':'trending-up',
  };
  const CARD_ICONS = {
    'steps':'footprints','coding_minutes':'code-2','total_spent':'shopping-cart',
    'screen_minutes':'smartphone','notification_count':'bell','sleep_hours':'moon',
  };
  function iconEl(name, cls) { return '<i data-lucide="' + name + '" class="' + (cls || '') + '"></i>'; }

  const state = {
    serverUrl: localStorage.getItem('zendo_server') || window.ZENDO_API_URL || 'http://localhost:8765',
    currentDate: new Date().toISOString().slice(0,10), loading: false, error: null, connected: false,
    hourlyBlocks: [], dailyData: null, summaryText: '',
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

  async function loadHourly() {
    try {
      const data = await api(`/hourly/default?date=${state.currentDate}`);
      state.hourlyBlocks = data.blocks || [];
    } catch (_) { state.hourlyBlocks = []; }
  }

  async function loadDaily() {
    try {
      const data = await api(`/overview/default?date=${state.currentDate}`);
      // /overview returns {text, cards, stats} — adapt to what renderOverview expects
      if (data) {
        state.dailyData = { overview: data.text, stats: data.stats || {}, insights: data.insights };
      }
    } catch (_) { state.dailyData = null; }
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
    const match = (allEvents.events || []).find(e => {
      try {
        const raw = typeof e.raw_data === 'string' ? JSON.parse(e.raw_data) : e.raw_data;
        return (raw.date || '') === state.currentDate;
      } catch (_) { return false; }
    });
    if (match) {
      try {
        const raw = typeof match.raw_data === 'string' ? JSON.parse(match.raw_data) : match.raw_data;
        state.summaryText = (raw.summary || '').trim();
      } catch (_) { state.summaryText = ''; }
    } else { state.summaryText = ''; }
  }

  async function refresh() {
    state.loading = true; state.error = null; updateDateLabel();
    try { await Promise.all([loadHourly(), loadDaily(), loadSummary()]); }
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
    try { await api(`/summary/default/daily/${state.currentDate}`, { method: 'POST' }); await refresh(); }
    catch (e) { state.error = '生成失败: ' + e.message; }
    D('btnGenSummary').textContent = '生成日终总结'; D('btnGenSummary').disabled = false;
  }
  window._gen = genSummary;

  // ─── Hour detail loading ─────────────────────

  async function loadHourDetail(hour, cardEl) {
    const block = cardEl.parentElement;
    const existing = block.querySelector('.raw-events');
    if (existing) { existing.remove(); cardEl.classList.remove('expanded'); return; }

    const blk = state.hourlyBlocks.find(b => b.hour === parseInt(hour));
    if (!blk) return;

    let html = '<div class="raw-events" style="max-height:400px;overflow-y:auto;padding:8px">';

    const commits = blk.git_commits || [];
    if (commits.length) {
      html += '<div class="re-section">Git 提交 (' + commits.length + ')</div>';
      commits.forEach(c => {
        html += '<div class="raw-event">' + iconEl('git-commit', 're-icon') +
          '<span class="re-title">' + esc(c.message || '') + '</span>' +
          '<span class="re-time">' + esc(c.ts || '') + (c.diff ? ' (' + c.diff + ')' : '') + '</span></div>';
      });
    }

    const notifs = blk.important_notifications || [];
    if (notifs.length) {
      html += '<div class="re-section">重要通知 (' + notifs.length + ')</div>';
      notifs.forEach(n => {
        html += '<div class="raw-event">' + iconEl('message-circle', 're-icon') +
          '<span class="re-title">' + esc(n.app || '') + ': ' + esc(n.title || '') + '</span>' +
          '<span class="re-time">' + esc(n.ts || '') + '</span></div>';
      });
    }

    const consumed = blk.consumption_items || [];
    if (consumed.length) {
      html += '<div class="re-section">消费</div>';
      consumed.forEach(co => {
        html += '<div class="raw-event">' + iconEl('shopping-cart', 're-icon') +
          '<span class="re-title">' + esc(co.item || '') + ' ¥' + (co.amount || 0) + '</span>' +
          '<span class="re-time">' + esc(co.ts || '') + '</span></div>';
      });
    }

    html += '</div>';
    block.insertAdjacentHTML('beforeend', html);
    cardEl.classList.add('expanded');
    if (window.lucide) lucide.createIcons();
  }
  window._loadHour = loadHourDetail;

  // ─── Card click ──────────────────────────────

  window._cardClick = function(card) {
    const key = card.dataset.key;
    const detail = D('cardDetail');
    if (detail.dataset.activeKey === key) { detail.style.display = 'none'; detail.dataset.activeKey = ''; return; }
    const stats = state.dailyData?.stats || {};
    const blocks = state.hourlyBlocks || [];
    const cardDefs = {
      steps: {label:'步数', unit:'步', value: stats.steps || 0},
      coding_minutes: {label:'编码', unit:'', value: fmtMin(stats.coding_minutes)},
      total_spent: {label:'消费', unit:'元', value: Math.round(stats.total_spent || 0)},
      screen_minutes: {label:'屏幕', unit:'', value: fmtMin(stats.screen_minutes)},
      notification_count: {label:'通知', unit:'条', value: stats.notification_count || 0},
      sleep_hours: {label:'休息', unit:'小时', value: ((stats.sleep_hours || 0) + (stats.nap_hours || 0)).toFixed(1)},
    };
    const c = cardDefs[key];
    if (!c) return;
    detail.dataset.activeKey = key; detail.style.display = 'block';
    const iconName = CARD_ICONS[key] || 'help-circle';
    let body = '';

    // ── Sleep detail ──
    if (key === 'sleep_hours') {
      const segments = stats.idle_segments || [];
      const napHours = stats.nap_hours || 0;
      body = '<div class="card-detail-value">' + c.value + '<span class="stat-unit">' + c.unit + '</span></div>';
      if (napHours > 0) {
        body += '<div class="detail-sub">午睡 ' + napHours.toFixed(1) + ' 小时</div>';
      }
      if (segments.length) {
        body += '<div class="detail-list">';
        segments.forEach(s => {
          const icon = s.type === 'sleep' ? 'moon' : 'sun';
          const conf = s.confidence === 'high' ? '◆' : s.confidence === 'medium' ? '◇' : '○';
          body += '<div class="detail-item">' + iconEl(icon, 're-icon') +
            '<span class="re-title">' + conf + ' ' + esc(s.start) + ' — ' + esc(s.end) + '</span>' +
            '<span class="re-time">' + fmtMin(s.duration_minutes) + '</span></div>';
        });
        body += '</div>';
      } else {
        body += '<div class="empty-hint" style="padding:12px;font-size:13px">暂无睡眠数据</div>';
      }
    }

    // ── Steps detail ──
    else if (key === 'steps') {
      body = '<div class="card-detail-value">' + c.value + '<span class="stat-unit">' + c.unit + '</span></div>';
      if (blocks.length) {
        let html = '<div class="detail-list">';
        let hasSteps = false;
        blocks.forEach(b => {
          const sd = (b.hourly && b.hourly.steps_delta) || 0;
          if (sd > 0) { hasSteps = true; }
          const bar = sd > 0 ? '<span style="color:var(--amber);font-weight:700">' + sd + '</span>' : '—';
          html += '<div class="detail-item">' +
            '<span class="hour-label">' + String(b.hour).padStart(2,'0') + ':00</span>' +
            '<span class="re-title">' + bar + ' 步</span>' +
            (b.narrative ? '<span class="re-time" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(b.narrative) + '</span>' : '') +
            '</div>';
        });
        html += '</div>';
        if (!hasSteps) html += '<div class="empty-hint" style="padding:12px;font-size:13px">今天还没有步数</div>';
        body += html;
      } else {
        body += '<div class="empty-hint" style="padding:12px;font-size:13px">暂无数据</div>';
      }
    }

    // ── Coding detail ──
    else if (key === 'coding_minutes') {
      body = '<div class="card-detail-value">' + c.value + '<span class="stat-unit">' + (stats.coding_minutes >= 60 ? 'h' : '') + '</span></div>';
      if (blocks.length) {
        let html = '<div class="detail-list">';
        let allCommits = [];
        blocks.forEach(b => {
          const cm = (b.hourly && b.hourly.coding_minutes) || 0;
          const bar = cm > 0 ? '<span style="color:var(--purple);font-weight:700">' + fmtMin(cm) + '</span>' : '—';
          html += '<div class="detail-item">' +
            '<span class="hour-label">' + String(b.hour).padStart(2,'0') + ':00</span>' +
            '<span class="re-title">' + bar + '</span>' +
            (b.narrative ? '<span class="re-time" style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">' + esc(b.narrative) + '</span>' : '') +
            '</div>';
          if (b.git_commits && b.git_commits.length) {
            allCommits = allCommits.concat(b.git_commits);
          }
        });
        html += '</div>';
        if (allCommits.length) {
          html += '<div class="re-section">Git 提交 (' + allCommits.length + ')</div>';
          allCommits.forEach(c => {
            html += '<div class="detail-item">' + iconEl('git-commit', 're-icon') +
              '<span class="re-title">' + esc(c.message || '') + '</span>' +
              '<span class="re-time">' + esc(c.ts || '') + '</span></div>';
          });
        }
        body += html;
      } else {
        body += '<div class="empty-hint" style="padding:12px;font-size:13px">暂无数据</div>';
      }
    }

    // ── Screen detail ──
    else if (key === 'screen_minutes') {
      body = '<div class="card-detail-value">' + c.value + '<span class="stat-unit">' + (stats.screen_minutes >= 60 ? 'h' : '') + '</span></div>';
      if (blocks.length) {
        let html = '<div class="detail-list">';
        blocks.forEach(b => {
          const sm = (b.hourly && b.hourly.screen_minutes) || 0;
          const bar = sm > 0 ? '<span style="color:var(--text-primary);font-weight:600">' + fmtMin(sm) + '</span>' : '—';
          html += '<div class="detail-item">' +
            '<span class="hour-label">' + String(b.hour).padStart(2,'0') + ':00</span>' +
            '<span class="re-title">' + bar + '</span>' +
            '</div>';
        });
        html += '</div>';
        body += html;
      } else {
        body += '<div class="empty-hint" style="padding:12px;font-size:13px">暂无数据</div>';
      }
    }

    // ── Notification detail ──
    else if (key === 'notification_count') {
      body = '<div class="card-detail-value">' + c.value + '<span class="stat-unit">' + c.unit + '</span></div>';
      if (blocks.length) {
        let html = '<div class="detail-list">';
        let allNotifs = [];
        blocks.forEach(b => {
          const nc = (b.hourly && b.hourly.notification_count) || 0;
          const bar = nc > 0 ? '<span style="color:var(--text-primary);font-weight:600">' + nc + '</span>' : '—';
          html += '<div class="detail-item">' +
            '<span class="hour-label">' + String(b.hour).padStart(2,'0') + ':00</span>' +
            '<span class="re-title">' + bar + ' 条</span>' +
            '</div>';
          if (b.important_notifications && b.important_notifications.length) {
            allNotifs = allNotifs.concat(b.important_notifications);
          }
        });
        html += '</div>';
        if (allNotifs.length) {
          html += '<div class="re-section">重要通知 (' + allNotifs.length + ')</div>';
          allNotifs.forEach(n => {
            html += '<div class="detail-item">' + iconEl('message-circle', 're-icon') +
              '<span class="re-title">' + esc(n.app || '') + ': ' + esc(n.title || '') + '</span>' +
              '<span class="re-time">' + esc(n.ts || '') + '</span></div>';
          });
        }
        body += html;
      } else {
        body += '<div class="empty-hint" style="padding:12px;font-size:13px">暂无数据</div>';
      }
    }

    // ── Spending detail ──
    else if (key === 'total_spent') {
      body = '<div class="card-detail-value">¥' + c.value + '<span class="stat-unit">' + c.unit + '</span></div>';
      let allItems = stats.consumption_items || [];
      if (!allItems.length) {
        // fallback: aggregate from hourly blocks
        blocks.forEach(b => {
          if (b.consumption_items && b.consumption_items.length) {
            allItems = allItems.concat(b.consumption_items);
          }
        });
      }
      if (allItems.length) {
        body += '<div class="detail-list">';
        allItems.forEach(co => {
          body += '<div class="detail-item">' + iconEl('shopping-cart', 're-icon') +
            '<span class="re-title">' + esc(co.item || '消费') + '</span>' +
            '<span class="re-time">¥' + (co.amount || 0) + ' ' + esc(co.ts || '') + '</span></div>';
        });
        body += '</div>';
      } else {
        body += '<div class="empty-hint" style="padding:12px;font-size:13px">暂无消费记录</div>';
      }
    }

    detail.innerHTML =
      '<div class="card-detail-header">' + iconEl(iconName, '') + ' ' + c.label + ' 详情</div>' + body;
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

    const blocks = state.hourlyBlocks;
    countEl.textContent = blocks.length + ' 小时';

    if (!blocks.length) {
      el.innerHTML = '<div class="empty-hint">' + iconEl('moon', 'empty-icon') + '还没有记录</div>';
      return;
    }

    let html = '';
    for (const blk of blocks) {
      const h = blk.hour;
      html += '<div class="activity-hour">' + h + ':00</div>';
      html += '<div class="activity-block" data-hour="' + h + '">' +
        '<div class="activity-summary-card" onclick="window._loadHour(\'' + h + '\',this)">' +
        '<div class="summary-text">' + esc(blk.narrative || '暂无叙述') + '</div>' +
        '<div class="expand-hint"><span class="arrow">▸</span> 查看详情</div>' +
        '</div></div>';
    }
    el.innerHTML = html;
  }

  function renderOverview() {
    const ov = state.dailyData;
    // AI overview text
    if (ov?.overview) {
      D('overviewText').innerHTML = '<p>' + esc(ov.overview) + '</p>';
      D('overviewText').style.display = '';
    } else { D('overviewText').style.display = 'none'; }

    // Build stat cards from stats
    const stats = ov?.stats || {};
    const cards = [
      {key:'steps', icon:'footprints', label:'步数', value: stats.steps || 0, unit:'步'},
      {key:'coding_minutes', icon:'code-2', label:'编码', value: fmtMin(stats.coding_minutes), unit:''},
      {key:'total_spent', icon:'shopping-cart', label:'消费', value: Math.round(stats.total_spent || 0), unit:'元'},
      {key:'screen_minutes', icon:'smartphone', label:'屏幕', value: fmtMin(stats.screen_minutes), unit:''},
      {key:'notification_count', icon:'bell', label:'通知', value: stats.notification_count || 0, unit:'条'},
      {key:'sleep_hours', icon:'moon', label:'休息', value: ((stats.sleep_hours || 0) + (stats.nap_hours || 0)).toFixed(1), unit:'小时'},
    ];

    if (cards.length) {
      D('statsGrid').innerHTML = '<div class="stats-grid">' + cards.map(c => {
        const iconName = CARD_ICONS[c.key] || c.icon || 'help-circle';
        return '<div class="stat-card clickable" data-key="' + c.key + '" onclick="window._cardClick(this)">' +
          iconEl(iconName, 'stat-icon') +
          '<span class="stat-value">' + c.value + '<span class="stat-unit">' + c.unit + '</span></span>' +
          '<span class="stat-label">' + c.label + '</span></div>';
      }).join('') + '</div>';
    } else { D('statsGrid').innerHTML = ''; }

    D('cardDetail').innerHTML = ''; D('cardDetail').style.display = 'none';

    // Insights
    const insights = ov?.insights || [];
    if (insights.length) {
      const lvlI = { warning: 'alert-triangle', praise: 'trophy', info: 'info', anomaly: 'alert-circle' };
      D('insightsList').innerHTML = insights.map(i =>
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
    if (t === 'ai.summary.daily') return '每日总结'; if (t === 'ai.stats.hourly') return '每小时统计';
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
  function fmtMin(m) { if (!m || m <= 0) return '—'; if (m >= 60) return (m/60).toFixed(1) + 'h'; return Math.round(m) + 'm'; }
  function esc(s) { return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }

  init();
})();
