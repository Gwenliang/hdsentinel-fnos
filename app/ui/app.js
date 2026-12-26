import { alignPicker } from './picker.js';
import { $, $$, state, setText, api, toast, updateMonitorChip, applySettings } from './core.js';
import { loadOverview, renderOverview, bindOverview } from './overview.js';
import { filterEvents, loadEvents } from './events.js';
import { filterSnapshots, toggleSnapshot, loadSnapshotsPage, takeSnapshot, setSnapshotAuto } from './snapshots.js';
import { loadDisk, refreshDisk, changeRange, runSelftest } from './disk.js';
import { ensureSmartReport } from './report.js';
import { drawSurfaceMap, updateSurfaceControls, stopSurfacePolling, refreshSurfaceStatus, loadSurfacePage, startSurfaceTest, abortSurfaceTest } from './surface.js';
import { loadBadSectorPage, stopBadSectorPolling, refreshBadSectorStatus, onBadSectorClick, onBadSectorChange } from './badsector.js';
import { loadSettingsData, saveSettings, testNotify } from './settings.js';

function initTheme() {
  let theme = '';
  try { theme = localStorage.getItem('hdsentinel-theme') || ''; } catch (e) { /* ignore */ }
  if (!theme) {
    theme = window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  }
  document.documentElement.dataset.theme = theme;
}
function toggleTheme() {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('hdsentinel-theme', next); } catch (e) { /* ignore */ }
  const surface = state.surface;
  if (state.view === 'surface' && $('#surfaceMap') && surface) {
    drawSurfaceMap((surface.active || surface.latest || {}).blocks);
  }
}

