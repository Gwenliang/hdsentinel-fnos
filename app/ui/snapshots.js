import { $, $$, state, esc, fmtCount, fmtDate, statusLabel, api, toast, showMessage, applySettings } from './core.js';

function snapshotDiskLabel(disk) {
  const bits = [];
  if (disk.model) bits.push(disk.model);
  if (disk.serial) bits.push(disk.serial);
  if (disk.device) bits.push(disk.device);
  if (disk.capacity_h) bits.push(disk.capacity_h);
  return bits.join(' · ') || '硬盘';
}
function snapshotRows(snapshot) {
  const deltas = snapshot.deltas || {};
  const rows = [];
  (snapshot.disks || []).forEach((disk) => {
    const key = disk.key || disk.id || disk.serial || disk.device || '';
    const changes = Array.isArray(deltas[key]) ? deltas[key].slice() : [];
    if (disk.smart_ok === false && !changes.some((x) => x.includes('健康判定'))) {
      changes.push('健康判定 FAILED');
    }
    if (disk.grade === 'r' && disk.reason && !changes.some((x) => x.includes(disk.reason))) {
      changes.push(disk.reason);
    }
    if (!changes.length) return;
    rows.push({ disk, changes });
  });
  return rows;
}
const expanded = new Set();
const pageSize = 10;
let filter = 'all';
let requestId = 0;
let snapshotVersion = '';

const metrics = [
  ['health','健康度','%'], ['temperature','温度',' °C'], ['power_on_hours','通电',' h'],
  ['defects','缺陷'], ['uncorrected','未校正'], ['rereads','重读'],
  ['reallocated','重分配'], ['pending','待映射'], ['media_errors','介质错误'],
];

const checkIcon = '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>';
const chevron = '<svg class="line-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';

function snapshotDetails(item) {
  const columns = metrics.filter(([key]) => item.disks.some(d => d[key] != null));
  const headers = columns.map(([, label]) => `<th scope="col">${label}</th>`).join('');
  const rows = item.disks.map(d => {
    const cells = columns.map(([key, label, unit]) => {
      const value = d[key];
      const fault = !unit && Number(value) > 0;
      return `<td class="${fault ? 'counter-alert' : ''}" data-label="${label}">${value == null ? '—' : fmtCount(value) + (unit || '')}</td>`;
    }).join('');
    const device = [d.device, d.protocol, d.serial, d.capacity_h].filter(Boolean).join(' · ');
    const smart = d.smart_ok == null ? '' : (d.smart_ok ? 'SMART 通过' : 'SMART 未通过');
    return `<tr class="snapshot-detail">
      <th scope="row">${esc(d.model || '未知硬盘')}<small>${esc(device)}</small></th>
      <td class="detail-condition ${d.grade === 'r' || d.smart_ok === false ? 'counter-alert' : ''}">
        ${esc(statusLabel(d.status))}<small>${esc([smart,d.reason].filter(Boolean).join(' · '))}</small>
      </td>${cells}</tr>`;
  }).join('');
  return `<div class="metrics-scroll" tabindex="0" role="region" aria-label="快照硬盘指标">
    <table class="metrics-table" aria-label="${esc(fmtDate(item.ts, true))} 的硬盘指标">
      <thead><tr><th scope="col">硬盘</th><th scope="col">状态</th>${headers}</tr></thead>
      <tbody>${rows}</tbody>
    </table></div>`;
}

export function toggleSnapshot(button) {
  const item = state.snapshots.find(s => String(s.id) === button.dataset.snapshotId);
  if (!item) return;
  const open = !expanded.has(item.id);
  if (open) expanded.add(item.id);
  else expanded.delete(item.id);
  const target = document.getElementById(button.getAttribute('aria-controls'));
  target.hidden = !open;
  target.cells[0].innerHTML = open ? snapshotDetails(item) : '';
  button.setAttribute('aria-expanded', String(open));
  $('span', button).textContent = open ? '收起' : `查看 ${item.disks.length} 块盘`;
}

