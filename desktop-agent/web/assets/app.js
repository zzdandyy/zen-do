// Zendo Web UI — Warm Theme + Dashboard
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
    'desktop.shell.command':'⬆️','desktop.clipboard.copy':'📋','desktop.system.lock':'🔒',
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
    view: 'home', loading: false, error: null, connected: false,
    statsData: null, summaryData: null,
  };

  const D = id => document.getElementById(id);

  async function init() {
    const params = new URLSearchParams(location.search);
    if (params.get('server')) { state.serverUrl = params.get('server'); localStorage.setItem('zendo_server', state.serverUrl); }
    try {
      const r = await fetch('/api/config');
      if (r.ok) { const c = await r.json(); if (c.api_url) state.serverUrl = c.api_url; }
    } catch (_) {}

    D('btnPrev').onclick = () => changeDate(-1);
    D('btnNext').onclick = () => changeDate(1);
    D('btnToday').onclick = () => { state.currentDate = new Date().toISOString().slice(0,10); refresh(); };
    D('btnHome').onclick = () => switchView('home');
    D('btnTimeline').onclick = () => switchView('timeline');
    D('btnSummary').onclick = () => switchView('summary');

    updateDateTitle();
    await checkHealth();
    await refresh();
    setInterval(checkHealth, 30000);
  }

  async function api(path, opts) { return (await fetch(`${state.serverUrl}${path}`, opts || {})).json(); }

  async function checkHealth() {
    try { const d = await api('/ping'); state.connected = d.status === 'ok'; state.error = null; }
    catch (e) { state.connected = false; state.error = '无法连接'; }
    const dot = D('statusDot'), txt = D('statusText');
    if (state.connected) { dot.classList.remove('offline'); txt.textContent = '已连接'; }
    else { dot.classList.add('offline'); txt.textContent = '未连接'; }
  }

  async function loadEvents() {
    const all = await api(`/events/default?limit=500`);
    state.events = (all.events || []).filter(e => (e.timestamp||'').startsWith(state.currentDate));
  }

  async function loadStats() {
    try { state.statsData = await api(`/stats/default?period=today&with_insights=true&date=${state.currentDate}`); }
    catch (_) { state.statsData = null; }
  }

  async function loadSummary() {
    try {
      const r = await fetch(`${state.serverUrl}/summary/default/${state.currentDate}`, { method: 'POST', body: '{}' });
      state.summaryData = r.ok ? await r.json() : null;
    } catch (_) { state.summaryData = null; }
  }

  async function refresh() {
    state.loading = true; state.error = null; D('errorBanner').style.display = 'none'; updateDateTitle();
    try { await Promise.all([loadEvents(), loadStats(), state.view === 'summary' ? loadSummary() : Promise.resolve()]); }
    catch (e) { state.error = e.message; }
    state.loading = false;
    render();
  }

  function changeDate(delta) {
    const d = new Date(state.currentDate + 'T12:00:00'); d.setDate(d.getDate() + delta);
    state.currentDate = d.toISOString().slice(0,10); refresh();
  }

  function switchView(view) {
    state.view = view;
    ['btnHome','btnTimeline','btnSummary'].forEach(id => D(id).classList.remove('active'));
    D(view === 'home' ? 'btnHome' : view === 'timeline' ? 'btnTimeline' : 'btnSummary').classList.add('active');
    if (view === 'summary' && !state.summaryData) loadSummary().then(render);
    render();
  }

  function updateDateTitle() {
    const today = new Date().toISOString().slice(0,10);
    const d = new Date(state.currentDate + 'T12:00:00');
    const labels = { 0:'今天', '-1':'昨天', 1:'明天' };
    const days = Math.round((d - new Date(today+'T12:00:00')) / 86400000);
    D('dateTitle').textContent = labels[days] || d.toLocaleDateString('zh-CN',{weekday:'short',month:'short',day:'numeric'});
    D('btnNext').style.visibility = state.currentDate >= today ? 'hidden' : 'visible';
  }

  // ─── Render ────────────────────────────────────

  function render() {
    // Left panel
    if (state.statsData?.stats) {
      const s = state.statsData.stats;
      const items = [
        ['👟','步数', fmtN(s.steps),'步'],
        ['💻','编码', fmtM(s.coding_minutes),''],
        ['💰','消费','¥'+(s.total_spent||0).toFixed(0),''],
        ['📱','屏幕', fmtM(s.screen_minutes),''],
        ['🔔','通知', s.notification_count,'条'],
        ['🛌','睡眠', s.sleep_hours>0?s.sleep_hours+'h':'—',''],
      ];
      D('statsGrid').innerHTML = items.map(i => `
        <div class="stat-card"><span class="stat-icon">${i[0]}</span>
        <span class="stat-value">${i[2]}<span style="font-size:13px;font-weight:400;color:var(--text-muted);margin-left:2px;">${i[3]}</span></span>
        <span class="stat-label">${i[1]}</span></div>`).join('');

      // Notification breakdown (if available)
      const nba = s.notification_by_app || [];
      if (nba.length > 0) {
        const top5 = nba.slice(0, 5);
        D('statsGrid').innerHTML += `<div class="section-title" style="margin-top:12px;">通知来源</div>`;
        D('statsGrid').innerHTML += top5.map(n => `
          <div style="display:flex;align-items:center;gap:8px;padding:6px 10px;background:var(--bg-card);border:1px solid var(--border-subtle);border-radius:var(--radius-sm);margin-bottom:4px;font-size:13px;">
            <span style="color:var(--text-primary);flex:1;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(n.app)}</span>
            <span style="color:var(--text-muted);font-weight:500;">${n.count} 条</span>
            ${n.sample ? `<span style="color:var(--text-muted);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;max-width:120px;">${esc(n.sample)}</span>` : ''}
          </div>`).join('');
      }

      // AI narrative
      const summaryEvents = state.events.filter(e => e.event_type === 'ai.summary.daily');
      let aiText = '';
      if (summaryEvents.length) {
        try {
          const r = typeof summaryEvents[0].raw_data === 'string' ? JSON.parse(summaryEvents[0].raw_data) : summaryEvents[0].raw_data;
          aiText = (r.summary||'').split('\n\n').filter(p => p.trim() && !p.startsWith('#')).slice(0,2).join('\n\n');
          if (aiText.length > 300) aiText = aiText.slice(0,300) + '...';
        } catch(_){}
      }
      if (aiText) {
        D('aiNarrative').style.display = '';
        D('aiNarrative').innerHTML = `<div class="ai-header">✨ AI 总结</div><div class="ai-text">${esc(aiText).replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>').replace(/\n\n/g,'<br><br>')}</div>`;
      } else D('aiNarrative').style.display = 'none';

      // Insights
      const ins = state.statsData.insights || [];
      if (ins.length) {
        const lvlI = { warning:'⚠️', praise:'🎉', info:'ℹ️' };
        D('insightsList').innerHTML = ins.map(i => `
          <div class="insight-item ${i.level||'info'}">
            <span class="insight-icon">${lvlI[i.level]||'💡'}</span>
            <div class="insight-body">
              <div class="insight-title">${esc(i.title)}</div>
              <div class="insight-detail">${esc(i.detail)}</div>
              ${i.suggestion?`<div class="insight-suggestion">${esc(i.suggestion)}</div>`:''}
            </div></div>`).join('');
      } else D('insightsList').innerHTML = '<div class="empty-state" style="padding:10px"><p style="font-size:12px">暂无洞察</p></div>';
    }

    // Hide left panel on narrow screens for non-home views
    if (window.innerWidth <= 768 && state.view !== 'home') D('leftPanel').style.display = 'none';
    else D('leftPanel').style.display = '';

    // Right panel
    const content = D('content');
    if (state.loading) { content.innerHTML = skel(state.view==='summary'?4:6); return; }

    if (state.view === 'summary') {
      if (!state.summaryData?.summary) {
        content.innerHTML = `<div class="empty-state"><div class="empty-icon">✨</div><h3>暂无总结</h3><p>每日总结会在凌晨自动生成</p><button onclick="window._gen()" style="margin-top:12px;padding:8px 20px;background:var(--accent-purple);color:#fff;border:none;border-radius:6px;cursor:pointer;font-family:inherit;">立即生成</button></div>`;
      } else {
        content.innerHTML = `<div class="summary-container">${md(state.summaryData.summary)}</div>`;
      }
    } else {
      // Timeline
      if (!state.events.length) {
        content.innerHTML = `<div class="empty-state"><div class="empty-icon">🌙</div><h3>今天还没有记录</h3><p>写点代码，或打开手机说句话</p></div>`;
        return;
      }
      const groups = {};
      for (const e of state.events) {
        const ts = e.timestamp||'';
        let h = '—';
        try { const dt = new Date(ts); if (!isNaN(dt)) { h = String((dt.getUTCHours()+8)%24).padStart(2,'0'); } } catch(_){}
        if (!groups[h]) groups[h] = [];
        groups[h].push(e);
      }
      let html = `<div class="count-bar"><span>${state.events.length} 个事件</span></div><div class="timeline">`;
      for (const h of Object.keys(groups).sort((a,b)=>a==='—'?1:b==='—'?-1:b.localeCompare(a))) {
        html += `<div class="event-time">${h}:00</div>`;
        // Merge consecutive notifications from same app
        const merged = [];
        let pending = null;
        for (const e of groups[h]) {
          const raw = typeof e.raw_data==='string' ? JSON.parse(e.raw_data||'{}') : (e.raw_data||{});
          if (e.event_type === 'android.notification.posted') {
            const app = raw.app_name || raw.package_name || '';
            if (pending && pending.appKey === app + '|' + e.source) {
              pending.count++;
              if (!pending.sample && (raw.title || raw.text)) {
                pending.sample = (raw.title || raw.text || '').slice(0, 40);
              }
              continue;
            }
            pending = { e, raw, appKey: app + '|' + e.source, count: 1, sample: (raw.title || raw.text || '').slice(0, 40) };
            merged.push(pending);
          } else {
            if (pending) { merged.push(pending); pending = null; }
            merged.push(e);
          }
        }
        if (pending) merged.push(pending);
        for (const item of merged) {
          const e = item.e || item;
          const raw = item.raw || (typeof e.raw_data==='string' ? JSON.parse(e.raw_data||'{}') : (e.raw_data||{}));
          const sc = e.source==='mobile'?'source-mobile':e.source==='server'?'source-ai':'source-desktop';
          if (item.count && item.count > 1) {
            const appLabel = raw.app_name || raw.package_name || '';
            html += `<div class="event-group">
              <div class="event-dot source-mobile"></div>
              <div class="event-card">
                <div class="event-header">
                  <span class="event-icon">💬</span>
                  <span class="event-title">${esc(item.count)} 条通知 · ${esc(appLabel)}</span>
                </div>
                ${item.sample ? `<div class="event-meta" style="font-size:11px;color:var(--text-muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(item.sample)}</div>` : ''}
              </div></div>`;
          } else {
            html += `<div class="event-group">
              <div class="event-dot ${sc}"></div>
              <div class="event-card" title="${esc(JSON.stringify(raw))}">
                <div class="event-header">
                  <span class="event-icon">${ICONS[e.event_type]||'•'}</span>
                  <span class="event-title">${esc(fmtTitle(e,raw))}</span>
                </div>
              </div></div>`;
          }
        }
      }
      content.innerHTML = html + '</div>';
    }
  }

  window._gen = async () => {
    try { await api(`/summary/default/${state.currentDate}`, {method:'POST'}); state.summaryData = await api(`/summary/default/${state.currentDate}`, {method:'POST'}); render(); }
    catch(e) { alert('生成失败: '+e.message); }
  };

  // ─── Formatting ────────────────────────────────

  function fmtTitle(e, raw) {
    const t = e.event_type;
    if (t==='desktop.git.commit') return raw.message?.slice(0,80)||'commit';
    if (t==='desktop.shell.command') return '> '+(raw.cmd?.slice(0,80)||'');
    if (t==='desktop.file.edit') return `编辑了 ${raw.count||raw.files?.length||0} 个文件`;
    if (t==='desktop.app.foreground') return `${raw.app_name||''}${raw.window_title?' — '+raw.window_title.slice(0,40):''}`;
    if (t==='desktop.browser.visit') return (raw.title||raw.url||'').slice(0,60);
    if (t==='desktop.system.stats') return `CPU ${raw.cpu_percent||'?'}% 内存 ${raw.memory_percent||'?'}%`;
    if (t==='desktop.network.wifi_connected') return `WiFi: ${raw.ssid||''}`;
    if (t==='desktop.network.wifi_disconnected') return 'WiFi 断开';
    if (t==='desktop.bluetooth.devices') return `${raw.device_count||0} 个蓝牙设备`;
    if (t==='desktop.usb.devices') return `${raw.device_count||0} 个USB设备`;
    if (t==='desktop.media.playback') return `${raw.source||''}: ${raw.title||''} — ${raw.artist||''}`;
    if (t==='desktop.system.lock') return '锁屏'; if (t==='desktop.system.unlock') return '解锁';
    if (t==='desktop.clipboard.copy') return `复制了 ${raw.length||0} 字`;
    if (t==='desktop.browser.idle') return '浏览器' + ({active:'活跃',idle:'空闲',locked:'锁屏'}[raw.state]||raw.state);
    if (t==='android.usage.foreground') return raw.app_name||raw.package_name||'';
    if (t==='android.notification.posted') return `${raw.app_name||raw.package_name||''}: ${(raw.title||raw.text||'').slice(0,50)}`;
    if (t==='android.telephony.call') return `${raw.type||''} ${raw.contact_name||raw.number||''}`;
    if (t==='android.telephony.sms') return `SMS ${raw.address||''}: ${(raw.body||'').slice(0,40)}`;
    if (t==='android.media.playback') return `${raw.title||''}`;
    if (t==='android.media.screenshot') return `截图 ${raw.file_name||''}`;
    if (t==='android.media.camera_photo') return `拍照 ${raw.file_name||''}`;
    if (t==='android.sensor.steps') return `${raw.cumulative_steps||0} 步`;
    if (t==='android.sensor.ambient') { const p=[]; if(raw.light_lux!=null)p.push(`${raw.light_lux}lux`); if(raw.pressure_hpa!=null)p.push(`${raw.pressure_hpa}hPa`); return p.join(',')||'环境'; }
    if (t==='android.location.position') { if(raw.lat)return `(${raw.lat.toFixed(2)},${raw.lng.toFixed(2)}) ${raw.is_moving?'移动':'静止'}`; return '位置更新'; }
    if (t==='android.bluetooth.scan') return `附近 ${raw.device_count||0} 个蓝牙`;
    if (t==='android.device.battery') { const l = raw.level>1?raw.level:Math.round((raw.level||0)*100); return `${l}% ${raw.charging?'充电':'放电'}`; }
    if (t==='android.device.dnd_changed') return `勿扰: ${raw.mode||''}`;
    if (t==='mobile.voice') return (raw.transcript||'').slice(0,80);
    if (t==='ai.parsed') { const d=raw.data||{}; if(raw.result_type==='consumption')return `${d.item||''} ¥${d.amount||0}`; if(raw.result_type==='todo')return d.title||''; if(raw.result_type==='note')return (d.content||'').slice(0,60); return 'AI 解析'; }
    if (t==='ai.insight') return `${raw.insights?.length||0} 条洞察`;
    if (t==='ai.summary.daily') return '每日总结'; if (t==='ai.summary.interval') return '时段总结';
    if (t==='ai.summary.weekly') return `周报 (${raw.week||''})`; if (t==='ai.summary.monthly') return `月报 (${raw.month||''})`;
    return EVENT_LABELS[t]||t;
  }

  // ─── Markdown ──────────────────────────────────

  function md(m) {
    let h = esc(m); h = h.replace(/^#### (.+)$/gm,'<h4>$1</h4>');
    h = h.replace(/^### (.+)$/gm,'<h3 style="font-size:15px;font-weight:600;color:var(--text-primary);margin:20px 0 10px;">$1</h3>');
    h = h.replace(/^## (.+)$/gm,'<h2 style="font-size:17px;font-weight:600;color:var(--text-primary);margin:16px 0 8px;">$1</h2>');
    h = h.replace(/^# (.+)$/gm,'<h1 style="font-size:20px;font-weight:600;color:var(--text-primary);margin:0 0 12px;">$1</h1>');
    h = h.replace(/\*\*(.+?)\*\*/g,'<strong>$1</strong>');
    h = h.replace(/^- (.+)$/gm,'<li>$1</li>');
    h = h.replace(/(<li>.*<\/li>\n?)+/g,'<ul style="list-style:none;padding:0;">$&</ul>');
    h = h.replace(/\n\n/g,'</p><p>');
    h = '<p>' + h + '</p>';
    h = h.replace(/<h3(.+?)<\/h3>\s*<p>(.+?)<\/p>/g,'<h3$1</h3><div class="summary-card"><p>$2</p></div>');
    h = h.replace(/<h3(.+?)<\/h3>\s*<ul>/g,'<h3$1</h3><div class="summary-card"><ul>');
    h = h.replace(/<\/ul>\s*(?=<h3|$)/g,'</ul></div>');
    return h;
  }

  function esc(s) { return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'); }
  function fmtN(n) { if(n==null)return'—'; if(n>=1000)return (n/1000).toFixed(1)+'k'; return String(Math.round(n)); }
  function fmtM(m) { if(!m||m<=0)return'—'; if(m>=60)return (m/60).toFixed(1)+'h'; return Math.round(m)+'m'; }
  function skel(n) { return '<div class="loading-skeleton">'+Array(n).fill('<div class="skeleton-card"></div>').join('')+'</div>'; }

  init();
})();