function parseRoute() {
  const raw = (location.hash || '').replace(/^#\/?/, '');
  if (!raw) return { view: 'dashboard' };
  if (raw === 'events') return { view: 'events' };
  if (raw === 'snapshots') return { view: 'snapshots' };
  if (raw === 'settings') return { view: 'settings' };
  if (raw === 'surface') return { view: 'surface' };
  if (raw.indexOf('surface/') === 0) {
    return { view: 'surface', id: decodeURIComponent(raw.slice(8)) };
  }
  if (raw === 'badsector') return { view: 'badsector' };
  if (raw.indexOf('badsector/') === 0) {
    return { view: 'badsector', id: decodeURIComponent(raw.slice(10)) };
  }
  if (raw.indexOf('disk/') === 0) {
    return { view: 'disk', id: decodeURIComponent(raw.slice(5)) };
  }
  return { view: 'dashboard' };
}
function showView(view) {
  const map = { dashboard: '#viewDashboard', disk: '#viewDisk', surface: '#viewSurface', badsector: '#viewBadSector', snapshots: '#viewSnapshots', events: '#viewEvents', settings: '#viewSettings' };
  Object.keys(map).forEach((key) => {
    const el = $(map[key]);
    if (el) el.classList.toggle('hidden', key !== view);
  });
  const active = view === 'disk' ? 'dashboard' : view;
  $$('.tab').forEach(tab => {
    const current = tab.hash === (active === 'dashboard' ? '#/' : `#/${active}`);
    tab.classList.toggle('active', current);
    if (current) {
      tab.setAttribute('aria-current', 'page');
      const tabs = tab.parentElement;
      tabs.scrollLeft = tab.offsetLeft - tabs.offsetLeft - (tabs.clientWidth - tab.offsetWidth) / 2;
      document.title = `${view === 'disk' ? '硬盘详情' : tab.textContent} · 硬盘哨兵`;
    } else tab.removeAttribute('aria-current');
  });
}

async function route() {
  if (!$('#modal').classList.contains('hidden')) $('#modalCancel').click();
  if (state.view === 'settings') {
    // Never retain an unsaved credential or a pending deletion across routes.
    for (const input of $$('#settingsForm input[type=password]')) input.value = '';
    $('#setClearPush').checked = false;
    $('#setClearDestructive').checked = false;
  }
  state.routeId++;
  let r;
  try { r = parseRoute(); }
  catch { r = {view: 'dashboard'}; }
  if (r.view === 'disk' && !r.id) r = {view: 'dashboard'};
  state.view = r.view;
  state.diskId = r.id || null;
  showView(r.view);
  stopSurfacePolling();
  stopBadSectorPolling();
  updateMonitorChip();
  if (!state.overview && ['disk','events','snapshots'].includes(r.view)) loadOverview(true);
  window.scrollTo({top: 0, behavior: 'instant'});
  if (r.view === 'dashboard') {
    if (state.overview) renderOverview(false);
    await loadOverview(false);
  } else if (r.view === 'disk') {
    await loadDisk(r.id, state.historyHours || 24, false);
  } else if (r.view === 'surface') {
    await loadSurfacePage(r.id);
  } else if (r.view === 'badsector') {
    await loadBadSectorPage(r.id);
  } else if (r.view === 'snapshots') {
    await loadSnapshotsPage(false);
  } else if (r.view === 'events') {
    await loadEvents(false);
  } else if (r.view === 'settings') {
    await loadSettingsData();
  }
}

async function doScan() {
  if (state.scanning) return;
  const revision = state.settingsRevision;
  state.scanning = true;
  const btn = $('#refreshBtn');
  if (btn) btn.disabled = true;
  updateMonitorChip();
  try {
    const data = await api('/api/scan', { method: 'POST', body: '{}' });
    state.overview = data;
    state.overviewError = '';
    applySettings(revision === state.settingsRevision ? data.settings : state.settings);
    if (state.view === 'dashboard') renderOverview();
    if (state.view === 'disk' && state.diskId) await loadDisk(state.diskId, state.historyHours, true);
    if (state.view === 'surface') await loadSurfacePage(state.surfaceDiskId || state.diskId, true);
    if (state.view === 'badsector') await loadBadSectorPage(state.badsectorDiskId || state.diskId, true);
    if (state.view === 'snapshots') await loadSnapshotsPage(state.snapshotsAll);
    if (state.view === 'events') await loadEvents(true);
    if (state.view === 'settings') await loadSettingsData();
    toast('扫描完成', 'success');
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    state.scanning = false;
    if (btn) btn.disabled = false;
    updateMonitorChip();
  }
}

async function onDiskViewClick(ev) {
  const target = ev.target;
  if (!target || !target.closest) return;
  const diskTab = target.closest('[data-surface-disk]');
  if (diskTab) {
    const id = diskTab.dataset.surfaceDisk;
    if (id && id !== state.surfaceDiskId) {
      location.hash = `#/surface/${encodeURIComponent(id)}`;
    }
    return;
  }
  const hints = target.closest('#nvmeHints');
  if (hints) {
    hints.setAttribute('aria-expanded', String(hints.getAttribute('aria-expanded') !== 'true'));
    return;
  }
  const testBtn = target.closest('[data-st-action]');
  if (testBtn && !testBtn.disabled) {
    await runSelftest(testBtn.dataset.stAction);
    return;
  }
  const rangeBtn = target.closest('[data-range]');
  if (rangeBtn) {
    await changeRange(Number(rangeBtn.dataset.range));
    return;
  }
  const fullBtn = target.closest('[data-surface-range]');
  if (fullBtn) {
    const start = $('#surfaceStartBlock');
    const end = $('#surfaceEndBlock');
    if (start) start.value = '0';
    if (end) end.value = '9999';
    updateSurfaceControls();
    return;
  }
  const surfaceBtn = target.closest('[data-surface-action]');
  if (surfaceBtn && !surfaceBtn.disabled) {
    if (surfaceBtn.dataset.surfaceAction === 'start') await startSurfaceTest();
    else if (surfaceBtn.dataset.surfaceAction === 'abort') await abortSurfaceTest();
    return;
  }
  const reportBtn = target.closest('[data-report-action]');
  if (reportBtn) {
    if (state.diskId) await ensureSmartReport(state.diskId, true);
    return;
  }
  if (target.closest('#detailRefresh')) {
    await refreshDisk(state.historyHours);
  }
}

function onDiskViewChange(ev) {
  if (!ev.target) return;
  if (ev.target.id === 'surfaceMode') {
    updateSurfaceControls();
    return;
  }
  if (ev.target.id === 'surfaceStartBlock' || ev.target.id === 'surfaceEndBlock') {
    let value = Number(ev.target.value);
    if (ev.target.value === '' || !Number.isFinite(value)) {
      value = ev.target.id === 'surfaceStartBlock' ? 0 : 9999;
    }
    value = Math.max(0, Math.min(9999, Math.floor(value)));
    ev.target.value = String(value);
    updateSurfaceControls();
  }
}

async function backgroundTick() {
  if (document.hidden || !$('#modal').classList.contains('hidden')) return;
  if (state.scanning) return;
  if (state.view === 'dashboard') {
    await loadOverview(true);
  } else if (state.view === 'disk' && state.diskId && state.disk && state.disk.selftest_in_progress) {
    await loadDisk(state.diskId, state.historyHours, true);
  } else if (state.view === 'snapshots') {
    await loadSnapshotsPage(state.snapshotsAll, true);
  } else if (state.view === 'events') {
    await loadEvents(true);
  }
}

function bindEvents() {
  window.addEventListener('resize', alignPicker);
  const refresh = $('#refreshBtn');
  if (refresh) refresh.addEventListener('click', doScan);
  const theme = $('#themeBtn');
  if (theme) theme.addEventListener('click', toggleTheme);
  bindOverview();
  $('#eventFilter').addEventListener('change', filterEvents);
  const diskView = $('#viewDisk');
  if (diskView) {
    diskView.addEventListener('click', onDiskViewClick);
    diskView.addEventListener('change', onDiskViewChange);
  }
  const surfaceView = $('#viewSurface');
  if (surfaceView) {
    surfaceView.addEventListener('click', onDiskViewClick);
    surfaceView.addEventListener('change', onDiskViewChange);
  }
  const badView = $('#viewBadSector');
  if (badView) {
    badView.addEventListener('click', onBadSectorClick);
    badView.addEventListener('change', onBadSectorChange);
  }
  const eventsRefresh = $('#eventsRefresh');
  if (eventsRefresh) eventsRefresh.addEventListener('click', () => loadEvents(false));
  const snapshotsView = $('#viewSnapshots');
  if (snapshotsView) {
    snapshotsView.addEventListener('click', (ev) => {
      const target = ev.target;
      if (!target || !target.closest) return;
      const detail = target.closest('[data-snapshot-id]');
      const filter = target.closest('[data-snapshot-filter]');
      if (filter) filterSnapshots(filter.dataset.snapshotFilter);
      else if (target.closest('[data-find-full]')) {
        $('[data-snapshot-filter="full"]').focus();
        filterSnapshots('full');
      }
      else if (detail) toggleSnapshot(detail);
      else if (target.closest('#snapshotsRefresh')) {
        loadSnapshotsPage(state.snapshotsAll);
      } else if (target.closest('#snapshotNowBtn')) {
        takeSnapshot();
      } else if (target.closest('[data-snapshot-more]')) {
        loadSnapshotsPage(!state.snapshotsAll);
      }
    });
    snapshotsView.addEventListener('change', (ev) => {
      if (ev.target && ev.target.id === 'snapshotAutoSelect') {
        setSnapshotAuto(ev.target.value);
      }
    });
  }
  const form = $('#settingsForm');
  if (form) {
    form.addEventListener('input', () => {
      state.settingsDirty = true;
      setText('#settingsStatus', '有未保存的更改');
    });
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      await saveSettings(true);
    });
  }
  const testBtn = $('#testNotifyBtn');
  if (testBtn) testBtn.addEventListener('click', testNotify);
  window.addEventListener('hashchange', route);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden || state.scanning) return;
    if (state.view === 'surface') refreshSurfaceStatus();
    else if (state.view === 'badsector') refreshBadSectorStatus();
    else backgroundTick();
  });
  setInterval(backgroundTick, 15000);
}

function init() {
  initTheme();
  bindEvents();
  route();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  init();
}
