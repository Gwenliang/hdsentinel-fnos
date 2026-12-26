export const $ = (sel, root) => (root || document).querySelector(sel);
export const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));

export const state = {
  overview: null,
  view: 'dashboard',
  diskId: null,
  disk: null,
  history: [],
  historyHours: 24,
  settings: null,
  scanning: false,
  overviewError: '',
  settingsRevision: 0,
  settingsDirty: false,
  routeId: 0,
  loadingDiskId: null,
  loadingEvents: false,
  saving: false,
  selftestBusy: false,
  surface: null,
  surfaceDiskId: null,
  surfaceLoadingId: null,
  surfaceError: null,
  surfaceTimer: null,
  surfaceLoading: false,
  surfaceBusy: false,
  badsector: null,
  badsectorDiskId: null,
  badsectorLoadingId: null,
  badsectorError: null,
  badsectorTimer: null,
  badsectorBusy: false,
  badsectorLoading: false,
  badsectorIncludeSlow: false,
  badMode: 'dg',
  blockread: null,
  blockreadError: null,
  blockreadBusy: false,
  snapshots: [],
  snapshotsAll: false,
  snapshotsTotal: 0,
  snapshotsAuto: 6,
  snapshotsKeepDays: 180,
  snapshotsKeepMax: 500,
  snapshotsLoading: false,
  snapshotsBusy: false,
  smartReport: null,
  smartReportLoading: null,
};

const STATUS = {
  ok: '良好', warn: '注意', crit: '危险', standby: '休眠',
  unknown: '未知', unsupported: '不支持 SMART',
};

export const KIND = { hdd: '机械硬盘', ssd: '固态硬盘', nvme: 'NVMe' };

export function esc(value) {
  return String(value == null ? '' : value).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}