function snapshotBody(snapshot, index) {
  const time = `<time title="${esc(fmtDate(snapshot.ts, true))}">${esc(fmtDate(snapshot.ts))}</time>`;
  const type = snapshot.auto ? '自动' : '手动';
  const stamp = `<th scope="row" class="record-time">${time}</th><td class="record-type">${type}</td>`;
  if (snapshot.nochange) {
    return `<tbody class="snapshot-entry unchanged"><tr>${stamp}
      <td><span class="record-normal">${checkIcon}无异常</span></td>
      <td class="record-note">各盘关键计数与上次相同</td></tr></tbody>`;
  }
  const rows = snapshotRows(snapshot);
  const open = expanded.has(snapshot.id);
  const count = snapshot.disks?.length || 0;
  const button = count ? `<button class="record-toggle" type="button" data-snapshot-id="${esc(snapshot.id)}"
    aria-expanded="${open}" aria-controls="metrics-${index}">
    <span>${open ? '收起' : `查看 ${count} 块盘`}</span>${chevron}</button>` : '';
  const lines = (rows.length ? rows : [{}]).map(({ disk, changes }, n) => {
    const name = disk ? [disk.device, disk.model || disk.serial].filter(Boolean).join(' · ') : '';
    const label = disk ? `<span class="record-disk" title="${esc(snapshotDiskLabel(disk))}">${esc(name || '硬盘')}</span>`
      : count ? `全部 ${count} 块硬盘` : '无硬盘记录';
    const alert = disk && (disk.grade === 'r' || disk.smart_ok === false);
    const delta = changes ? changes.map(esc).join('<br>') : '未记录指标增量';
    return `<tr class="${n ? 'record-continuation' : ''}">
      ${n ? '<td></td><td></td>' : stamp}
      <td class="record-device">${label}</td>
      <td class="record-result"><div class="record-action">
        <span class="${alert ? 'counter-alert' : changes ? 'record-delta' : ''}">${delta}</span>${n ? '' : button}
      </div></td></tr>`;
  }).join('');
  return `<tbody class="snapshot-entry">${lines}
    ${count ? `<tr class="snapshot-metrics" id="metrics-${index}" ${open ? '' : 'hidden'}>
      <td colspan="4">${open ? snapshotDetails(snapshot) : ''}</td></tr>` : ''}
    </tbody>`;
}

function snapshotListHtml(items) {
  if (!items.length) {
    const message = filter === 'changes' ? '历史记录中没有指标变化。'
      : filter === 'full' ? '还没有完整快照。' : '暂无历史快照，可手动拍快照或开启自动快照。';
    return `<div class="empty-inline">${message}</div>`;
  }
  return `<table class="records-table" aria-label="历史快照记录">
    <colgroup><col class="col-time"><col class="col-type"><col class="col-disk"><col></colgroup>
    <thead><tr><th scope="col">时间</th><th scope="col">类型</th>
      <th scope="col">硬盘<span class="record-status-label"> / 状态</span></th><th scope="col">变化明细</th>
    </tr></thead>
    ${items.map(snapshotBody).join('')}
  </table>`;
}

function renderSnapshotsPage() {
  const list = $('#snapshotsList');
  const items = state.snapshots;
  const full = items.filter(row => !row.nochange);
  // The backend omits disks on unchanged automatic samples. Only full records have deltas.
  const visible = filter === 'changes' ? full.filter(row => Object.values(row.deltas || {}).some(a => a?.length))
    : filter === 'full' ? full : state.snapshotsAll ? items : items.slice(0, pageSize);
  const recent = full.length ? `最近完整快照 <b>${esc(fmtDate(full[0].ts))}</b>`
    : state.snapshotsTotal > items.length ? '<button type="button" data-find-full>查看更早的完整快照</button>' : '暂无完整快照';
  const interval = state.snapshotsAuto > 0 ? `每 ${state.snapshotsAuto} 小时` : '关闭';
  $('#snapshotAutoSelect').value = String(state.snapshotsAuto);
  $('#snapshotsSummary').innerHTML = `<span>共 <b>${fmtCount(state.snapshotsTotal)}</b> 条记录</span>
    <span>${recent}</span><span>完整快照保留 <b>${fmtCount(state.snapshotsKeepDays)}</b> 天，最多 <b>${fmtCount(state.snapshotsKeepMax)}</b> 份</span>
    <span class="sr-only">自动快照${esc(interval)}</span>`;
  for (const button of $$('[data-snapshot-filter]')) {
    button.setAttribute('aria-pressed', String(button.dataset.snapshotFilter === filter));
  }
  $('#snapshotHint').textContent = filter === 'all' ? '' : `共 ${fmtCount(visible.length)} 条`;
  let html = snapshotListHtml(visible);
  if (filter === 'all' && state.snapshotsTotal > pageSize) {
    html += `<div class="snapshot-more"><button class="btn ghost" type="button" data-snapshot-more="1" aria-expanded="${state.snapshotsAll}">
      ${state.snapshotsAll ? '收起' : `更多快照（共 ${fmtCount(state.snapshotsTotal)} 条）`}${chevron}</button></div>`;
  }
  const focused = list.contains(document.activeElement) ? document.activeElement.dataset : null;
  list.innerHTML = html;
  if (focused) {
    const button = focused.snapshotMore ? $('[data-snapshot-more]', list) :
      $$('[data-snapshot-id]', list).find(btn => btn.dataset.snapshotId === focused.snapshotId);
    button?.focus({preventScroll:true});
  }
}

