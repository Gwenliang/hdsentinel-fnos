import { $, $$, state, KIND, esc, setText, fmtBytes, fmtTemp, fmtHealth, fmtHours, fmtRelative, fmtDate, statusLabel, statusClass, diskArt, api, toast, updateMonitorChip, showMessage, applySettings } from './core.js';
import { updateTrends } from './trends.js';
import { loadRecentEvents } from './events.js';
import { renderSystemInfo } from './settings.js';

const STATUS_ORDER = { crit: 0, warn: 1, unknown: 2, unsupported: 3, standby: 4, ok: 5 };

let overviewRequest;
export function loadOverview(silent) {
  if (overviewRequest) return overviewRequest;
  const revision = state.settingsRevision;
  const grid = $('#diskGrid');
  if (!state.overview) showMessage(grid, '正在读取硬盘信息…');
  overviewRequest = api('/api/overview').then((data) => {
    if (state.scanning) return;
    state.overviewError = '';
    state.overview = data;
    applySettings(revision === state.settingsRevision ? data.settings : state.settings);
    if (state.view === 'dashboard') renderOverview();
    if (state.view === 'settings') renderSystemInfo();
    updateMonitorChip();
  }).catch((err) => {
    state.overviewError = err.message;
    updateMonitorChip();
    if (!state.overview) showMessage(grid, `无法读取硬盘列表 · ${err.message}`, true);
    if (!silent) toast(err.message, 'error');
  }).finally(() => { overviewRequest = null; });
  return overviewRequest;
}

export function renderOverview(fetchEvents = true) {
  const data = state.overview;
  if (!data) return;
  const summary = data.summary || {};
  const disks = data.disks || [];
  const total = summary.total || 0;
  const ok = summary.ok || 0;
  const warn = summary.warn || 0;
  const crit = summary.crit || 0;

  const bytes = disks.reduce((sum, d) => sum + Number(d.size || 0), 0);
  const [value, unit] = bytes > 0 ? fmtBytes(bytes).split(' ') : ['--', ''];
  setText('#capacityValue', value);
  setText('#capacityUnit', unit);
  $('#capacityValue').title = disks.some(d => !d.size) ? '仅统计已知容量，未扣除 RAID 冗余' : '物理硬盘容量之和，未扣除 RAID 冗余';
  setText('#heroDiskCount', total);
  setText('#heroMaxTemp', fmtTemp(summary.max_temperature));
  setText('#heroMaxTempUnit', summary.max_temperature == null ? '' : '°C');
  setText('#heroHealthy', total ? ok : '--');
  setText('#healthyTotal', total ? `/ ${total} 块` : '');
  setText('#heroLastScan', `上次扫描 ${fmtRelative(data.monitor?.last_scan)}`);
  $('#heroLastScan').title = fmtDate(data.monitor?.last_scan, true);
  setText('#heroInterval', data.monitor?.scanning ? '正在重新扫描…' : `每 ${data.settings?.interval || data.monitor?.interval || 60} 秒采样`);

  // alerts banner
  const banner = $('#alertsBanner');
  if (banner) {
    const alerts = [];
    if (data.monitor && data.monitor.last_error) {
      alerts.push({ level: 'crit', text: `最近一次扫描失败：${data.monitor.last_error}` });
    }
    if (crit) {
      const names = disks.filter((d) => d.status === 'crit').map((d) => d.model || d.device).slice(0, 3).join('、');
      alerts.push({ level: 'crit', text: `${crit} 块硬盘处于危险状态：${names}` });
    }
    if (warn) {
      const names = disks.filter((d) => d.status === 'warn').map((d) => d.model || d.device).slice(0, 3).join('、');
      alerts.push({ level: 'warn', text: `${warn} 块硬盘需要关注：${names}` });
    }
    if (alerts.length) {
      const top = alerts[0];
      banner.className = `alerts-banner${top.level === 'crit' ? ' danger' : ''}`;
      banner.innerHTML = `<span class="banner-icon">!</span><span><strong>${esc(top.text)}</strong>${alerts.length > 1 ? ` <span>${esc(alerts.slice(1).map((a) => a.text).join('；'))}</span>` : ''}</span><a href="#/events">查看事件 →</a>`;
    } else {
      banner.className = 'alerts-banner hidden';
      banner.innerHTML = '';
    }
  }

  const empty = $('#emptyState');
  renderDrives();
  if (empty) {
    const isHidden = disks.length > 0;
    empty.classList.toggle('hidden', isHidden);
    if (!isHidden) {
      const msg = data.monitor && data.monitor.last_error
        ? `扫描失败：${data.monitor.last_error}`
        : '请确认 NAS 已安装 smartmontools，并且应用以 root 身份运行。';
      setText('#emptyMessage', msg);
    }
  }

  updateMonitorChip();
  if (fetchEvents) loadRecentEvents();
}