export function setText(sel, text) {
  const el = $(sel);
  if (el) el.textContent = text;
}
export function fmtBytes(n) {
  if (n === null || n === undefined || n === '') return '--';
  let v = Number(n);
  if (!Number.isFinite(v)) return '--';
  const units = ['B', 'KB', 'MB', 'GB', 'TB', 'PB'];
  let i = 0;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i += 1; }
  const digits = i >= 4 ? (v >= 100 ? 1 : 2) : (v >= 100 ? 0 : 1);
  return `${v.toFixed(digits)} ${units[i]}`;
}
export function fmtTemp(v) {
  return v === null || v === undefined || !Number.isFinite(Number(v)) ? '--' : String(Math.round(Number(v)));
}
export function fmtHealth(v) {
  return v === null || v === undefined || !Number.isFinite(Number(v)) ? '--' : String(Math.round(Number(v)));
}
export function fmtHours(v) {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '--';
  return Math.round(Number(v)).toLocaleString('zh-CN');
}
export function fmtCount(v) {
  if (v === null || v === undefined || !Number.isFinite(Number(v))) return '--';
  return Number(v).toLocaleString('zh-CN');
}
export function fmtRelative(ts) {
  if (!ts) return '--';
  const seconds = Math.max(0, Date.now() / 1000 - Number(ts));
  if (seconds < 45) return '刚刚';
  if (seconds < 3600) return `${Math.round(seconds / 60)} 分钟前`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} 小时前`;
  return fmtDate(ts);
}
export function fmtDate(ts, full) {
  if (!ts) return '--';
  const d = new Date(Number(ts) * 1000);
  if (Number.isNaN(d.getTime())) return '--';
  try {
    return new Intl.DateTimeFormat('zh-CN', full ? {
      year: 'numeric', month: '2-digit', day: '2-digit',
      hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false,
    } : {
      month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hour12: false,
    }).format(d);
  } catch (e) {
    return d.toLocaleString();
  }
}
export function fmtAxis(ts, hours) {
  const d = new Date(Number(ts) * 1000);
  if (Number.isNaN(d.getTime())) return '';
  const hh = String(d.getHours()).padStart(2, '0');
  const mm = String(d.getMinutes()).padStart(2, '0');
  const mo = String(d.getMonth() + 1).padStart(2, '0');
  const dd = String(d.getDate()).padStart(2, '0');
  return hours <= 24 ? `${hh}:${mm}` : `${mo}-${dd} ${hh}:${mm}`;
}
export function fmtDuration(seconds) {
  if (!seconds || !Number.isFinite(Number(seconds))) return '';
  const s = Math.max(0, Math.round(Number(seconds)));
  if (s < 90) return `${s} 秒`;
  if (s < 3600) return `${Math.round(s / 60)} 分钟`;
  const h = s / 3600;
  return `${h >= 10 ? h.toFixed(0) : h.toFixed(1)} 小时`;
}
export function statusLabel(status) { return STATUS[status] || '未知'; }
export function statusClass(status) { return Object.prototype.hasOwnProperty.call(STATUS, status) ? status : 'unknown'; }
export function statusColorVar(status) {
  if (status === 'ok') return 'var(--ok)';
  if (status === 'warn') return 'var(--warn)';
  if (status === 'crit') return 'var(--crit)';
  return 'var(--standby)';
}
export function selftestStatusLabel(value) {
  const s = String(value || '');
  const low = s.toLowerCase();
  if (!s) return '--';
  if (low.includes('without error')) return '无错误完成';
  if (low.includes('completed') && (low.includes('fail') || low.includes('error'))) return `完成，但${s.replace(/^completed[:\\s-]*/i, '')}`;
  if (low === 'completed' || low.startsWith('completed')) return '已完成';
  if (low.includes('in progress')) return '进行中';
  if (low.includes('abort')) return '被中止';
  if (low.includes('interrupt')) return '被中断';
  if (low.includes('fail')) return '失败';
  return s;
}
export function selftestTypeLabel(value) {
  const s = String(value || '');
  const low = s.toLowerCase();
  if (!s) return '自检';
  if (low.includes('background short') || low === 'short') return '短自检';
  if (low.includes('background long') || low === 'long' || low.includes('extended')) return '长自检';
  if (low.includes('short offline')) return '离线短自检';
  if (low.includes('conveyance')) return '运输自检';
  if (low.includes('selective')) return '选择性自检';
  if (low.includes('abort')) return '已中止';
  return s;
}
function kindIcon(kind) {
  if (kind === 'ssd') {
    return '<svg viewBox="0 0 64 64" aria-hidden="true"><rect x="10" y="12" width="44" height="40" rx="8"/><rect x="18" y="20" width="28" height="12" rx="3"/><path d="M18 40h6M28 40h6M38 40h6"/></svg>';
  }
  if (kind === 'nvme') {
    return '<svg viewBox="0 0 64 64" aria-hidden="true"><rect x="8" y="21" width="48" height="22" rx="5"/><path d="M14 21v-4M50 21v-4M14 43v4M50 43v4"/><rect x="21" y="27" width="21" height="10" rx="2"/><path d="M47 28h3M47 34h3"/></svg>';
  }
  return '<svg viewBox="0 0 64 64" aria-hidden="true"><rect x="8" y="10" width="48" height="44" rx="9"/><circle cx="32" cy="34" r="14"/><circle cx="32" cy="34" r="4"/><path d="M32 34l12-10"/><path d="M15 18h8"/></svg>';
}
export function diskArt(kind) {
  const k = kind === 'ssd' || kind === 'nvme' ? kind : 'hdd';
  return `<div class="disk-art kind-${k}">${kindIcon(k)}</div>`;
}
export function latestSelftest(selftests) {
  const candidates = (selftests || []).filter((e) => e && !e.in_progress);
  if (!candidates.length) return null;
  const withHours = candidates.filter((e) => e.hours !== null && e.hours !== undefined);
  if (withHours.length) {
    return withHours.slice().sort((a, b) => Number(b.hours) - Number(a.hours))[0];
  }
  return candidates[0];
}

export async function api(path, options) {
  const opts = Object.assign({ cache: 'no-store' }, options || {});
  if (opts.body && !(opts.body instanceof FormData)) {
    opts.headers = Object.assign({ 'Content-Type': 'application/json' }, opts.headers || {});
  }
  const res = await fetch(path, opts);
  const text = await res.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
  if (!res.ok) {
    if (res.status === 401) {
      throw new Error('请求未授权（HTTP 401）');
    }
    throw new Error((data && data.error) || `HTTP ${res.status}`);
  }
  return data;
}

let toastTimer = null;
export function toast(message, kind) {
  const el = $('#toast');
  if (!el) return;
  el.textContent = message;
  el.className = `toast show${kind ? ` ${kind}` : ''}`;
  if (toastTimer) clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.className = 'toast'; }, 3600);
}

export function updateMonitorChip() {
  const chip = $('#monitorChip');
  const text = $('#monitorChipText');
  if (!chip || !text) return;
  chip.classList.remove('is-scanning', 'is-error');
  const m = state.overview && state.overview.monitor;
  if (state.scanning || (m && m.scanning)) {
    chip.classList.add('is-scanning');
    text.textContent = '正在扫描…';
    chip.title = '正在读取硬盘 SMART 数据';
  } else if (state.overviewError) {
    chip.classList.add('is-error');
    text.textContent = '连接失败';
    chip.title = state.overviewError;
  } else if (!state.overview) {
    text.textContent = '连接中';
  } else if (m && m.last_error) {
    chip.classList.add('is-error');
    text.textContent = '监控异常';
    chip.title = m.last_error;
  } else {
    text.textContent = '监控中';
    chip.title = '后台采样正常';
  }
}

export function showMessage(container, message, error = false) {
  const node = document.createElement('div');
  node.className = 'empty-inline' + (error ? ' error-text' : '');
  node.setAttribute('role', error ? 'alert' : 'status');
  node.textContent = message;
  container.replaceChildren(node);
}

// Keep the persisted settings separate from unsaved form inputs.
export function applySettings(settings, saved = false) {
  if (!settings) return;
  if (saved) state.settingsRevision++;
  state.settings = settings;
  if (state.overview) state.overview.settings = settings;
  state.snapshotsAuto = Number(settings.snapshot_auto_hours ?? 6);
  state.snapshotsKeepDays = Number(settings.snapshot_keep_days ?? 180);
  state.snapshotsKeepMax = Number(settings.snapshot_keep_max ?? 500);
  $('#snapshotAutoSelect').value = String(state.snapshotsAuto);
  if (!state.settingsDirty || saved) $('#setSnapshotAuto').value = String(state.snapshotsAuto);
}