export async function filterSnapshots(mode) {
  if (mode === filter && !state.snapshotsLoading) return;
  if (!snapshotVersion || (mode !== 'all' && state.snapshots.length < state.snapshotsTotal)) {
    // Never infer that there were no changes from just the most recent ten rows.
    await loadSnapshotsPage(false, false, mode);
    return;
  }
  ++requestId;
  state.snapshotsLoading = false;
  $('#snapshotsList').removeAttribute('aria-busy');
  filter = mode;
  state.snapshotsAll = false;
  renderSnapshotsPage();
}

export async function loadSnapshotsPage(all, background = false, nextFilter = filter) {
  if (background && (state.snapshotsLoading || state.snapshotsBusy || state.saving || all || filter !== 'all')) return;
  const id = ++requestId;
  const revision = state.settingsRevision;
  const list = $('#snapshotsList');
  state.snapshotsLoading = true;
  list.setAttribute('aria-busy','true');
  if (!snapshotVersion) showMessage(list, '正在读取快照…');
  if (nextFilter !== filter) $('#snapshotHint').textContent = '正在筛选…';
  try {
    const complete = all || nextFilter !== 'all';
    // Keep a small buffer for the last full record, without polling the entire archive.
    const data = await api(`/api/snapshots?${complete ? 'all=1' : 'limit=32'}`);
    if (id !== requestId) return;
    const items = data.items || [];
    const version = JSON.stringify([complete, data.total, data.auto_hours, data.keep_days, data.keep_max,
      items.map(row => row.id), state.settingsRevision]);
    if (background && version === snapshotVersion) return;
    snapshotVersion = version;
    filter = nextFilter;
    state.snapshots = items;
    state.snapshotsTotal = Number(data.total ?? items.length);
    state.snapshotsAll = Boolean(all);
    if (revision === state.settingsRevision && !state.saving) {
      applySettings({...state.settings, snapshot_auto_hours: data.auto_hours,
        snapshot_keep_days: data.keep_days, snapshot_keep_max: data.keep_max});
    }
    renderSnapshotsPage();
  } catch (err) {
    if (id !== requestId) return;
    if (!snapshotVersion) showMessage(list, err.message, true);
    else if (!background) {
      $('#snapshotHint').textContent = '读取失败';
      toast(err.message, 'error');
    }
  } finally {
    if (id === requestId) {
      state.snapshotsLoading = false;
      list.removeAttribute('aria-busy');
    }
  }
}

export async function takeSnapshot() {
  if (state.snapshotsBusy) return;
  state.snapshotsBusy = true;
  const btn = $('#snapshotNowBtn');
  if (btn) {
    btn.disabled = true;
    $('span', btn).textContent = '保存中…';
  }
  try {
    await api('/api/snapshot', { method: 'POST', body: '{}' });
    toast('快照已保存', 'success');
    await loadSnapshotsPage(state.snapshotsAll);
  } catch (err) {
    toast(err.message, 'error');
  } finally {
    state.snapshotsBusy = false;
    if (btn) {
      btn.disabled = false;
      $('span', btn).textContent = '拍快照';
    }
  }
}
export async function setSnapshotAuto(value) {
  const input = $('#snapshotAutoSelect');
  if (state.saving) {
    input.value = String(state.snapshotsAuto);
    return;
  }
  input.disabled = true;
  state.saving = true;
  try {
    const res = await api('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ snapshot_auto_hours: Number(value) }),
    });
    applySettings(res.settings, true);
    renderSnapshotsPage();
    toast(state.snapshotsAuto ? '自动快照间隔已保存' : '自动快照已关闭', 'success');
  } catch (err) {
    input.value = String(state.snapshotsAuto);
    toast(err.message, 'error');
  } finally {
    state.saving = false;
    input.disabled = false;
  }
}