let layout = 'list';
let rendered = '';
export function bindOverview() {
  try {
    if (localStorage.getItem('hdsentinel-layout') === 'grid') layout = 'grid';
  } catch { /* local preferences are optional */ }
  $('#diskFilter').addEventListener('change', renderDrives);
  $$('[data-layout]').forEach((button) => {
    button.setAttribute('aria-pressed', button.dataset.layout === layout);
    button.addEventListener('click', () => {
      layout = button.dataset.layout;
      try { localStorage.setItem('hdsentinel-layout', layout); } catch { /* private mode */ }
      renderDrives();
    });
  });
}

function renderDrives() {
  const grid = $('#diskGrid');
  const mode = $('#diskFilter').value;
  const disks = state.overview?.disks || [];
  grid.className = layout === 'grid' ? 'disk-grid' : 'drive-list';
  $$('[data-layout]').forEach((button) => button.setAttribute('aria-pressed', button.dataset.layout === layout));
  if (!state.overview) return;
  const visible = disks.filter(d => {
    if (mode === 'all') return true;
    if (mode === 'ok') return d.status === 'ok';
    const needsAttention = ['warn', 'crit'].includes(d.status);
    return mode === 'attention' ? needsAttention : !needsAttention && d.status !== 'ok';
  }).sort((a,b) => (STATUS_ORDER[a.status] ?? 9) - (STATUS_ORDER[b.status] ?? 9)
    || String(a.device || '').localeCompare(String(b.device || '')));
  const head = `<div class="drive-head" aria-hidden="true"><span>硬盘 / 设备</span><span>容量</span><span>温度</span><span class="trend-title">温度走势 · 24 小时</span>
    <span>健康度</span><span>通电时间</span><span>状态</span><span></span></div>`;
  const html = visible.length ? head + visible.map(diskCard).join('')
    : disks.length ? '<div class="empty-inline" role="status">没有符合此状态的硬盘。</div>' : '';
  if (html === rendered && grid.dataset.ready) {
    updateTrends(grid);
    return;
  }
  const focused = grid.contains(document.activeElement) && document.activeElement.dataset.id;
  grid.innerHTML = html;
  grid.dataset.ready = 'true';
  rendered = html;
  updateTrends(grid);
  if (focused) $$('.disk-card', grid).find(card => card.dataset.id === focused)?.focus({preventScroll:true});
}

function diskCard(disk) {
  const status = statusClass(disk.status);
  const health = disk.health == null ? null : Math.max(0, Math.min(100, Number(disk.health)));
  const temp = fmtTemp(disk.temperature);
  const warnings = (disk.warnings || []).filter(Boolean);
  const medium = disk.rpm ? `${disk.rpm} rpm` : (KIND[disk.kind] || disk.protocol);
  const meta = [disk.device, disk.interface || disk.protocol, disk.serial && `SN ${disk.serial}`].filter(Boolean).join(' · ');
  const model = disk.model || '未知硬盘';
  return `<a class="disk-card" data-id="${esc(disk.id)}" data-status="${status}" href="#/disk/${encodeURIComponent(disk.id)}">
    <div class="drive-name">
      ${diskArt(disk.kind)}
      <div class="disk-title">
        <h3 title="${esc(model)}">${esc(model)}</h3>
        <p class="disk-device" title="${esc(meta)}">${esc(meta)}</p>
        ${warnings.length ? `<div class="disk-warn-line" title="${esc(warnings.join(' · '))}">${esc(warnings[0])}${warnings.length>1 ? ` +${warnings.length-1}` : ''}</div>` : ''}
      </div>
    </div>
    <div class="drive-cap"><span class="metric-label">容量</span><strong>${fmtBytes(disk.size)}</strong><small>${esc(medium)}</small></div>
    <div class="drive-temp"><span class="metric-label">温度</span><strong>${temp}${temp === '--' ? '' : ' °C'}</strong></div>
    <div class="drive-trend" aria-label="过去 24 小时温度">—</div>
    <div class="drive-health"><span class="metric-label">健康度</span>
      <strong>${health == null ? '--' : fmtHealth(health)+'%'}</strong>
      <span class="health-track"><span class="health-fill" style="width:${health || 0}%"></span></span>
    </div>
    <div class="drive-hours"><span class="metric-label">通电时间</span><strong>${fmtHours(disk.power_on_hours)}${disk.power_on_hours == null ? '' : ' h'}</strong></div>
    <span class="status-pill ${status}">${esc(statusLabel(status))}</span>
    <span class="drive-open" aria-hidden="true"><svg class="line-icon" viewBox="0 0 24 24"><path d="m9 6 6 6-6 6"/></svg></span>
  </a>`;
}
